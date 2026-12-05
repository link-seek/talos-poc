#!/usr/bin/env python3
"""Omnara 跨集群验证矩阵（Talos 上的 Omnara -> k3s 机器池）。

用法（在能访问 Omnara API 与 k3s API 的环境里跑；token 只走环境变量）：
  OMNARA_BASE=http://127.0.0.1:18080 \
  OMNARA_PAT=pat_xxx OMNARA_ORG=org_xxx OMNARA_PROJECT=proj_xxx \
  K3S_API=https://192.168.1.41:6443 \
  K3S_CA_FILE=/path/k3s-ca.pem K3S_TOKEN_FILE=/path/k3s-sa-token \
  K3S_SHORT_TOKEN_FILE=/path/k3s-short-token \
  MACHINE_IMAGE=swr.cn-north-9.myhuaweicloud.com/link-seek/buildpack-deps@sha256:... \
  python3 scripts/omnara_cross_cluster_validate.py

输出：markdown 报告到 stdout（同时写 REPORT_PATH，默认 /tmp/omnara-validation.md）。
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = os.environ.get("OMNARA_BASE", "http://127.0.0.1:18080").rstrip("/")
PAT = os.environ.get("OMNARA_PAT", "")
ORG = os.environ.get("OMNARA_ORG", "")
PROJECT = os.environ.get("OMNARA_PROJECT", "")
ORIGIN = os.environ.get("OMNARA_ORIGIN", "http://192.168.1.76:30080")
K3S_API = os.environ.get("K3S_API", "https://192.168.1.41:6443")
NS = os.environ.get("K3S_NAMESPACE", "omnara-machines")
IMAGE = os.environ.get("MACHINE_IMAGE", "")
DAEMON_API = os.environ.get("OMNARA_DAEMON_API", "http://192.168.1.76:30080/api/v1")
CA = Path(os.environ["K3S_CA_FILE"]).read_text() if os.environ.get("K3S_CA_FILE") else ""
TOKEN = Path(os.environ["K3S_TOKEN_FILE"]).read_text().strip() if os.environ.get("K3S_TOKEN_FILE") else ""
SHORT_TOKEN = (
    Path(os.environ["K3S_SHORT_TOKEN_FILE"]).read_text().strip()
    if os.environ.get("K3S_SHORT_TOKEN_FILE")
    else ""
)
TALOS_CA = Path(os.environ["TALOS_CA_FILE"]).read_text() if os.environ.get("TALOS_CA_FILE") else ""
REPORT_PATH = os.environ.get("REPORT_PATH", "/tmp/omnara-validation.md")

rows: list[tuple[str, str, str, str]] = []


def record(case: str, expected: str, actual: str, evidence: str) -> None:
    rows.append((case, expected, actual, evidence))
    print(f"\n### {case}\n期望: {expected}\n实际: {actual}\n证据: {evidence}\n", flush=True)


def api(method: str, path: str, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + PAT)
    req.add_header("Content-Type", "application/json")
    req.add_header("Origin", ORIGIN)
    req.add_header("Host", "omnara.xieyucheng.top")
    req.add_header("User-Agent", "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36")
    req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw


def org_secret(name: str, value: str) -> str:
    st, body = api("POST", f"/api/v1/orgs/{ORG}/secrets", {
        "owner": {"kind": "org"}, "name": name,
        "material": {"kind": "generic", "value": value},
    })
    if st == 409:
        st, body = api("GET", f"/api/v1/orgs/{ORG}/secrets?limit=100")
        assert st == 200, (st, body)
        for item in body.get("data", []):
            if item.get("name") == name:
                return item["id"]
    assert st in (200, 201), (st, body)
    return body["id"]


POOL_DEFAULTS = {
    "provider": "kubernetes",
    "default_machine_cpu": 1,
    "default_machine_memory_mb": 2048,
    "max_total_cpu": 2,
    "max_total_memory_mb": 4096,
    "max_machine_cpu": 2,
    "max_machine_memory_mb": 4096,
    "max_total_machines": 1,
}


def pool_body(name: str, cred: dict, cfg: dict, options: dict, **overrides) -> dict:
    sid = org_secret("cred-" + name, json.dumps(cred))
    body = dict(POOL_DEFAULTS)
    body.update({"name": name, "provider_auth_secret_id": sid,
                 "provider_config": cfg, "default_machine_provider_options": options})
    body.update(overrides)
    return body


def check_connection(body: dict):
    return api("POST", f"/api/v1/orgs/{ORG}/machine-pools/check-connection", {
        "provider": body["provider"],
        "provider_auth_secret_id": body["provider_auth_secret_id"],
        "provider_config": body["provider_config"],
        "default_machine_provider_options": body["default_machine_provider_options"],
    })


def kubeconfig(path: Path, token: str) -> str:
    ca_b64 = base64.b64encode(CA.encode()).decode()
    cfg = {
        "apiVersion": "v1", "kind": "Config",
        "clusters": [{"name": "k3s", "cluster": {
            "server": K3S_API, "certificate-authority-data": ca_b64}}],
        "users": [{"name": "omnara-machines", "user": {"token": token}}],
        "contexts": [{"name": "k3s", "context": {
            "cluster": "k3s", "user": "omnara-machines", "namespace": NS}}],
        "current-context": "k3s",
    }
    path.write_text(json.dumps(cfg))
    return str(path)


def kubectl(kube: str, *args: str) -> tuple[int, str]:
    cp = subprocess.run(["kubectl", "--kubeconfig", kube, *args],
                        capture_output=True, text=True, timeout=120)
    return cp.returncode, (cp.stdout or "") + (cp.stderr or "")


def wait_machine(pool_id: str, timeout=420):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        st, body = api("GET", f"/api/v1/orgs/{ORG}/machines?machine_pool_id={pool_id}&limit=5")
        items = (body or {}).get("items") or (body or {}).get("machines") or []
        if items:
            m = items[0]
            state = m.get("lifecycle_state") or m.get("state")
            last = (state, m)
            if state in ("active", "provision_failed", "deleted", "failed"):
                return state, m
        time.sleep(5)
    return "timeout", last


def main() -> int:
    if not (PAT and ORG and PROJECT):
        print("missing OMNARA_PAT / OMNARA_ORG / OMNARA_PROJECT", file=sys.stderr)
        return 2
    tmp = Path(tempfile.mkdtemp(prefix="omnara-validate-"))
    good_cfg = {"api_base_url": K3S_API, "namespace": NS}
    if DAEMON_API:
        good_cfg["daemon_api_url"] = DAEMON_API
    good_opts = {"image": IMAGE}
    good = pool_body("poc-k3s-pool", {"ca": CA, "token": TOKEN}, good_cfg, good_opts)

    # 1. 正常连接
    st, body = check_connection(good)
    record("1 正常连接", "204",
           f"HTTP {st} {json.dumps(body, ensure_ascii=False)[:400]}",
           "POST /machine-pools/check-connection")

    # 2. CA 错误
    bad_ca = pool_body("poc-bad-ca", {"ca": TALOS_CA or CA, "token": TOKEN},
                       {**good_cfg, "api_base_url": K3S_API}, good_opts)
    if TALOS_CA:
        st, body = check_connection(bad_ca)
        record("2 CA 不匹配", "422 + x509/certificate 文案",
               f"HTTP {st} {json.dumps(body, ensure_ascii=False)[:500]}",
               "provider_config 用 Talos CA 校验 k3s 证书")

    # 3. token 非法
    bogus = pool_body("poc-bogus-token", {"ca": CA, "token": "not-a-valid-token"}, good_cfg, good_opts)
    st, body = check_connection(bogus)
    record("3 token 乱码", '422 + "expired or invalid"（不能是超时）',
           f"HTTP {st} {json.dumps(body, ensure_ascii=False)[:500]}", "token=not-a-valid-token")

    # 4. 短 token 过期
    if SHORT_TOKEN:
        short = pool_body("poc-short-token", {"ca": CA, "token": SHORT_TOKEN}, good_cfg, good_opts)
        st1, b1 = check_connection(short)
        time.sleep(75)
        st2, b2 = check_connection(short)
        record("4 短 token 过期", "先 204，过期后 422 expired",
               f"立即: HTTP {st1}; 75s 后: HTTP {st2} {json.dumps(b2, ensure_ascii=False)[:400]}",
               "kubectl create token omnara-machines --duration=60s")

    # 5. API 不可达（允许列表内的死端口）
    dead_cfg = {**good_cfg, "api_base_url": "https://192.168.1.41:16443"}
    dead = pool_body("poc-dead-endpoint", {"ca": CA, "token": TOKEN}, dead_cfg, good_opts)
    st, body = check_connection(dead)
    record("5 API 不可达", "424 upstream_unavailable，且已有机器不被判 gone",
           f"HTTP {st} {json.dumps(body, ensure_ascii=False)[:400]}",
           "端口 16443 无监听（需在 OMNARA_PRIVATE_ENDPOINT_CIDRS 内）")

    # 6-8/11：建池 -> 授权 -> agent 预热 -> 机器 Pod
    st, created = api("POST", f"/api/v1/orgs/{ORG}/machine-pools", good)
    if st == 409:
        lst_st, lst = api("GET", f"/api/v1/orgs/{ORG}/machine-pools?limit=100")
        assert lst_st == 200, (lst_st, lst)
        created = next(x for x in lst.get("data", []) if x.get("name") == "poc-k3s-pool")
        st = 200
    if st not in (200, 201):
        record("6 建机器", "机器 active", f"建池失败 HTTP {st} {created}", "")
        return finish()
    pool_id = created["id"]
    pool_name = created["name"]

    # fake model provider（不调用模型，只为通过 agent-config 校验）
    openai_secret = org_secret("poc-fake-openai", "poc-not-a-real-key")
    st, mp = api("POST", f"/api/v1/orgs/{ORG}/model-provider-configs", {
        "name": "openai-prod", "preset": "openai", "credential_secret_id": openai_secret})
    if st == 409:
        lst_st, lst = api("GET", f"/api/v1/orgs/{ORG}/model-provider-configs?limit=100")
        assert lst_st == 200, (lst_st, lst)
        mp = next(x for x in lst.get("data", []) if x.get("name") == "openai-prod")
        st = 200
    assert st in (200, 201), (st, mp)
    mp_id = mp.get("id") or mp.get("config", {}).get("id")
    assert mp_id, mp
    st, cm = api("POST", f"/api/v1/orgs/{ORG}/model-provider-configs/{mp_id}/models", {
        "name": "poc-model", "provider_model_slug": "poc-model",
        "context_window_tokens": 128000, "max_output_tokens": 8192,
        "default_max_output_tokens": 4096})
    assert st in (200, 201), (st, cm)
    api("POST", f"/api/v1/orgs/{ORG}/projects/{PROJECT}/model-grants",
        {"configured_model_id": cm["id"]})
    api("POST", f"/api/v1/orgs/{ORG}/projects/{PROJECT}/machine-pool-grants",
        {"machine_pool_id": pool_id})

    source = f"""instruction: POC 跨集群验证。
model:
  provider_config: openai-prod
  name: poc-model
machine_sources:
  - machine_pool_name: {pool_name}
"""
    st, cfg = api("POST", f"/api/v1/orgs/{ORG}/projects/{PROJECT}/agent-configs",
                  {"source_format": "yaml", "source": source})
    assert st in (200, 201), (st, cfg)
    st, prof = api("POST", f"/api/v1/orgs/{ORG}/projects/{PROJECT}/agent-profiles",
                   {"name": "poc-profile", "config": cfg["id"]})
    assert st in (200, 201), (st, prof)
    st, agent = api("POST", f"/api/v1/orgs/{ORG}/projects/{PROJECT}/agents",
                    {"profile": prof["id"], "config": cfg["id"]})
    record("6 建机器（agent 预热）", "机器 active + Pod 在 k3s",
           f"HTTP {st} agent={agent.get('agent', {}).get('id') if isinstance(agent, dict) else agent}",
           f"pool={pool_id}")

    state, machine = wait_machine(pool_id)
    record("6b 机器状态", "active", f"state={state} machine={json.dumps(machine, ensure_ascii=False)[:300]}",
           "GET /machines?machine_pool_id")

    kube = kubeconfig(tmp / "k3s.yaml", TOKEN)
    rc, pods = kubectl(kube, "-n", NS, "get", "pods", "-o", "wide")
    record("6c 机器 Pod 落点", "Pod 在 k3s omnara-machines", f"rc={rc}", pods[:1500])

    if rc == 0:
        name = ""
        for line in pods.splitlines():
            parts = line.split()
            if len(parts) > 1 and parts[0] not in ("NAME",) and "Completed" not in line:
                name = parts[0]
                break
        if name:
            rc2, y = kubectl(kube, "-n", NS, "get", "pod", name, "-o", "yaml")
            Path(tmp / "machine-pod.yaml").write_text(y)
            record("7 Pod spec / 8 Secret", "shareProcessNamespace=true, automount=false, NET_RAW drop, RuntimeDefault, Never, requests==limits；secret envFrom + ownerRef",
                   "见下方 YAML 片段", y[:4000])

    # 11. 删除幂等
    if machine and isinstance(machine, dict) and machine.get("id"):
        mid = machine["id"]
        st1, _ = api("DELETE", f"/api/v1/orgs/{ORG}/machines/{mid}")
        time.sleep(5)
        st2, _ = api("DELETE", f"/api/v1/orgs/{ORG}/machines/{mid}")
        rc, left = kubectl(kube, "-n", NS, "get", "pods,secrets", "-o", "name")
        record("11 删除幂等", "两次删除均 2xx；Pod/Secret 无残留",
               f"delete1={st1} delete2={st2}", left[:800] or "(kubectl failed)")

    # 12. 越权
    rc, out = kubectl(kube, "-n", "default", "auth", "can-i", "create", "pods")
    record("12 越权（default ns 建 Pod）", "no / 403", f"rc={rc}", out[:300])

    return finish()


def finish() -> int:
    lines = ["# Omnara 跨集群验证结果", "", "| 用例 | 期望 | 实际 | 证据 |", "|---|---|---|---|"]
    for case, expected, actual, evidence in rows:
        def cell(v: str) -> str:
            return v.replace("|", "\\|").replace("\n", "<br>")
        lines.append(f"| {cell(case)} | {cell(expected)} | {cell(actual)} | {cell(evidence[:400])} |")
    Path(REPORT_PATH).write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
