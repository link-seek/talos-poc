#!/usr/bin/env python3
"""ITBench 式离线评测：故障场景 + 根因关键词打分。

只跑在临时 kind 集群 / 本地，不碰生产（对应 docs/ai-ops.md 的 L6）。
  * --list            列出场景
  * --emit NAME       输出场景 manifest（工作流用 kubectl apply -f -）
  * --score NAME FILE 给 triage 结果打分
  * --selftest        验证场景/打分器自身（CI 每次跑，无需模型）
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import yaml

SCENARIO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scenarios")
PASS_THRESHOLD = 0.6


def load_scenarios(directory: str = SCENARIO_DIR) -> dict:
    scenarios = {}
    for name in sorted(os.listdir(directory)):
        if not name.endswith((".yaml", ".yml")):
            continue
        with open(os.path.join(directory, name), encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        for key in ("name", "description", "expected_keywords", "manifest"):
            if key not in data:
                raise ValueError(f"{name}: 缺少 {key}")
        if not isinstance(data["expected_keywords"], list) or not data["expected_keywords"]:
            raise ValueError(f"{name}: expected_keywords 必须是非空列表")
        scenarios[data["name"]] = data
    return scenarios


def result_text(result: dict) -> str:
    change = result.get("suggested_change") or {}
    parts = [result.get("root_cause", "")]
    parts.extend(result.get("evidence") or [])
    parts.append(change.get("summary", ""))
    return "\n".join(parts).lower()


def score(scenario: dict, result: dict) -> dict:
    text = result_text(result)
    keywords = [str(k).lower() for k in scenario["expected_keywords"]]
    matched = [k for k in keywords if k in text]
    ratio = len(matched) / len(keywords)
    return {
        "scenario": scenario["name"],
        "score": round(ratio, 3),
        "pass": ratio >= PASS_THRESHOLD,
        "matched": matched,
        "missing": [k for k in keywords if k not in matched],
    }


def selftest(scenarios: dict) -> int:
    failures = 0
    for name, scenario in scenarios.items():
        perfect = {
            "root_cause": " ".join(scenario["expected_keywords"]),
            "confidence": 1.0,
            "evidence": ["selftest"],
            "needs_human": True,
        }
        wrong = {
            "root_cause": "unrelated",
            "confidence": 1.0,
            "evidence": ["selftest"],
            "needs_human": True,
        }
        good = score(scenario, perfect)
        bad = score(scenario, wrong)
        ok = good["pass"] and good["score"] == 1.0 and not bad["pass"]
        failures += 0 if ok else 1
        print(f"{'OK ' if ok else 'FAIL'} {name}: perfect={good['score']} wrong={bad['score']}")
    print(f"selftest: scenarios={len(scenarios)} failures={failures}")
    return 1 if failures else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default=SCENARIO_DIR)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--emit", default="")
    parser.add_argument("--score", nargs=2, metavar=("SCENARIO", "RESULT_JSON"))
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv[1:])

    scenarios = load_scenarios(args.dir)
    if args.list:
        for name, scenario in scenarios.items():
            print(f"{name}\t{scenario['description']}")
        return 0
    if args.emit:
        if args.emit not in scenarios:
            print(f"未知场景: {args.emit}", file=sys.stderr)
            return 2
        print(scenarios[args.emit]["manifest"])
        return 0
    if args.score:
        name, path = args.score
        if name not in scenarios:
            print(f"未知场景: {name}", file=sys.stderr)
            return 2
        if not os.path.exists(path):
            print(json.dumps({"scenario": name, "error": f"result file missing: {path}", "pass": False}, ensure_ascii=False))
            return 2
        with open(path, encoding="utf-8") as fh:
            result = json.load(fh)
        report = score(scenarios[name], result)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["pass"] else 1
    return selftest(scenarios)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
