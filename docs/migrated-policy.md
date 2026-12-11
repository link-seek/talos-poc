# 已迁移到 k8s-platform 的源文件（保留期）

以下文件的内容已迁入 `link-seek/k8s-platform`（单一真源），本仓副本仅供
`policy-check.yml` / `scripts/verify.sh` 的本地跑通，**不再是生效源**：

| 本仓文件 | 真源（k8s-platform） |
|---|---|
| `apps/kyverno-policy.yaml` | `base/policy/kyverno.yaml` |
| `policy/kyverno/test-{good,bad}.yaml` | `policy/kyverno/` |
| `policy/check_manifests.py` | PR 阶段策略校验已在 k8s-platform 的 `policy-check.yml` |
| `policy/k8s/ai-triage-rbac.yaml` | `clusters/prod/rbac/`（见 k8s-platform#3） |
| `scripts/omnara_cross_cluster_validate.py` | `scripts/` |

删除条件：talos-prod 的 `policy-check.yml` 与 `scripts/verify.sh` 退役（k8s-platform#4 验收后）。
删除走单独 PR。
