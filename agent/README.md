# agent/ — AI 运维半边

只读诊断（triage）+ PR 提案（propose），与集群写操作彻底隔离。
设计与边界见 `docs/ai-ops.md`。

## 组件

| 文件 | 作用 |
|---|---|
| `mcp/profiles.yaml` | 唯一工具面：只读命令白名单（talos / k8s / flux） |
| `mcp/readonly_mcp.py` | 极简 MCP stdio server，零外部依赖 |
| `commands.py` | 参数校验 + subprocess 执行（triage 与 MCP 共用） |
| `triage.py` | 只读诊断，输出结构化 JSON + issue 评论 |
| `propose.py` | 从 triage JSON 生成 diff，校验后开 PR（零集群权限） |
| `schema.py` | 结果契约校验 + JSON 提取 |
| `llm.py` | OpenAI-compatible 客户端（指向 LiteLLM 网关） |
| `eval/` | ITBench 式故障场景 + 打分器 |

## 本地验证（不需要集群/模型）

```bash
python3 -m unittest discover -s agent/tests -v
python3 agent/commands.py list
python3 agent/triage.py --stub --dry-run
python3 agent/eval/eval.py --selftest
```

## 接真集群

```bash
export TALOSCONFIG=~/.talos/config
export TALOS_ENDPOINT=100.123.248.30   # controlplane tailnet
export KUBECONFIG=~/.kube/config
export LITELLM_BASE_URL=... LITELLM_API_KEY=... AGENT_MODEL=...
python3 agent/triage.py --repo link-seek/talos-poc --issue 12
```

MCP server 单独跑：

```bash
TALOSCONFIG=... TALOS_ENDPOINT=... \
  python3 agent/mcp/readonly_mcp.py --profile talos
```

## 红线

- 不在 `profiles.yaml` 里加任何写命令（apply/upgrade/reset/delete/exec/patch）。
- `propose.py` 启动时若发现 `TALOSCONFIG`/`KUBECONFIG` 直接退出。
- triage 的集群输出一律视为不可信数据（prompt injection）。
