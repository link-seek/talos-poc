# NFS 搬到 Talos POC：方案与风险评估

> 状态：**方案（未执行）** ｜ 目标集群：`link-seek/talos-poc`（华为 CP + OCI worker）
> 源：`link-seek/infra` 的 `k8s/nfs/*`（k3s 上的 NFS server + provisioner + `nfs-omnara`）

## 0. 结论

- **只搬消费端（A）**：可行，推荐。Talos 只装 provisioner + StorageClass，继续用现有 NFS server；改动小、可回滚、数据不用复制。
- **连 NFS server 一起搬（B）**：可行但不建议在 2 节点 POC 做。Talos 默认没有 `nfsd`，要改镜像加扩展、加数据盘、加 Kyverno 例外，还要迁 `/exports` 数据。
- **长期（C）**：Ceph/Rook 或外置 NAS；NFS 单点不适合作为企业云主存储。

## 1. 现状

`link-seek/infra/k8s/nfs/`：

| 文件 | 关键内容 |
|---|---|
| `server.yaml` | `privileged: true`；`/exports` 用 `local-path` 20Gi；钉死 k3s 主节点 `ecs-ies-euleros-jmupervm-xieyucheng`；Service 固定 ClusterIP `10.43.200.200` |
| `exports-configmap.yaml` | NFSv4-only：`/exports *(rw,sync,no_subtree_check,no_root_squash,fsid=0)`，客户端挂 `server:/` |
| `provisioner.yaml` | `nfs-subdir-external-provisioner`；`NFS_SERVER=10.43.200.200`，`NFS_PATH=/` |
| `storageclass.yaml` | `nfs-omnara`；`nfsvers=4.1`；`Retain`；`archiveOnDelete: "false"`；`Immediate` |

Talos POC：

- `talos/schematic.yaml` 目前只有 `siderolabs/tailscale`。
- 没有 `local-path` / Longhorn / Ceph。
- `apps/kyverno-policy.yaml` 的 `disallow-privileged` 是 **cluster-wide**。
- 2 节点：华为 CP + OCI worker；跨云走 KubeSpan/Tailscale。


## 1.1 官方口径（Sidero 文档）

Sidero 的 Storage 文档没有一句“NFS 必须在集群外”的硬性规定，但三条原文已经把方向说死：

1. **NFS 章节**：
   > "NFS is slow, has all kinds of bottlenecks involving contention, distributed locking, single points of service, and more. However, it is supported by a wide variety of systems, such as NetApp storage arrays."
   >
   > "The NFS client is part of the `kubelet` image maintained by the Talos team."

2. **mount-many 警告**：
   > "Please note that *most* people should not use mount-many semantics. NFS is pervasive because it is old and easy, *not* because it is a good idea. There are all manner of locking, performance, change control, and reliability concerns inherent in *any* mount-many situation, so we **strongly** recommend you avoid this method."

3. **参考架构（2025-05/2025-06）**：
   > "Alternatively, storage outside of the cluster can be consumed within a cluster, using providers such as: nfs-subdir-external-provisioner / csi-driver-iscsi."

同时，Talos 默认镜像**不带 `nfsd`**（NFS server），只有 NFS client；要在节点上跑 NFS server 得加 `siderolabs/nfsd`（extra）+ `nfs-server`/`nfs-utils`（contrib）扩展。

**所以官方推荐的实际形态是**：NFS server 在 Talos 集群之外（NAS/NetApp/另一个集群），Talos 里只跑 `nfs-subdir-external-provisioner` 或 NFS CSI 做消费端。路径 A 正是这个形态；路径 B 属于“能跑，但要加非 core 扩展”，不在官方推荐范围内。

## 2. 两种“搬”的定义

| | A：只搬消费端 | B：连 server 一起搬 |
|---|---|---|
| NFS server 位置 | 留在 k3s / 外置 NAS | 迁到 Talos 节点 |
| Talos 需要什么 | provisioner + StorageClass | `nfsd` 扩展 + 数据盘 + privileged 例外 + 数据迁移 |
| 数据 | 原地复用 | 复制 `/exports` |
| 停机 | 迁移窗口内短暂 | 节点升级/重启 + 拷贝窗口 |
| 推荐度 | ★★★★★ | ★★（仅在要退役 k3s NFS 时） |

## 3. 路径 A：只搬消费端（推荐）

### 3.1 目标架构

```
k3s 主节点（NFS server, /exports）
   │  2049/tcp（仅 tailnet，ACL 限制）
   ▼
Talos CP / worker（NFS client，内核自带）
   │  nfs-subdir-external-provisioner（nfs namespace）
   ▼
StorageClass nfs-omnara → PVC → Pod
```

### 3.2 前置检查

1. 确认 k3s 主节点的 **tailnet IP**（`tailscale status`）。
2. 从 Talos CP 测试 `2049/tcp` 可达（临时 debug Pod 或 `talosctl` 网络诊断）。
3. 确认 export 路径是 `/`（`fsid=0` 伪根），不是 `/exports`。
4. 确认 tailnet ACL 允许 `tag:talos-poc` → `tag:k3s` 的 `2049/tcp`，其余拒绝。
5. 确认 Talos 节点内核 NFS client：官方文档明确内置 `nfs/nfsv3/nfsv4`，无需装包。

### 3.3 k3s 侧：给 NFS Service 一个 Talos 可达地址

三选一：

| 方案 | 做法 | 优点 | 缺点 |
|---|---|---|---|
| **externalIPs（推荐）** | 给 `nfs/nfs-server` Service 加 `externalIPs: [<k3s 主节点 tailnet IP>]` | 不新增 Pod；NFSv4 单端口 | 依赖 kube-proxy 对 externalIPs 的规则；需要 ACL |
| Tailscale Service/Operator | 用 Tailscale Operator 把 Service 暴露到 tailnet | ACL 最干净 | 多一个组件 |
| NodePort + 端口映射 | `nodePort: 32049` → 2049 | 简单 | provisioner 自身的 `nfs` volume 不能指定端口，需要额外 TCP 代理；不推荐 |

`externalIPs` 片段：

```yaml
apiVersion: v1
kind: Service
metadata:
  name: nfs-server
  namespace: nfs
spec:
  externalIPs:
    - 100.x.y.z   # k3s 主节点 tailnet IP
  # 其余保持原样
```

同时把 export 从 `*` 收紧到具体客户端：

```
/exports 100.a.b.c(rw,sync,no_subtree_check,no_root_squash,fsid=0)
```

> `no_root_squash` 是 provisioner chown 子目录所需；因此 ACL 必须只放行 Talos 节点，不能放开到整个 tailnet。

### 3.4 Talos 侧：复用现有 provisioner

把 `infra/k8s/nfs/{namespace,rbac,provisioner,storageclass}.yaml` 复制到 `talos-poc`，只改：

```yaml
# provisioner.yaml
env:
  - name: NFS_SERVER
    value: 100.x.y.z      # k3s 主节点 tailnet IP
  - name: NFS_PATH
    value: /
```

```yaml
# storageclass.yaml
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: nfs-omnara
provisioner: link-seek/nfs-omnara
parameters:
  archiveOnDelete: "true"   # 迁移期建议 true，避免误删
reclaimPolicy: Retain
volumeBindingMode: Immediate
mountOptions:
  - nfsvers=4.1
```

Kyverno 影响：

- `disallow-privileged`：provisioner **不是** privileged，不触发。
- `restrict-image-registries` / `disallow-host-path` / `require-resources`：只作用于 `poc-demo`，`nfs` namespace 不受影响。
- 如果改用 `csi-driver-nfs`：node plugin 是 privileged，会被 `disallow-privileged` 拒绝，需要额外 namespace 例外；首版不建议。

### 3.5 数据复用（关键）

`nfs-subdir-external-provisioner` 的子目录规则是：

```
/exports/<namespace>-<pvc-name>
```

因此只要在 Talos 上用**同名 namespace + 同名 PVC**，就会落到同一个目录，数据无需复制。

注意事项：

1. 切换前**冻结旧集群写入**（scale 到 0 或停写），否则两边同时写会损坏。
2. 迁移期把 `archiveOnDelete` 设为 `true`；确认新集群读写正常后再决定是否改回。
3. 旧 PVC 不要急着删；保留到新集群验证完成。
4. 如果 PVC 名字变了，子目录也会变；这种情况才需要 `rsync` 复制。

### 3.6 验证

```bash
kubectl get sc nfs-omnara
kubectl -n poc-demo apply -f /tmp/test-pvc.yaml
kubectl -n poc-demo get pvc test-nfs        # 应为 Bound
kubectl -n poc-demo exec test-nfs -- sh -c 'echo hello > /data/x && cat /data/x'
# 跨节点：把 Pod 调度到 OCI worker，再读同一个 RWX PVC
```

再检查旧数据：

```bash
# 在 k3s 主节点
ls -la /exports/<namespace>-<pvc-name>/
```

### 3.7 迁移顺序

1. 测试 PVC（`poc-demo` 新建，不碰业务）。
2. `opencode-*` 数据（非关键，先验证长时间读写）。
3. `erpnext` / `infisical`（有状态，单独窗口；先备份）。
4. 观察 24–48h，再退役旧挂载。

### 3.8 回滚

- 删除 Talos 侧 PVC/StorageClass/provisioner；**不要删 `/exports` 数据**。
- 旧 k3s PVC 恢复写入；数据仍在原目录。
- 若已改过 `archiveOnDelete`，回滚前确认它不会在删 PVC 时清目录。

### 3.9 风险

| 风险 | 缓解 |
|---|---|
| `no_root_squash` + 宽 export | export 收紧到具体 IP；tailnet ACL 只放行 Talos |
| NFS 单点（k3s 主节点） | POC 接受；生产用 Ceph/NAS |
| `sync` 写延迟 | 先测 `dd`/fio；必要时评估 `async`（有丢数据风险） |
| 跨云 tailnet MTU 1280 | 大文件/数据库压测；必要时调 MTU |
| `archiveOnDelete: false` 误删 | 迁移期改 `true`；保留旧 PVC |
| 并发写 | 切换前冻结旧写入；禁止双活 |

## 4. 路径 B：连 NFS server 一起搬（不推荐，但可行）

### 4.1 硬门槛

1. **Talos 默认没有 `nfsd`**
   官方文档：NFS client 内置，NFS server 不带。要加扩展：
   - `siderolabs/nfsd`（extra tier，内核模块）
   - 可选 `siderolabs/nfs-server` / `siderolabs/nfs-utils`（contrib，用户态 daemon）
2. **需要数据盘**
   POC 没有 `local-path`；`/exports` 必须落到一块持久盘：
   ```yaml
   machine:
     disks:
       - device: /dev/vdb
         partitions:
           - mountpoint: /var/mnt/nfs
   ```
   （v1.14 推荐用 `UserVolumeConfig`；`machine.disks` 仍可用但已 legacy。）
   盘要先在 Terraform 里加（华为 EVS / OCI Block Volume）并挂到节点。
3. **Kyverno 例外**
   `disallow-privileged` 是 cluster-wide；`nfs-server` 是 privileged。需要给 `nfs` namespace 加例外，例如在 CEL 策略里用 `matchConditions` 跳过 `namespaceObject.metadata.name == 'nfs'`（按 Kyverno 1.20 语法实现）。
4. **2 节点单点**
   NFS server 只能钉在一台；节点挂了数据不可用。

### 4.2 步骤

1. Terraform 加数据盘（EVS/Block Volume），挂到目标节点。
2. 修改 `talos/schematic.yaml` 加 `siderolabs/nfsd`（+ 可选 nfs-server/nfs-utils），用 Factory 生成新 schematic ID，更新 `talos/schematic-id`。
3. `talos-upgrade` 升级目标节点（走 `nodes-prod` 审批；会重启）。
4. machine config 加盘并挂到 `/var/mnt/nfs`；确认 `talosctl get mounts`。
5. 给 `nfs` namespace 加 Kyverno 例外。
6. 把 `infra/k8s/nfs/server.yaml` 改造成 Talos 版：
   - 去掉 `local-path`，改用 `local` PV（node affinity 到目标节点）或直接 hostPath（需例外）；
   - 改 node affinity 到 Talos 节点；
   - 保留 `privileged` + `/etc/exports` ConfigMap。
7. 复制数据：旧 k3s `/exports` → 新 `/var/mnt/nfs`（`rsync -aHAX --numeric-ids`），校验 `sha256`/文件数。
8. 切 provisioner 的 `NFS_SERVER` 到新地址；验证后下线旧 server。

### 4.3 回滚

- 保留旧 k3s NFS server 与 `/exports` 不动，只切 provisioner 指向；
- 新 server 失败时把 `NFS_SERVER` 切回旧地址；
- Talos 节点升级失败按 `talos-upgrade` 的回滚/重装流程处理（Talos 没有 downgrade，回滚=重建）。

### 4.4 风险

- `nfsd` 是 extra tier，`nfs-server` 是 contrib；版本兼容要跟 Talos 版本对齐。
- 节点升级/重启 + 数据拷贝，停机窗口明显大于 A。
- 单点 + 本地盘，节点故障=数据不可用；除非再做备份/副本。
- Kyverno 例外会扩大 privileged 的允许面，需要单独 review。

## 5. 路径 C：长期

| 方案 | 适用 | 说明 |
|---|---|---|
| Ceph/Rook | 3+ 节点、裸盘、要 RWX/块/对象 | 企业云正解；POC 2 节点不够 |
| Longhorn | 2 节点可跑但无真正 HA | RWX 走 share-manager（内部也是 NFS），要 iSCSI/块设备 |
| 外置 NAS | 有现成 NAS/NetApp | 最省事，NFS/SMB 都行 |

## 6. 决策矩阵

| 维度 | A | B | C |
|---|---|---|---|
| 工作量 | 2–4h | 0.5–1 天 + 节点升级 | 数天 |
| 停机 | 迁移窗口短 | 节点重启 + 拷贝 | 新建集群 |
| 数据搬迁 | 不需要 | 需要 | 需要 |
| HA | 无（沿用单点） | 无 | 有（3+ 节点） |
| 长期维护 | 中 | 高 | 低（成熟方案） |

## 7. 验收清单（A）

- [ ] k3s 主节点 tailnet IP 确认，`2049/tcp` 从 Talos 可达
- [ ] export 收紧到具体 IP，tailnet ACL 只放行 Talos
- [ ] Talos `nfs` namespace + provisioner + `nfs-omnara` StorageClass 就绪
- [ ] 测试 PVC `Bound`，Pod 写入/读取成功
- [ ] 跨节点（OCI worker）读写同一 RWX PVC 成功
- [ ] 旧数据目录可见，校验文件数/大小
- [ ] Kyverno 无新 violation
- [ ] 回滚演练：删测试 PVC 不影响 `/exports`

## 8. 时间估算

- A：准备 1h + 实施 1–2h + 验证 1h；业务迁移另算窗口。
- B：Terraform/镜像 2–3h + 节点升级 1h + 数据拷贝（按 20Gi 估算）+ 验证 2h。

## 9. 附：需要改的文件

| 仓库 | 文件 | 改动 |
|---|---|---|
| `infra` | `k8s/nfs/server.yaml` 的 Service | 加 `externalIPs`（A） |
| `infra` | `k8s/nfs/exports-configmap.yaml` | `*` → 具体客户端 IP |
| `talos-poc` | 新增 `nfs/`（namespace/rbac/provisioner/storageclass） | A |
| `talos-poc` | `talos/schematic.yaml` + `schematic-id` | B：加 `siderolabs/nfsd` |
| `talos-poc` | `apps/kyverno-policy.yaml` | B：`nfs` namespace 例外 |
| `talos-poc` | `talos/patches/*.yaml` 或 `nodes.yaml` | B：数据盘挂载 |
| `infra/terraform` | 华为/OCI | B：新增数据盘 |

> 本文只出方案，未改任何集群/仓库配置。执行前需要单独确认。
