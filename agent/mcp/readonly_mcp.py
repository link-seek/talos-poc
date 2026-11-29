#!/usr/bin/env python3
"""极简只读 MCP server（stdio，JSON-RPC 2.0，newline-delimited）。

为什么自己写而不是直接装第三方：
  * 工具面必须只有 profiles.yaml 里那几条，第三方 server 往往默认带写操作；
  * 供应链最小化，零外部依赖，可审计；
  * 与 agent/triage.py 共用 agent/commands.py，权限只有一个真相源。

用法：
  TALOSCONFIG=... TALOS_ENDPOINT=... \\
    python3 agent/mcp/readonly_mcp.py --profile talos

协议：每行一个 JSON-RPC 请求/响应；支持 initialize / tools/list / tools/call / ping。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent import commands  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"


class Server:
    def __init__(self, profiles: dict, profile_name: str):
        self.profiles = profiles
        self.profile_name = profile_name
        self.profile = commands.get_profile(profiles, profile_name)

    def tools(self) -> list[dict]:
        return [
            {
                "name": tool["name"],
                "description": tool.get("description", ""),
                "inputSchema": commands.tool_schema(tool),
            }
            for tool in self.profile.get("tools") or []
        ]

    def handle(self, req: dict) -> dict | None:
        method = req.get("method")
        req_id = req.get("id")
        if method == "initialize":
            return self._ok(req_id, {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": f"readonly-{self.profile_name}", "version": "0.1.0"},
            })
        if method in ("notifications/initialized", "notifications/cancelled"):
            return None
        if method == "ping":
            return self._ok(req_id, {})
        if method == "tools/list":
            return self._ok(req_id, {"tools": self.tools()})
        if method == "tools/call":
            params = req.get("params") or {}
            name = params.get("name")
            arguments = params.get("arguments") or {}
            try:
                result = commands.run(
                    self.profile_name, name, arguments, profiles=self.profiles
                )
                text = json.dumps(result, ensure_ascii=False)
                return self._ok(req_id, {
                    "content": [{"type": "text", "text": text}],
                    "isError": result["exit_code"] != 0,
                })
            except commands.CommandError as exc:
                return self._ok(req_id, {
                    "content": [{"type": "text", "text": f"拒绝执行: {exc}"}],
                    "isError": True,
                })
        return self._err(req_id, -32601, f"未知方法: {method}")

    @staticmethod
    def _ok(req_id, result):
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _err(req_id, code, message):
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", default="talos")
    parser.add_argument("--profiles", default=None)
    args = parser.parse_args(argv[1:])
    server = Server(commands.load_profiles(args.profiles), args.profile)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            resp = server.handle(req)
        except json.JSONDecodeError as exc:
            resp = Server._err(None, -32700, f"parse error: {exc}")
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
