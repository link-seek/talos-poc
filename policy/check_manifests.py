#!/usr/bin/env python3
"""离线策略检查：与集群里的 Kyverno 策略同规则，但跑在 CI 里。

为什么要有两份：
  * Kyverno 是运行时 admission（最后一道闸）；
  * 这里是 shift-left（PR 阶段就红），让 AI/人都能在合并前看到问题；
  * 规则保持一一对应，改策略时两边一起改（测试会盯住）。

用法：
  python3 policy/check_manifests.py apps clusters
  python3 policy/check_manifests.py --audit apps clusters   # 只告警不失败
"""
from __future__ import annotations

import argparse
import ipaddress
import os
import sys

import yaml

ALLOWED_REGISTRIES = (
    "swr.cn-north-9.myhuaweicloud.com/link-seek/",
    "docker.io/library/",
    "registry.k8s.io/",
)
WORKLOAD_KINDS = {"Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "Job"}


def pod_spec(doc: dict) -> dict | None:
    kind = doc.get("kind")
    spec = doc.get("spec") or {}
    if kind == "Pod":
        return spec
    if kind in WORKLOAD_KINDS:
        return ((spec.get("template") or {}).get("spec")) or None
    if kind == "CronJob":
        job = ((spec.get("jobTemplate") or {}).get("spec")) or {}
        return ((job.get("template") or {}).get("spec")) or None
    return None


def containers(spec: dict) -> list[dict]:
    return list(spec.get("containers") or []) + list(spec.get("initContainers") or [])


def is_digest_pinned(image: str) -> bool:
    return "@sha256:" in image


def has_tag(image: str) -> bool:
    last = image.rsplit("/", 1)[-1]
    return ":" in last and not last.endswith(":latest")


def check_pod(path: str, doc: dict, spec: dict) -> list[str]:
    name = f"{doc.get('kind')}/{doc.get('metadata', {}).get('name', '?')}"
    problems = []
    for container in containers(spec):
        cname = container.get("name", "?")
        sec = container.get("securityContext") or {}
        if sec.get("privileged") is True:
            problems.append(f"{path}: {name}: privileged: 容器 {cname} 不允许 privileged")
        resources = container.get("resources") or {}
        requests = resources.get("requests") or {}
        limits = resources.get("limits") or {}
        for key in ("cpu", "memory"):
            if key not in requests:
                problems.append(f"{path}: {name}: resources: 容器 {cname} 缺少 requests.{key}")
            if key not in limits:
                problems.append(f"{path}: {name}: resources: 容器 {cname} 缺少 limits.{key}")
        image = container.get("image") or ""
        if image.endswith(":latest"):
            problems.append(f"{path}: {name}: latest-tag: 容器 {cname} 使用 :latest")
        if not is_digest_pinned(image) and not has_tag(image):
            problems.append(f"{path}: {name}: latest-tag: 容器 {cname} 镜像没有 tag/digest")
        if not image.startswith(ALLOWED_REGISTRIES):
            problems.append(f"{path}: {name}: registry: 容器 {cname} 镜像不在白名单: {image}")
    if spec.get("hostNetwork") is True:
        problems.append(f"{path}: {name}: host-namespace: 不允许 hostNetwork")
    if spec.get("hostPID") is True:
        problems.append(f"{path}: {name}: host-namespace: 不允许 hostPID")
    if spec.get("hostIPC") is True:
        problems.append(f"{path}: {name}: host-namespace: 不允许 hostIPC")
    for volume in spec.get("volumes") or []:
        if "hostPath" in volume:
            problems.append(f"{path}: {name}: host-path: 不允许 hostPath 卷 {volume.get('name')}")
    return problems


def check_text(path: str, text: str, namespace: str) -> list[str]:
    problems = []
    try:
        docs = list(yaml.safe_load_all(text))
    except yaml.YAMLError as exc:
        return [f"{path}: YAML 解析失败: {exc}"]
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        spec = pod_spec(doc)
        if spec is None:
            continue
        ns = doc.get("metadata", {}).get("namespace") or "default"
        if namespace and ns != namespace:
            continue
        problems.extend(check_pod(path, doc, spec))
    return problems


def iter_files(paths: list[str]):
    for path in paths:
        if os.path.isdir(path):
            for root, _, files in os.walk(path):
                for name in sorted(files):
                    if name.endswith((".yaml", ".yml")):
                        yield os.path.join(root, name)
        elif path.endswith((".yaml", ".yml")):
            yield path


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+")
    parser.add_argument("--namespace", default="poc-demo")
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args(argv[1:])

    problems = []
    checked = 0
    for path in iter_files(args.paths):
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        found = check_text(path, text, args.namespace)
        problems.extend(found)
        checked += 1

    for problem in problems:
        print(problem)
    print(f"checked={checked} violations={len(problems)} namespace={args.namespace}")
    if problems and not args.audit:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
