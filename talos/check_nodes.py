#!/usr/bin/env python3
"""校验 talos/nodes.yaml 的声明结构（CI + propose 共用）。

不联网、不碰集群，只保证配置生成的输入是自洽的：
必填字段、角色、IP/CIDR、唯一性、补丁存在。
"""
from __future__ import annotations

import argparse
import ipaddress
import os
import re
import sys

import yaml

ROLE = {"controlplane", "worker"}
REQUIRED = (
    "name", "role", "address", "public_ip",
    "install_disk", "tailscale_hostname", "node_cidr", "cluster_endpoint",
)
HOSTNAME_RE = re.compile(r"^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$")
PATCHES = (
    "common.yaml", "installer.yaml", "kubespan-l1.yaml", "post-controlplane.yaml",
)
NODE_PATCH_DIR = "talos/patches/nodes"


def check(nodes_path: str, root: str) -> list[str]:
    problems = []
    if not os.path.exists(nodes_path):
        return [f"{nodes_path}: 不存在"]
    with open(nodes_path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}

    version_file = data.get("version_file")
    if not version_file:
        problems.append("version_file 缺失")
    elif not os.path.exists(os.path.join(root, version_file)):
        problems.append(f"version_file 不存在: {version_file}")

    nodes = data.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        return problems + ["nodes 必须是非空列表"]

    names, addresses = set(), set()
    for idx, node in enumerate(nodes):
        if not isinstance(node, dict):
            problems.append(f"nodes[{idx}] 不是对象")
            continue
        label = node.get("name") or f"nodes[{idx}]"
        for key in REQUIRED:
            if not node.get(key):
                problems.append(f"{label}: 缺少 {key}")
        if node.get("role") not in ROLE:
            problems.append(f"{label}: role 必须是 {ROLE}")
        for key in ("address", "public_ip"):
            value = node.get(key)
            if value:
                try:
                    ipaddress.ip_address(str(value))
                except ValueError:
                    problems.append(f"{label}: {key} 不是合法 IP: {value}")
        cidr = node.get("node_cidr")
        if cidr:
            try:
                ipaddress.ip_network(str(cidr), strict=False)
            except ValueError:
                problems.append(f"{label}: node_cidr 不是合法 CIDR: {cidr}")
        endpoint = node.get("cluster_endpoint")
        if endpoint and not str(endpoint).startswith("https://"):
            problems.append(f"{label}: cluster_endpoint 必须以 https:// 开头: {endpoint}")
        disk = node.get("install_disk")
        if disk and not str(disk).startswith("/dev/"):
            problems.append(f"{label}: install_disk 必须以 /dev/ 开头: {disk}")
        host = node.get("tailscale_hostname")
        if host and not HOSTNAME_RE.match(str(host)):
            problems.append(f"{label}: tailscale_hostname 非法: {host}")
        if label in names:
            problems.append(f"{label}: name 重复")
        names.add(label)
        addr = node.get("address")
        if addr in addresses:
            problems.append(f"{label}: address 重复: {addr}")
        addresses.add(addr)

        patch = os.path.join(root, NODE_PATCH_DIR, f"{label}.yaml")
        if not os.path.exists(patch):
            problems.append(f"{label}: 缺少节点补丁 {NODE_PATCH_DIR}/{label}.yaml")

    patch_dir = os.path.join(root, "talos", "patches")
    for name in PATCHES:
        if not os.path.exists(os.path.join(patch_dir, name)):
            problems.append(f"缺少补丁 talos/patches/{name}")

    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--nodes", default="talos/nodes.yaml")
    ap.add_argument("--root", default=".")
    args = ap.parse_args()
    problems = check(args.nodes, args.root)
    if problems:
        for p in problems:
            print(f"FAIL: {p}")
        return 1
    print(f"OK: {args.nodes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
