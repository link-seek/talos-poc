#!/usr/bin/env python3
"""只读采集 Talos 节点 CPU / 内存用量（os:reader 即可，不依赖 metrics-server）。

原理：两次采样 `/proc/stat` 求差分，得到采样窗口内的真实 CPU 占用；
再读 `/proc/loadavg`、`/proc/meminfo` 补充负载与内存。

用法：
    python3 scripts/node_stats.py --node all
    python3 scripts/node_stats.py --node talos-nh6-3nd --interval 5
    python3 scripts/node_stats.py --json --node all

输出为 Markdown，可直接进 GitHub Step Summary。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time

NODES_FILE = "talos/nodes.yaml"
GIB = 1024.0 * 1024.0


def talos_read(endpoint: str, path: str) -> str:
    cp = subprocess.run(
        ["talosctl", "-e", endpoint, "-n", endpoint, "read", path],
        capture_output=True,
        text=True,
    )
    if cp.returncode != 0:
        raise RuntimeError(f"talosctl read {path} @{endpoint} failed: {cp.stderr.strip()[:300]}")
    return cp.stdout


def parse_stat(text: str) -> dict[str, list[int]]:
    """解析 /proc/stat 的 cpu* 行；guest 已计入 user/nice，忽略。"""
    out: dict[str, list[int]] = {}
    for line in text.splitlines():
        parts = line.split()
        if not parts or not parts[0].startswith("cpu"):
            continue
        try:
            out[parts[0]] = [int(x) for x in parts[1:8]]
        except ValueError:
            continue
    return out


def busy_total(vals: list[int]) -> tuple[int, int]:
    """返回 (total, busy)；iowait 计入 idle，softirq/steal 计入 busy。"""
    vals = (vals + [0] * 8)[:8]
    idle = vals[3] + vals[4]
    total = sum(vals)
    return total, total - idle


def cpu_usage(s0: dict[str, list[int]], s1: dict[str, list[int]]) -> dict[str, float]:
    usage: dict[str, float] = {}
    for key, v1 in s1.items():
        v0 = s0.get(key)
        if not v0:
            continue
        t0, b0 = busy_total(v0)
        t1, b1 = busy_total(v1)
        dt = t1 - t0
        if dt <= 0:
            continue
        usage[key] = round((b1 - b0) * 100.0 / dt, 1)
    return usage


def parse_loadavg(text: str) -> list[float]:
    return [float(x) for x in text.split()[:3]]


def parse_meminfo(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        parts = rest.split()
        if parts and parts[0].isdigit():
            out[key] = int(parts[0])  # kB
    return out


def collect(endpoint: str, interval: float) -> dict:
    stat0 = parse_stat(talos_read(endpoint, "/proc/stat"))
    load = parse_loadavg(talos_read(endpoint, "/proc/loadavg"))
    mem = parse_meminfo(talos_read(endpoint, "/proc/meminfo"))
    time.sleep(interval)
    stat1 = parse_stat(talos_read(endpoint, "/proc/stat"))

    usage = cpu_usage(stat0, stat1)
    cores = sorted(k for k in usage if k != "cpu")
    mem_total = mem.get("MemTotal", 0) / 1024.0 / 1024.0
    mem_avail = mem.get("MemAvailable", 0) / 1024.0 / 1024.0
    mem_used = max(mem_total - mem_avail, 0.0)
    return {
        "endpoint": endpoint,
        "cores": len(cores),
        "cpu_pct": usage.get("cpu", 0.0),
        "per_core": {k: usage[k] for k in cores},
        "load": load,
        "load_per_core": round(load[0] / len(cores), 2) if cores else 0.0,
        "mem_total_gib": round(mem_total, 2),
        "mem_used_gib": round(mem_used, 2),
        "mem_pct": round(mem_used * 100.0 / mem_total, 1) if mem_total else 0.0,
        "interval": interval,
    }


def render_markdown(name: str, d: dict) -> str:
    load = " / ".join(f"{x:.2f}" for x in d["load"])
    lines = [
        f"### {name} ({d['endpoint']})",
        "",
        f"- **CPU**: {d['cores']} vCPU · 采样 {d['interval']:.0f}s 内 **{d['cpu_pct']}%**"
        f" · load {load}（首值 {d['load_per_core']}/核）",
        f"- **内存**: {d['mem_used_gib']} / {d['mem_total_gib']} GiB（**{d['mem_pct']}%**）",
    ]
    if d["per_core"] and d["cores"] <= 16:
        cores = "  ".join(f"c{k[3:]}={v}%" for k, v in d["per_core"].items())
        lines.append(f"- **每核**: {cores}")
    return "\n".join(lines)


def load_nodes(path: str, selector: str) -> list[dict]:
    try:
        import yaml  # noqa: PLC0415
    except ImportError:  # pragma: no cover
        raise SystemExit("需要 pyyaml：pip install pyyaml")
    with open(path, encoding="utf-8") as fh:
        nodes = yaml.safe_load(fh)["nodes"]
    picked = [n for n in nodes if selector == "all" or n["name"] == selector]
    if not picked:
        raise SystemExit(f"没有匹配的节点: {selector}")
    return picked


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Talos 节点 CPU/内存只读巡检")
    ap.add_argument("--node", default="all", help="节点名或 all")
    ap.add_argument("--nodes-file", default=NODES_FILE)
    ap.add_argument("--interval", type=float, default=3.0, help="采样窗口秒数")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    results = []
    for node in load_nodes(args.nodes_file, args.node):
        try:
            results.append({"node": node["name"], **collect(node["talos_endpoint"], args.interval)})
        except Exception as exc:  # noqa: BLE001
            results.append({"node": node["name"], "endpoint": node["talos_endpoint"], "error": str(exc)})

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        for r in results:
            if "error" in r:
                print(f"### {r['node']} ({r['endpoint']})\n\n采集失败：`{r['error']}`\n")
            else:
                print(render_markdown(r["node"], r))
                print()
    return 0 if all("error" not in r for r in results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
