#!/usr/bin/env python3
"""只读命令注册表：AI 半边唯一的执行面。

约束（对应 docs/ai-ops.md 的 L2/L4）：
  * 只允许 `agent/mcp/profiles.yaml` 显式列出的工具；
  * 参数必须过正则 + enum，且不允许以 '-' 开头（防止注入 flag）；
  * subprocess 列表调用，绝不 shell=True；
  * 输出截断，避免把整段集群日志塞进模型上下文。

MCP server（agent/mcp/readonly_mcp.py）和 triage agent（agent/triage.py）
共用这一层，保证"模型能调什么"只有一个真相源。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PROFILES = os.path.join(ROOT, "agent", "mcp", "profiles.yaml")

# 允许的字符集：字母数字开头，之后允许路径/端口/等号/@ 等安全字符。
# 明确排除空格、引号、分号、$、反引号、竖线、重定向符。
PARAM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:=@+,-]{0,127}$")
ENV_RE = re.compile(r"\$\{([A-Z_][A-Z0-9_]*)\}")


class CommandError(Exception):
    """命令注册表/参数校验失败。"""


def load_profiles(path: str | None = None) -> dict:
    with open(path or DEFAULT_PROFILES, encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict) or not data:
        raise CommandError("profiles.yaml 为空或格式错误")
    for profile_name, profile in data.items():
        if not isinstance(profile, dict) or "command" not in profile:
            raise CommandError(f"profile {profile_name!r} 缺少 command")
        tools = profile.get("tools") or []
        if not isinstance(tools, list) or not tools:
            raise CommandError(f"profile {profile_name!r} 没有工具")
        seen = set()
        for tool in tools:
            name = tool.get("name")
            if not name or name in seen:
                raise CommandError(f"profile {profile_name!r} 工具名缺失或重复: {name!r}")
            seen.add(name)
            if not isinstance(tool.get("args"), list):
                raise CommandError(f"tool {name!r} 缺少 args 列表")
            params = tool.get("params") or {}
            if not isinstance(params, dict):
                raise CommandError(f"tool {name!r} 的 params 必须是 mapping")
    return data


def get_profile(profiles: dict, profile_name: str) -> dict:
    if profile_name not in profiles:
        raise CommandError(f"未知 profile: {profile_name}")
    return profiles[profile_name]


def get_tool(profile: dict, tool_name: str) -> dict:
    for tool in profile.get("tools") or []:
        if tool.get("name") == tool_name:
            return tool
    raise CommandError(f"未知工具: {tool_name}")


def all_tools(profiles: dict) -> list[dict]:
    """扁平化给模型看的工具列表，附带 profile 标记。"""
    out = []
    for profile_name, profile in profiles.items():
        for tool in profile.get("tools") or []:
            out.append({"profile": profile_name, **tool})
    return out


def _check_value(name: str, spec: dict, value) -> str:
    if not isinstance(value, str):
        raise CommandError(f"参数 {name} 必须是字符串")
    if spec.get("type", "string") != "string":
        raise CommandError(f"参数 {name} 只支持 string")
    if value.startswith("-"):
        raise CommandError(f"参数 {name} 不允许以 '-' 开头")
    if not PARAM_RE.match(value):
        raise CommandError(f"参数 {name} 含非法字符: {value!r}")
    enum = spec.get("enum")
    if enum is not None and value not in enum:
        raise CommandError(f"参数 {name} 不在允许值内: {value!r}")
    pattern = spec.get("pattern")
    if pattern and not re.match(pattern, value):
        raise CommandError(f"参数 {name} 不匹配 {pattern}: {value!r}")
    return value


def validate_params(tool: dict, params: dict | None) -> dict:
    params = params or {}
    if not isinstance(params, dict):
        raise CommandError("params 必须是对象")
    specs = tool.get("params") or {}
    unknown = set(params) - set(specs)
    if unknown:
        raise CommandError(f"工具 {tool['name']} 不接受参数: {sorted(unknown)}")
    resolved = {}
    for name, spec in specs.items():
        if name in params:
            resolved[name] = _check_value(name, spec, params[name])
        elif "default" in spec:
            resolved[name] = _check_value(name, spec, str(spec["default"]))
        elif spec.get("required", True):
            raise CommandError(f"工具 {tool['name']} 缺少必填参数: {name}")
    return resolved


def resolve_env(token: str, env: dict) -> str:
    def repl(match):
        key = match.group(1)
        if key not in env or env[key] == "":
            raise CommandError(f"环境变量未设置: {key}")
        return env[key]

    return ENV_RE.sub(repl, token)


def build_argv(profile: dict, tool: dict, params: dict, env: dict | None = None) -> list[str]:
    env = env if env is not None else os.environ
    argv = [profile["command"]]
    for token in profile.get("global_args") or []:
        argv.append(resolve_env(token, env))
    resolved = validate_params(tool, params)
    for token in tool["args"]:
        out = token
        for name, value in resolved.items():
            out = out.replace("{" + name + "}", value)
        if "{" in out or "}" in out:
            raise CommandError(f"工具 {tool['name']} 的参数模板未解析: {token}")
        argv.append(out)
    return argv


def run(
    profile_name: str,
    tool_name: str,
    params: dict | None = None,
    *,
    profiles: dict | None = None,
    env: dict | None = None,
    timeout: int = 45,
    max_output: int = 20000,
) -> dict:
    profiles = profiles or load_profiles()
    profile = get_profile(profiles, profile_name)
    tool = get_tool(profile, tool_name)
    argv = build_argv(profile, tool, params or {}, env)

    proc_env = dict(os.environ)
    if env:
        proc_env.update(env)
    try:
        cp = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=proc_env,
            check=False,
        )
    except FileNotFoundError as exc:
        raise CommandError(f"命令不存在: {argv[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise CommandError(f"命令超时({timeout}s): {' '.join(argv)}") from exc

    stdout = (cp.stdout or "")[:max_output]
    stderr = (cp.stderr or "")[:4000]
    return {
        "profile": profile_name,
        "tool": tool_name,
        "argv": argv,
        "exit_code": cp.returncode,
        "stdout": stdout,
        "stderr": stderr,
        "truncated": len(cp.stdout or "") > max_output,
    }


def tool_schema(tool: dict) -> dict:
    """把 profiles.yaml 的 params 转成 MCP/OpenAI 的 inputSchema。"""
    props = {}
    required = []
    for name, spec in (tool.get("params") or {}).items():
        prop = {"type": "string", "description": spec.get("description", "")}
        if "enum" in spec:
            prop["enum"] = list(spec["enum"])
        if "pattern" in spec:
            prop["pattern"] = spec["pattern"]
        props[name] = prop
        if spec.get("required", True) and "default" not in spec:
            required.append(name)
    schema = {"type": "object", "properties": props, "additionalProperties": False}
    if required:
        schema["required"] = required
    return schema


def to_openai_tools(profiles: dict) -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": f"{t['profile']}__{t['name']}",
                "description": t.get("description", ""),
                "parameters": tool_schema(t),
            },
        }
        for t in all_tools(profiles)
    ]


def _main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[1] not in ("list", "run"):
        print("用法: commands.py list | run <profile> <tool> [json-params]", file=sys.stderr)
        return 2
    profiles = load_profiles()
    if argv[1] == "list":
        for t in all_tools(profiles):
            print(f"{t['profile']}__{t['name']}\t{t.get('description', '')}")
        return 0
    if len(argv) < 4:
        print("用法: commands.py run <profile> <tool> [json-params]", file=sys.stderr)
        return 2
    params = json.loads(argv[4]) if len(argv) > 4 else {}
    result = run(argv[2], argv[3], params, profiles=profiles)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["exit_code"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
