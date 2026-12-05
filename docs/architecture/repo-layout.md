# 仓库目录设计

本仓按「节点层 → 交付层 → 工作负载 → 自动化 → 文档」分层。原则是：
**声明式输入进目录，渲染产物和密钥真值不进 Git。**

## 目标树

```text
.
├── .github/workflows/     CI/CD 入口（只做编排，逻辑尽量落到 scripts/ 或 talos/scripts/）
├── talos/                 节点层：Talos 版本、schematic、节点清单、machine config patch、SOPS secrets
│   ├── scripts/           Talos CLI：gen-configs / talnet-* / node_stats / 运维脚本
│   ├── nodes.yaml         节点身份唯一真相源（角色/私网/EIP/安装盘/tailnet hostname）
│   ├── patches/           common + per-node patch
│   └── secrets.enc.yaml   集群 secrets bundle（SOPS）
├── clusters/poc/          Flux 交付层：OCIRepository + 各 Kustomization，不放业务清单
├── apps/                  业务工作负载；每个 app 自包含 kustomization.yaml
│   └── demo/              POC 演示清单（demo/edge-oci/ingress-demo）
├── addons/                集群插件；vendored 上游清单放在各自子目录
├── agent/                 AI triage agent（Python 包 + prompts/schema/tests）
├── policy/                清单检查、RBAC、Kyverno 正反例
├── infra/terraform/       云资源 import/plan
├── scripts/               仓库级 CLI（verify.sh / omnara 跨集群验证）
└── docs/                  设计记录 + runbook
    ├── architecture/      架构与仓库布局
    └── runbooks/          可照着执行的操作手册
```

## 目录职责

| 目录 | 放什么 | 不放什么 |
|---|---|---|
| `talos/` | 版本、schematic、`nodes.yaml`、patch、SOPS 密文 | 渲染后的 `out/*.yaml`、明文私钥 |
| `talos/scripts/` | Talos CLI：配置生成、tailnet 解析、节点统计、运维 | 业务 manifest、明文密钥 |
| `clusters/poc/` | Flux `OCIRepository`、`Kustomization` 的 path/sourceRef | Deployment/Service 等业务对象 |
| `apps/` | 业务 Namespace、Deployment、Service、Ingress、Job、Secret 密文；`demo/` 放 POC 演示 | 集群级插件、Flux 根配置 |
| `addons/` | ingress-nginx、Kyverno、metrics-server、flannel-mtu 等插件清单 | 某个业务 app 的私有配置 |
| `agent/` | triage/propose/eval 代码、prompt、schema、测试 | 集群 manifest |
| `policy/` | `check_manifests.py`、RBAC、Kyverno 测试样例 | 运行时业务配置 |
| `infra/terraform/` | 云资源 import/plan | K8s 运行时对象 |
| `scripts/` | 仓库级 CLI：`verify.sh`、`omnara_cross_cluster_validate.py` | Talos 专属脚本（放 `talos/scripts/`）、明文密钥 |
| `docs/` | 架构、交付记录、runbook | 运行产物 |

## 命名约定

- **Talos 相关 CLI** 统一放 `talos/scripts/`：配置生成 `gen-configs.sh`，tailnet 解析 `talnet-*`，节点统计 `node_stats.py`；默认在仓库根执行。
- **应用目录** 名与 Namespace 对齐（如 `apps/omnara/` → `omnara`）。
- **Flux 路径** 使用 `./apps/...`、`./addons/...` 的相对路径；移动目录必须同步改 `clusters/poc/*.yaml`。
- **密钥** 一律 `*.enc.yaml`，由 `.sops.yaml` 的 creation rule 加密；明文只存在于 CI Secret 或目标机 `.env`。
- **渲染产物** `out/` 已在 `.gitignore` 中忽略；不要提交。

## 入口

- 本地自检：`./scripts/verify.sh`
- Talos 配置生成：`SOPS_AGE_KEY_FILE=<age.key> ./talos/scripts/gen-configs.sh`
- 漂移检查：`talos-verify` workflow
- 应用交付：push main → `artifact-push` → Flux 拉 SWR OCI 制品
- 重建：`talos-teardown` → `talos-rebuild`，步骤见 `docs/runbooks/rebuild-official.md`

## 后续何时继续迁移

本次已完成 Talos CLI 归位（`talos/scripts/`）和 demo 清单归组（`apps/demo/`）。后续只有出现以下情况才建议继续迁移（并同步改 Flux path、workflow `paths`、文档）：

1. `scripts/` 单目录超过 ~20 个文件，按 `talos/`、`omnara/`、`repo/` 再分；
2. `apps/` 出现多团队/多环境，需要 `apps/<team>/<app>/`；
3. 单仓拆多仓，或 `clusters/` 出现多个集群。

在此之前保持现有路径稳定，优先补文档和命名约定，避免为了“好看”打断 Flux/CI。
