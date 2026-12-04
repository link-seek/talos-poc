# scripts/

运维与 CI 的可重复执行入口。除 `verify.sh` 外，默认在**仓库根目录**执行。

| 脚本 | 用途 |
|---|---|
| `verify.sh` | 本地确定性自检（不需要集群/模型）：清单策略、节点清单、agent selftest |
| `talos-gen-configs.sh` | 官方 `talosctl gen config` 薄封装：解密 SOPS → 生成 `out/<node>.yaml` + `out/talosconfig` |
| `talnet-ip.py` | 按 `talos/nodes.yaml` 的 name 解析该节点当前 tailnet IP（online/新设备优先） |
| `talnet-targets.py` | 解析全部节点为 `name<TAB>ip` TSV，供 `talos-verify` 批量 dry-run |
| `node_stats.py` | 只读采集 Talos 节点 CPU / 内存用量（`os:reader` 即可） |
| `bootstrap-aiops.sh` | 一次性准备 AI triage 的只读身份（RBAC + reader/scoped kubeconfig） |
| `omnara_cross_cluster_validate.py` | Omnara 跨集群验证矩阵（Talos 上的 Omnara → k3s 机器池） |
| `retag-tailnet.sh` | 节点重建后重新给 tailnet 设备打 `tag:oci` |
| `sync-oci-endpoint.sh` | OCI 公网 IP 变化后同步 KubeSpan endpoint / 华为 SG 入站规则 |

## 约定

- 不在脚本里硬编码 tailnet IP；用 `talnet-ip.py` / `talnet-targets.py` 现查。
- 涉及 Talos API 时：`-e` 用可达 endpoint（tailnet），`-n` 用节点私网 IP，避免华为 VPC 的 EIP hairpin。
- 密钥只从环境变量 / SOPS 读取，不落脚本。
- 新增脚本时优先复用现有命名：`talos-*`、`talnet-*`、`omnara_*`。
