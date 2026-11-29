#!/usr/bin/env python3
"""渲染每节点的完整 Talos machine config（声明式）。

两种输入：
  --from-live    从现网取当前配置，剔除受管文档后重新打补丁（首次 codify / 灾备重建）
  --base DIR     从 DIR/<role>.yaml 读取未打补丁的 base 配置（CI 正常路径，base 来自 secrets）

输出：--out DIR/<name>.yaml

纪律：
  * 只做「完整配置渲染」，绝不 `talosctl patch mc`（list 追加会累积）。
  * 若某字段不在 base 中，补丁会新建；list 字段由补丁一次性给出。
"""
import argparse, os, subprocess, sys, tempfile, yaml

ROOT = os.path.dirname(os.path.abspath(__file__))
MANAGED_KINDS = ("KubeSpanConfig", "KubeSpanEndpointsConfig", "ResolverConfig", "ExtensionServiceConfig")
PATCH_ORDER = ("common.yaml", "kubespan-l1.yaml", "extension-tailscale.yaml", "controlplane.yaml")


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


def fetch_live(node, talosconfig):
    cmd = ["talosctl", "--talosconfig", talosconfig,
           "-e", node["talos_endpoint"], "-n", node["talos_endpoint"],
           "get", "machineconfig", "-o", "yaml"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("%s: %s" % (node["name"], (r.stderr or r.stdout)[:200]))
    docs = [d for d in yaml.safe_load_all(r.stdout) if isinstance(d, dict) and "spec" in d]
    spec = [d for d in yaml.safe_load_all(docs[0]["spec"]) if d]
    auth = ""
    for d in spec:
        if d.get("kind") == "ExtensionServiceConfig" and d.get("name") == "tailscale":
            for e in d.get("environment") or []:
                if isinstance(e, str) and e.startswith("TS_AUTHKEY="):
                    auth = e.split("=", 1)[1]
                    break
    return spec, auth


def strip_managed(docs, node):
    """去掉受管文档，并按 nodes.yaml 重写 certSANs，得到可再次打补丁的 base。"""
    out = []
    for d in docs:
        if d.get("kind") in MANAGED_KINDS:
            continue
        if d.get("kind") is None:
            m = d.setdefault("machine", {})
            m["certSANs"] = [node["address"], node["public_ip"], "127.0.0.1", "100.64.0.0/10"]
        out.append(d)
    return out


def apply_patches(config_path, node, version, schematic_id, out_path, authkey=""):
    env = {
        "PUBLIC_IP": node["public_ip"],
        "TS_HOSTNAME": node["tailscale_hostname"],
        "TS_AUTHKEY": authkey or os.environ.get("TS_AUTHKEY", ""),
        "VERSION": version,
    }
    cur = config_path
    for name in PATCH_ORDER:
        p = os.path.join(ROOT, "patches", name)
        if not os.path.exists(p):
            continue
        text = open(p).read()
        for k, v in env.items():
            text = text.replace("${%s}" % k, str(v))
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as tf:
            tf.write(text)
            patch_file = tf.name
        out = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False).name
        r = subprocess.run(["talosctl", "machineconfig", "patch", cur, "-p", "@" + patch_file, "-o", out],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("patch %s failed: %s" % (name, (r.stderr or r.stdout)[:300]))
        cur = out
    # install image 由 schematic + version 决定
    docs = [d for d in yaml.safe_load_all(open(cur)) if d]
    for d in docs:
        if d.get("kind") == "KubeNodeConfig":
            d["taints"] = {}
            d["nodeIP"] = {"validSubnets": [node["node_cidr"]]}
            if node["role"] == "controlplane":
                d["labels"] = {
                    "node-role.kubernetes.io/control-plane": "",
                    "node.kubernetes.io/exclude-from-external-load-balancers": "",
                }
        if d.get("kind") == "UnattendedInstallConfig":
            d.setdefault("installer", {})["image"] = (
                "factory.talos.dev/metal-installer/%s:%s" % (schematic_id, version))
    with open(out_path, "w") as f:
        f.write("\n---\n".join(yaml.safe_dump(d, sort_keys=False, allow_unicode=True) for d in docs))
    print("rendered", os.path.basename(out_path))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-live", action="store_true")
    ap.add_argument("--base")
    ap.add_argument("--talosconfig", default=os.environ.get("TALOSCONFIG", ""))
    ap.add_argument("--out", default="out")
    a = ap.parse_args()
    if not a.from_live and not a.base:
        sys.exit("FAIL: 需要 --from-live 或 --base DIR")

    nodes = yaml.safe_load(open(os.path.join(ROOT, "nodes.yaml")))["nodes"]
    version = open(os.path.join(ROOT, "version")).read().strip()
    schematic_id = open(os.path.join(ROOT, "schematic-id")).read().strip()
    os.makedirs(a.out, exist_ok=True)

    for node in nodes:
        authkey = ""
        if a.from_live:
            docs, authkey = fetch_live(node, a.talosconfig)
            docs = strip_managed(docs, node)
        else:
            p = os.path.join(a.base, node["role"] + ".yaml")
            docs = [d for d in yaml.safe_load_all(open(p)) if d]
        tmp = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False).name
        open(tmp, "w").write("\n---\n".join(yaml.safe_dump(d, sort_keys=False, allow_unicode=True) for d in docs))
        apply_patches(tmp, node, version, schematic_id, os.path.join(a.out, node["name"] + ".yaml"), authkey)


if __name__ == "__main__":
    main()
