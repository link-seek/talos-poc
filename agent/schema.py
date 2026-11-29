#!/usr/bin/env python3
"""triage 结果的结构化契约（不依赖 jsonschema，保持 CI 零依赖）。

模型输出必须先过这里，再渲染成 issue comment / 交给 propose。
任何一条不满足就拒绝，避免"模型自由发挥"进入下一步。
"""
from __future__ import annotations

import json
import os
import re

SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema", "triage-result.json")

# propose 允许触碰的路径；.github/ 和 agent/ 故意排除，防止 AI 改自己的权限。
ALLOWED_TARGET_PREFIXES = ("talos/", "apps/", "policy/", "docs/")
DENIED_MARKERS = ("..", "/etc/", "~", "\\")


class SchemaError(Exception):
    pass


def _non_empty_str(value, name: str, max_len: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SchemaError(f"{name} 必须是非空字符串")
    if len(value) > max_len:
        raise SchemaError(f"{name} 超过 {max_len} 字符")
    return value


def _check_target(path: str) -> str:
    if any(marker in path for marker in DENIED_MARKERS):
        raise SchemaError(f"suggested_change.target_file 非法: {path}")
    if not path.startswith(ALLOWED_TARGET_PREFIXES):
        raise SchemaError(
            f"suggested_change.target_file 不在允许目录 {ALLOWED_TARGET_PREFIXES}: {path}"
        )
    return path


def validate_result(obj) -> dict:
    if not isinstance(obj, dict):
        raise SchemaError("triage 结果必须是 JSON 对象")

    _non_empty_str(obj.get("root_cause"), "root_cause", 4000)

    confidence = obj.get("confidence")
    if not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
        raise SchemaError("confidence 必须是 0..1 的数字")
    if not 0 <= float(confidence) <= 1:
        raise SchemaError("confidence 必须在 0..1")

    evidence = obj.get("evidence")
    if not isinstance(evidence, list) or not 1 <= len(evidence) <= 20:
        raise SchemaError("evidence 必须是 1..20 条的数组")
    for idx, item in enumerate(evidence):
        _non_empty_str(item, f"evidence[{idx}]", 2000)

    if not isinstance(obj.get("needs_human"), bool):
        raise SchemaError("needs_human 必须是布尔值")

    change = obj.get("suggested_change")
    if change is not None:
        if not isinstance(change, dict):
            raise SchemaError("suggested_change 必须是对象或 null")
        target = change.get("target_file")
        if target:
            _check_target(_non_empty_str(target, "suggested_change.target_file", 256))
        else:
            # 模型可能给空 target：表示"需要人决定改哪个文件"，归一化为 null。
            change["target_file"] = None
        _non_empty_str(change.get("summary"), "suggested_change.summary", 2000)
        patch = change.get("patch")
        if patch is not None:
            _non_empty_str(patch, "suggested_change.patch", 20000)
    return obj


def load_schema() -> dict:
    with open(SCHEMA_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def extract_json(text: str) -> dict:
    """从模型回复里提取第一个 JSON 对象（容忍 ```json 围栏和前后说明）。"""
    if not isinstance(text, str):
        raise SchemaError("模型回复不是文本")
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else text
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(candidate[start:end + 1])
            except json.JSONDecodeError as exc:
                raise SchemaError(f"无法解析 JSON: {exc}") from exc
        raise SchemaError("模型回复中没有 JSON 对象")
