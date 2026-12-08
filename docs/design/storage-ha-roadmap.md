# 存储与可用性改造路线图（2026-12-08）

> 前提：2026-12-08 已完成"存储不丢数据"（hw21/hw41 专用盘 + 每卷 2–3 副本跨节点，见 #172）。
> 本文解决下一层问题：**应用能否在节点故障时不中断**。
> 原则：每阶段先影子验证，通过才碰生产；每步可回滚。

## 0. 现状与目标

| 能力 | 现状 | 目标 |
|---|---|---|
| 数据抗单节点故障 | ✅ 每卷副本跨 2–3 节点 | 保持 |
| 无状态应用漂移 | ⚠️ 26 个无卷 pod 挤在 `.76` | 打散，秒级重建 |
| 有状态应用切换 | ❌ RWO detach/attach，30s–2min 中断 | DB 层复制，failover <30s |
| RWX 共享卷 | ❌ NFS 单点，递归 IO 极慢（实测 51min） | 改对象存储，消灭 share-manager |
| 演练 | ❌ 无 | 每季度真杀节点 |

## 1. Phase 0：基线与验证工具（不改动）

- 记录：卷/副本节点集合、节点 pod 分布、`.76` 负载、RWX 递归 IO 耗时
- 只读检查项：每卷副本节点数 ≥2、PDB 生效、requests 覆盖率
- 选型：对象存储（建议 OBS）、Postgres Operator（建议 CNPG）、MariaDB（建议 Operator，最后做）

**验收**：基线表 + 选型确定。

## 2. Phase 1：无状态打散

| 动作 | 验证方式 |
|---|---|
| 选 1 个低风险应用试点（`poc-demo/demo-web`）加拓扑分散/避让 `.76` | 观察 pod 落到别的节点且 Ready |
| 通过后推广到 3 个真实无状态应用 | 逐个滚动，每次确认 Ready |
| 加 PDB（`maxUnavailable: 1`） | `kubectl drain --dry-run=server` 不阻塞 |
| 加 `ephemeral-storage` limit | 正常写入不受影响 |

**验收**：`.76` pod 数 ≤40；cordon+drain 一台时业务仍有副本。
**回滚**：移除约束，无数据风险。

## 3. Phase 2：RWX → 对象存储

| 动作 | 验证方式 |
|---|---|
| 搭 S3 兼容存储（OBS 优先） | 同批文件对比 RWX NFS vs S3 的 `find`/`du` 耗时 |
| 先改 opencode 一个实例（数据可重建） | 新 pod 起停、数据完整、启动 <1min |
| 成功后推广 cognee | 同上 |

**验收**：share-manager 从 8 → ≤2；opencode 启动不再卡。
**回滚**：保留原 PVC，切回挂载。

## 4. Phase 3：数据库换 Operator

| 动作 | 验证方式 |
|---|---|
| 影子命名空间起 CNPG，不接流量 | 备份到 S3 + 恢复演练 |
| 逻辑复制在线迁移（先 infisical-pg） | 行数/校验和一致 |
| 切换连接串，观察 24h | 切换窗口 <1min，可回切 |
| failover 演练：kill 主库 | 从库 10–30s 升主，应用重连 |

**验收**：3 次 failover <30s、零丢数据。
**回滚**：原 PVC 保留 7 天。

## 5. Phase 4：Longhorn 降级

只保留必须块设备的卷；副本固定 2–3、tag 统一（`vdb`）；新卷自动落独立盘。

## 6. Phase 5：演练与固化

- 每季度真杀一台节点，记录 RTO（无状态 <1min / DB <30s / 数据零丢失）
- 备份恢复演练（etcd + 卷）
- 全部变更进 Git（纳管用 `prune:false`，回滚不删线上对象）

## 7. 验证清单（落地前的硬条件）

1. 反亲和是否真分散 → 看 `spec.nodeName` 分布，不看配置
2. PDB 是否卡 drain → `kubectl drain --dry-run=server`
3. S3 vs RWX 递归 IO 实测对比
4. Operator failover 实测计时
5. 切换窗口可接受性
6. 每卷副本节点集合 ≥2（脚本校验）

---
由 ops-oc 起草，按 issue 跟踪执行。
