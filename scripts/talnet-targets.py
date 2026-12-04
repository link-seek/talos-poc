#!/usr/bin/env python3
"""把 tailnet 设备名映射成 IP，输出 nodes.yaml 里每台节点的可达地址（TSV: name<TAB>ip）。

重建后 tailnet IP 会变，所以 CI 里不要用写死的 IP；统一用 Tailscale API/status 现查。
用法：python3 scripts/talnet-targets.py /tmp/ts.json > /tmp/targets.tsv
"""
import json
import sys

import yaml


def main() -> int:
    status_path = sys.argv[1] if len(sys.argv) > 1 else "/tmp/ts.json"
    ts = json.load(open(status_path))
    names = {ts.get("Self", {}).get("HostName", "")}
    names |= {p.get("HostName", "") for p in (ts.get("Peer") or {}).values()}
    by_name = {}
    for p in (ts.get("Peer") or {}).values():
        ips = [a for a in (p.get("TailscaleIPs") or []) if ":" not in a]
        if ips:
            by_name[p.get("HostName")] = ips[0]
    self_node = ts.get("Self") or {}
    self_ips = [a for a in (self_node.get("TailscaleIPs") or []) if ":" not in a]
    if self_ips and self_node.get("HostName"):
        by_name[self_node["HostName"]] = self_ips[0]

    nodes = yaml.safe_load(open("talos/nodes.yaml"))["nodes"]
    missing = []
    for n in nodes:
        ip = by_name.get(n["tailscale_hostname"])
        if not ip:
            missing.append(n["tailscale_hostname"])
            continue
        print(f"{n['name']}\t{ip}")
    if missing:
        print("missing tailnet devices: " + ", ".join(missing), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
