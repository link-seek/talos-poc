# A 集群（talos-poc）整改任务与设计（2026-12-08）

## 0. 背景：一次 etcd quorum 级故障
- **根因**：A 是 2 control-plane（`.76` host-192-168-1-76 + `talos-hw21`），etcd 2 成员、quorum=2/2。`.76` 曾被重装，tailscale 以**新设备**重新注册，tailnet IP 从 `100.127.163.22` 漂移为 `100.103.138.13`；但 etcd 成员 peer URL 仍写死旧 IP `100.127.163.22:2380` → hw21 连不到 `.76` 的 etcd → 无 leader → 整个控制面宕机约 5h。
- **附带**：`.76` machine config 把 `ghcr.io` 镜像错指到 `swr.cn-north-9`（`skipFallback:true`，SWR 匿名 401）→ `.76` 拉不到 kubelet 镜像。
- **已做的恢复**（用 B 持有的 A admin 凭据）：从 hw21 的 etcd 数据目录（`talosctl cp /var/lib/etcd/member/snap/db`，quorum 丢失时 `etcd snapshot` 会失败）在 `.76` 执行 `bootstrap --recover-from=<db> --recover-skip-hash-check` 单成员恢复；修 `.76` 的 ghcr 镜像为 `ghcr.m.daocloud.io`；reboot 后 API 恢复（`192.168.1.76:6443` healthz=200）。

## 1. 当前 A 集群真实状态（2026-12-08 实测）
- 控制面：`.76` Ready（**单成员 etcd**，leader 健康）；`hw21` Ready 但 **etcd 未并入**（僵尸 etcd，未参与 quorum）。
- Worker：`talos-ali-sz` / `talos-nh6-3nd` Ready；**`talos-dxp-hrb` / `talos-edk-lpt` NotReady**（arm64、ap-tokyo-1，Kubelet stopped posting）。
- 工作负载：159 Pod 中 **43 个非 Running/Completed**。
- 存储：Longhorn 仅 `.76` 一个节点，`longhorn-manager` **CrashLoopBackOff**（重启 239/363），csi-*（attacher/provisioner/resizer/snapshotter）全部 Error，全部 volume **detached/faulted** → erpnext(mariadb)、infisical(postgres)、omnara 等有状态应用挂不上盘。
- 数据安全：业务数据在 `.76` 的 **vdb（/var/mnt/seaweedfs）数据盘**，恢复过程中未触碰、无损。

## 2. 整改任务（Tasks）
### T1 把 hw21 并回为有效 CP
- 先根治 IP 漂移：`cluster.etcd.advertisedSubnets` 固定到 `192.168.1.0/24`（内网），不再用 tailscale `100.x` 动态 IP 做 etcd peer。
- wipe hw21 的 EPHEMERAL → 用现有 `.76` 集群配置重新 join etcd；确认 `etcd members` 变 2 且 hw21 健康。
### T2 把 hw41 并入为 CP（**需决策**）
- 现状：`hw41`(192.168.1.41) 是 **EulerOS 2.0 + 单机 k3s（k3s-server 6443/10250）跑 langfuse**，并非 Talos。
- 要作为 A 的 Talos CP，必须**重装为 Talos**（会中断其上的 k3s/langfuse；vdb `/data` 数据盘保留，之后重部署）。**是否可重装待确认。**
### T3 目标拓扑：3 CP 真 HA
- 避免 2-CP（quorum=2/2，坏一台即全挂，正是本次病根）。目标 `.76 + hw21 + hw41` = 3 CP。
### T4 修东京 NotReady 节点（dxp-hrb / edk-lpt，arm64 ap-tokyo-1）
- Kubelet 自 18:11 停止上报（随本次控制面故障中断）。排查 kubelet / 网络 / KubeSpan，必要时重启或重装 rejoin。参考 `docs/arm-workers.md`。
### T5 修 Longhorn 存储
- 先修 `longhorn-manager` CrashLoopBackOff 与 csi 组件 Error，让 volume 恢复 attached/healthy；这是有状态应用恢复的**前提**。
### T6 修上层应用
- 依赖 T5：erpnext、infisical、cognee、omnara、opencode-ops(Pending) 等逐步恢复。

## 3. 设计与决策
- etcd 一律用**稳定内网网段**（`advertisedSubnets=192.168.1.0/24`），不再依赖 tailscale 动态 IP。
- **3 CP** 而非 2 CP（消除 quorum 陷阱）。
- 执行顺序：**存储(Longhorn) → 东京 worker → CP(hw21/hw41) → 上层应用**。
- 改动前先对 etcd 快照、machine config 做备份；**业务数据盘(vdb)不动**。
- 短期若不做 3 CP，至少保持单 CP(`.76`) + B 作为逃生通道（当前可接受的过渡）。

## 4. 关联变更（B 侧 talos-ops，需固化到 manifest）
- go-policy 代理（`apps/gateway/go-proxies.yaml`）：需加 `dnsPolicy: Default` + `dnsConfig.nameservers: [223.5.5.5, 1.1.1.1]`（原 `ClusterFirstWithHostNet` 导致转发上游超时 502，已在运行时修复）。
- ops-oc（`apps/ops-oc/deployment.yaml`）：需加 `envFrom: secretRef(ops-oc-env)`、`LITELLM_BASE_URL`、OCI/region 等 env（已运行时配置，仓库待同步）。

## 5. 证据 / 备份
- etcd 快照与恢复记录：`/home/xyc/.opencode/etcd-dr/`（`db21-etcd-snapshot.db`、`mc-*.yaml`、`RECOVERY-2026-12-08.md`）。
- 关键命令范式：
  - `talosctl cp /var/lib/etcd/member/snap/db .`（quorum 丢失时用它，别用 etcd snapshot）
  - `talosctl bootstrap --recover-from=<db> --recover-skip-hash-check`

---
> 本文由运维自动化生成，作为 A 集群整改的“任务 + 设计”帖子。
