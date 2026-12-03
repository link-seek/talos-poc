#!/usr/bin/env python3
"""只读漂移检查：对比「仓库声明」与「节点实际 machine config」。

只比对 managed-keys.yaml 里列出的受管字段（证书/令牌会轮转，不参与比对）。
用法：
  python3 talos/verify.py --talosconfig ~/.talos/config
  python3 talos/verify.py --live-dir /tmp/live      # 离线：<name>.yaml 预抓取
退出码：0=无漂移，1=有漂移，2=取数失败。
"""
import argparse, os, subprocess, sys, yaml

ROOT = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(ROOT)


def load_yaml(path):
    with open(path) as f:
        return yaml.safe_load(f)


def load_patch_docs():
    docs = []
    for name in ("common.yaml", "kubespan-l1.yaml", "extension-tailscale.yaml", "controlplane.yaml"):
        p = os.path.join(ROOT, "patches", name)
        if os.path.exists(p):
            docs.extend([d for d in yaml.safe_load_all(open(p)) if d])
    return docs


# 角色补丁只对匹配的节点生效；arch 缺省时按名字猜（talos-arm-* → arm64）。
ROLE_KUBENODE = {
    ("worker", "amd64"): "kubenode-worker.yaml",
    ("worker", "arm64"): "kubenode-arm-worker.yaml",
}


def role_kubenode(node):
    arch = node.get("arch") or ("arm64" if "arm" in node.get("name", "") else "amd64")
    name = ROLE_KUBENODE.get((node.get("role"), arch))
    if not name:
        return None
    p = os.path.join(ROOT, "patches", name)
    return load_yaml(p) if os.path.exists(p) else None


def subst(obj, env):
    if isinstance(obj, dict):
        return {k: subst(v, env) for k, v in obj.items()}
    if isinstance(obj, list):
        return [subst(v, env) for v in obj]
    if isinstance(obj, str):
        out = obj
        for k, v in env.items():
            out = out.replace("${%s}" % k, str(v))
        return out
    return obj


def expected_docs(node, version, schematic_id):
    env = {
        "PUBLIC_IP": node["public_ip"],
        "TS_HOSTNAME": node["tailscale_hostname"],
        "TS_AUTHKEY": "ignored",
        "VERSION": version,
    }
    docs = [{
        "apiVersion": "v1alpha1",
        "kind": "KubeNodeConfig",
        "taints": {},
        "nodeIP": {"validSubnets": [node["node_cidr"]]},
        "labels": ({"node-role.kubernetes.io/control-plane": "",
                    "node.kubernetes.io/exclude-from-external-load-balancers": ""}
                   if node["role"] == "controlplane" else {}),
    }]
    role_patch = role_kubenode(node)
    if role_patch:
        base = docs[0]
        base["labels"] = {**(base.get("labels") or {}), **(role_patch.get("labels") or {})}
        if role_patch.get("taints") is not None:
            base["taints"] = role_patch.get("taints") or {}
        if role_patch.get("nodeIP"):
            base["nodeIP"] = role_patch["nodeIP"]
    for d in load_patch_docs():
        d = subst(d, env)
        if d.get("kind") == "ExtensionServiceConfig":
            d["environment"] = [
                e if not e.startswith("TS_HOSTNAME=") else "TS_HOSTNAME=%s" % node["tailscale_hostname"]
                for e in d["environment"]
            ]
        docs.append(d)
    return docs


def get_live(node, talosconfig, live_dir):
    if live_dir:
        p = os.path.join(live_dir, node["name"] + ".yaml")
        text = open(p).read()
    else:
        cmd = ["talosctl", "--talosconfig", talosconfig,
               "-e", node["talos_endpoint"], "-n", node["talos_endpoint"],
               "get", "machineconfig", "-o", "yaml"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("%s: %s" % (node["name"], (r.stderr or r.stdout)[:200]))
        text = r.stdout
    docs = [d for d in yaml.safe_load_all(text) if isinstance(d, dict) and "spec" in d]
    return list(yaml.safe_load_all(docs[0]["spec"]))


def field(doc, path):
    cur = doc
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def env_value(env_list, key):
    for item in env_list or []:
        if isinstance(item, str) and item.startswith(key + "="):
            return item.split("=", 1)[1]
    return None


def compare(node, version, schematic_id, managed, live_docs):
    problems, checks = [], 0
    # documents
    for kind, paths in (managed.get("documents") or {}).items():
        got = next((d for d in live_docs if d.get("kind") == kind), None)
        if got is None:
            problems.append("%s: MISSING document" % kind)
            continue
        want = next((d for d in expected_docs(node, version, schematic_id) if d.get("kind") == kind), None)
        for path in paths:
            checks += 1
            if path.startswith("environment["):
                key = path[len("environment["):-1]
                a, b = env_value(want.get("environment"), key), env_value(got.get("environment"), key)
            else:
                a, b = field(want, path), field(got, path)
            if path in ("labels", "taints"):
                a = a or {}
                b = b or {}
            if a != b:
                problems.append("%s.%s: want=%r got=%r" % (kind, path, a, b))
    # machine-level
    top = next((d for d in live_docs if d.get("kind") is None), None)
    if top is None:
        problems.append("machine: MISSING top-level doc")
        return checks, problems
    want_sans = {node["address"], node["public_ip"], "127.0.0.1", "100.64.0.0/10"}
    got_sans = set(top.get("machine", {}).get("certSANs") or [])
    checks += 1
    missing = want_sans - got_sans
    if missing:
        problems.append("machine.certSANs: missing %r (got %r)" % (sorted(missing), sorted(got_sans)))
    # install image (declared = schematic + version)
    want_img = "factory.talos.dev/metal-installer/%s:%s" % (schematic_id, version)
    got_img = None
    for d in live_docs:
        if d.get("kind") == "UnattendedInstallConfig":
            got_img = (d.get("installer") or {}).get("image")
            break
    checks += 1
    if got_img != want_img:
        problems.append("UnattendedInstallConfig.installer.image: want=%r got=%r" % (want_img, got_img))
    return checks, problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--talosconfig", default=os.environ.get("TALOSCONFIG", ""))
    ap.add_argument("--live-dir")
    a = ap.parse_args()

    nodes = load_yaml(os.path.join(ROOT, "nodes.yaml"))
    version = open(os.path.join(ROOT, "version")).read().strip()
    schematic_id = open(os.path.join(ROOT, "schematic-id")).read().strip()
    managed = load_yaml(os.path.join(ROOT, "managed-keys.yaml"))

    total, drift, errors = 0, 0, 0
    for node in nodes["nodes"]:
        try:
            live = get_live(node, a.talosconfig, a.live_dir)
        except Exception as e:
            print("ERROR %s: %s" % (node["name"], e))
            errors += 1
            continue
        checks, problems = compare(node, version, schematic_id, managed, live)
        total += checks
        drift += len(problems)
        print("== %s (%s): %d checks, %s" % (
            node["name"], node["role"], checks, "OK" if not problems else "%d DRIFT" % len(problems)))
        for p in problems:
            print("   - " + p)
    print("RESULT: checks=%d drift=%d errors=%d" % (total, drift, errors))
    sys.exit(0 if drift == 0 and errors == 0 else (2 if errors else 1))


if __name__ == "__main__":
    main()
