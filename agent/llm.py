#!/usr/bin/env python3
"""OpenAI-compatible chat client（stdlib only，指向 LiteLLM 网关）。

只做一件事：发 messages，拿回 message（可能带 tool_calls）。
不重试、不流式、不留日志，避免把集群数据写到奇怪的地方。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request


class LLMError(Exception):
    pass


def chat(
    messages: list[dict],
    tools: list[dict] | None = None,
    *,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    timeout: int = 180,
) -> dict:
    base = base_url or os.environ.get("LITELLM_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
    key = api_key or os.environ.get("LITELLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not base:
        raise LLMError("缺少 LITELLM_BASE_URL / OPENAI_BASE_URL")
    if not key:
        raise LLMError("缺少 LITELLM_API_KEY / OPENAI_API_KEY")

    payload = {
        "model": model or os.environ.get("AGENT_MODEL", "gpt-4o-mini"),
        "messages": messages,
        "temperature": 0,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    req = urllib.request.Request(
        base.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:800]
        raise LLMError(f"LLM HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise LLMError(f"LLM 连接失败: {exc.reason}") from exc

    try:
        return data["choices"][0]["message"]
    except (KeyError, IndexError) as exc:
        raise LLMError(f"LLM 响应格式异常: {str(data)[:500]}") from exc
