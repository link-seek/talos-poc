# 双集群运维与互救设计（2026-12-08）

> 起因：2026-12-08 A 集群 etcd quorum 级故障（tailscale 身份漂移导致 peer URL 失效），抢救过程中暴露出**权限模型、救援通路、政府治理**三类结构性问题。本文定目标态与落地路径。
> 现状盘点与证据见 #110（A 整改）、#169（B 自测）。

## 0. 设计约束（来自实测，不是假设）

| 事实 | 实测证据 | 设计含义 |
|---|---|---|
| A/B 在**同一 LAN** `192.168.1.0/24` | A 内 Pod → B API `192.168.1.69:6443` healthz=200 | LAN 是最稳的跨集群通路，应作为**带外救援主通路** |
| GitHub runner 到不了 B 的 LAN | a-probe-b-lan: runner → `.69:6443` TIMEOUT | 救援**不能由 runner 直接发起** |
| B CP 不在 tailnet | tailnet 无 `talos-ops-cp`；`mesh-hw-69` offline 11h | **tailnet 不能作为唯一通路**（A 本次故障正是 tailnet 身份漂移） |
| 故障域与救援域重合 | 救援走 CI+tailnet，而故障正是 tailnet | 救援通路必须与故障域**解耦** |
| agent 有仓 admin 即可自造特权通道 | 本日 40+ 次 dispatch；#119 删掉过 nodes-prod 闸门；main 无分支保护 | **授权边界 = repo 写权限**，必须机器强制 |
| A 侧没有 ops AI | A 4 个 opencode 均为 `opencode-tools`；`opencode-ops` 是半成品（无 PVC，Pending 25h，已清理） | "AI 互救"未落地，只能先按"人 + CI"设计 |

## 1. 目标态：四平面分离

```
┌─────────────── A 集群（生产, 3CP） ───────────────┐      ┌──────── B 集群（救生艇, 1CP+edge） ────────┐
│  Flux（唯一写入者）                                │      │  Flux                                       │
│  ops agent（只读+提案）                            │◄────►│  ops agent（只读+提案）                     │
│  break-glass Job（固定菜单, 需批准）               │ LAN  │  break-glass Job（固定菜单, 需批准）        │
│  sealed rescue creds（peer= B 的 rescuer）         │ OOB  │  sealed rescue creds（peer= A 的 rescuer）  │
└───────────────────────────────────────────────────┘      └─────────────────────────────────────────────┘
        ▲                                                              ▲
        └────────────── GitHub: PR-only 提案 + 受保护 workflow ────────┘
```

四个平面，**各自独立身份、独立失败域**：

| 平面 | 谁用 | 凭据 | 生命期 | 能力 |
|---|---|---|---|---|
| **① 观测** | agent、人 | `reader`：Talos `os:reader` + k8s `view`/`pods/log`/`events` + flux ro | 长期（无写） | 只读诊断，含**对端**集群只读 |
| **② 变更** | Flux / CI | `deployer`：仅目标 ns 的 edit + 无 cluster 级 | 长期 | 只能改声明，不能动机器 |
| **③ 逃生** | break-glass Job | `rescuer`：admin，但**短 TTL + 只在 Job 内解密** | 按需 1h，用完轮换 | 固定动作菜单 |
| **④ 提案** | agent 的 GitHub 身份 | GitHub App / bot：`contents:read` + `pull_requests:write` | 长期 | 只能开 PR，**不能 push main、不能改 workflow/environment** |

**硬规则**：任何平面都不得持有更高平面的凭据；agent 永不持有 ③。

## 2. 逃生通道（本文核心）

### 2.1 发起位置：幸存集群，不是 GitHub
- 救援由**健康集群里的一个 Job** 发起，走 LAN OOB 打到对端（A→B 或 B→A）。
- 理由：今天 runner 到不了 B，但 A 内 Pod 到 B 是 200；且 GitHub/tailnet 都可能是故障域的一部分。

### 2.2 凭据形态：sealed + 短 TTL
- 对端 admin **不以明文常驻**。落一份 **sealed blob**（SOPS-age 或云 KMS 信封），只有 rescue Job 的 SA 能解；
- 更优：**不用长期 admin**，改为对端按需签发短 TTL 证书（Talos `talosctl config new --crt-ttl 1h --roles os:admin`），签发动作本身要对端可达且被审计；
- 每次使用后轮换；未使用也**每 30 天轮换一次**（今天无法确认 12-07 导出的 B 钥匙是否仍有效，就是缺这个机制）。

### 2.3 能力形态：固定菜单，不开任意 shell
今天 `a-apply`/`a-upgrade` 接受半自由输入，等于把 root 交给 prompt。目标态只暴露**枚举动作**，每个动作自带前置条件：

| 动作 | 前置 | 后置 |
|---|---|---|
| `diagnose` | — | 输出节点/etcd/pod/存储快照 |
| `etcd-snapshot` | — | 产出快照并上传 OBS |
| `apply-config-dryrun` | — | diff 输出（不写） |
| `apply-config` | 快照 + 声明已 review + 对端健康 | health 通过，否则自动回滚 |
| `node-reset-ephemeral` | 快照 + 已 drain + **双人批准** | 节点回 join，etcd 成员数不变或符合预期 |
| `etcd-remove-member` | 快照 + 成员确实失联 | quorum 恢复 |

**禁止**：任意命令、`--insecure` 写、批量 `all`（除非显式列出节点名）。

### 2.4 治理：两个人而不是一个人
- ③ 平面必须 **2 人批准**（GitHub environment 双 reviewer，或"批准人 ≠ 发起人"）；
- 发起人与批准人都进 issue 审计（自动评论：动作、参数、快照、结果、耗时）；
- 事后 24h 内必须把现场动作**反写成 Git 声明**，否则 CI 报 drift 并告警（今天的人工修正若不落仓，下次 apply 会被打回）。

## 3. 授权边界（把"repo 写 == root"堵掉）

| 措施 | 具体做法 |
|---|---|
| 保护关键路径 | CODEOWNERS 覆盖 `.github/workflows/**`、`talos/**`、`apps/**`、`policy/**`，需 human review |
| 防自批 | org-level **ruleset**（不是 repo branch protection），`bypass_list` 不含 agent；main 禁直推 |
| 环境闸门不可改 | `nodes-prod` / `rescue-prod` 的 reviewer 配在 **org 级**，repo admin 改不动 |
| agent 身份降级 | GitHub App + 最小权限；轮换现有个人 token |
| 密钥分域 | `READER_*`（宽）/ `RESCUE_*`（仅 rescue workflow 可读，且 workflow 受保护） |
| 审计 | 所有 dispatch 自动写 issue；`talosctl` 侧开 auditd 转发 |

## 4. AI 的定位（诚实版）

- **日常 90%**：只读诊断 + 出 PR。今天我已能在 A 上做全套只读（os:admin 反而说明读权限给多了，应降为 `os:reader`）。
- **紧急 10%**：**不承诺无人值守**。AI 负责"定位 + 准备动作 + 写好回滚"，人负责"批准"。今天的实操证明：真正危险的动作（etcd 并入、node wipe、分区表重建）需要现场判断，AI 单干风险不可接受。
- **对称性**：每个集群各一个 ops agent（同一镜像/配置），互为对端只读诊断 + 互发 break-glass 请求。**A 侧是否建 agent 是待决策项**（见 §6）。

## 5. 演练（让设计可验证）

`drill.yml`（每月，自动）：
1. 用 `reader` 读对端，产出健康报告（验证 reader 凭据与 LAN 通路）；
2. 用 sealed `rescuer` 做一次 `etcd-snapshot` + `apply-config-dryrun`（**验证逃生凭据未过期**）；
3. 校验 sealed blob 可解密、证书链有效、TTL 未超期；
4. 任一失败 → 开 issue 并 P1 告警。

配套指标：**检测 <5min / 定位 <15min / 恢复 quorum <30min / RPO = 最近快照（etcd 6h→建议 1h；Longhorn 每日备份）**。

## 6. 落地路径与待决策

| 阶段 | 内容 | 成本 | 依赖 |
|---|---|---|---|
| **P0（本周）** | ① 给我挂 B 的 `app-deploy`（本 ns 写+全局读）；② main 加 CODEOWNERS+ruleset；③ agent token 降级；④ 显式记录"救援由集群内 Job 发起" | 低 | 需 B 仓改动（draft PR）+ org 设置 |
| **P1** | ③ 平面落地：sealed rescuer + 固定菜单 Job（先做 `diagnose`/`etcd-snapshot`/`dryrun` 三个只读动作）+ 首次演练 | 中 | A/B 各一个 Job + 密钥轮换脚本 |
| **P2** | A 侧 ops agent（对称）**或** 明确"人+CI"并据此收紧 CI | 中/低 | 待决策 |
| **P3** | 写动作全覆盖（node-reset / etcd-remove-member）+ 双人批准 + 季度故障演练 | 高 | P1 稳定后 |

**需要你决策的两点**
1. **A 侧要不要真建 ops agent？** 建 = 对称互救，但要管凭据生命周期；不建 = 承认"人 + CI"，那就必须把 CI 授权做硬（P0 的 ②③ 不能省）。
2. **rescuer 用长期 admin + sealed，还是短 TTL 现签？** 前者简单但爆炸半径大，后者安全但对端必须可达。

---
本文由 ops-oc 起草（2026-12-08），依据当日实测证据；待评审后拆分为 P0–P3 的 issue。
