# 存储布局：Longhorn 专用数据盘（2026-12-08）

## 背景
2026-12-08 之前，Longhorn 只在 `.76` 有真正的数据盘；`hw21` / `hw41` / `ali-sz` 的"磁盘"其实是系统盘 `/var` 下的目录。后果：

- `hw21` 系统盘写满 → Longhorn 盘 0 GiB、不可调度；
- 11 个卷只有 1 个副本、全在 `.76` 一块盘上 → `.76` 盘故障即全部卷 faulted；
- 有状态应用无法漂移（卷跟着 `.76`）。

## 现状（已落地）

| 节点 | 设备 | 挂载点 | 容量 | Longhorn 盘名/tag |
|---|---|---|---|---|
| host-192-168-1-76 | vdb | `/var/mnt/seaweedfs` | 500G | `vdb` / tag `vdb` |
| talos-hw21 | vdb | `/var/mnt/longhorn` | 161G | `longhorn` / tag `vdb` |
| talos-hw41 | vdb | `/var/mnt/longhorn` | 161G | `longhorn` / tag `vdb` |
| talos-ali-sz | —（无独立盘） | `/var/mnt/seaweedfs/` | 系统盘 26G | `default-disk-*`，**已禁调度** |

副本策略：每个卷 **2 副本**（4 个关键卷 3 副本），分布在上述三块**独立盘**上。

## Talos 侧声明
`talos/patches/nodes/talos-hw21.yaml` 与 `talos-hw41.yaml` 内新增：

```yaml
apiVersion: v1alpha1
kind: UserVolumeConfig
name: longhorn
volumeType: disk
provisioning:
  diskSelector:
    match: disk.dev_path == '/dev/vdb'
filesystem:
  type: xfs
```

⚠️ 首次在已有分区表的盘上应用会失败（`mkfs.xfs: appears to contain a partition table (PMBR)`）。
处理：先用特权 Pod 把前 34MB 与末尾 34 扇区清零，再重放该配置（Talos 会自动重试）。

## Longhorn 侧配置（非 Git 管理，重建时需手工恢复）
```bash
# 1) 注册新盘
kubectl -n longhorn-system patch nodes.longhorn.io talos-hw21 --type merge -p \
 '{"spec":{"disks":{"longhorn":{"path":"/var/mnt/longhorn","allowScheduling":true,"diskType":"filesystem","tags":["vdb"]}}}}'
# hw41 同理
# 2) 旧系统盘目录停止调度 + 驱逐副本
kubectl -n longhorn-system patch nodes.longhorn.io talos-hw41 --type merge -p \
 '{"spec":{"disks":{"default-disk-fb0500000000":{"allowScheduling":false,"evictionRequested":true}}}}'
```

**关键点**：卷带有 `diskSelector: [vdb]`，新盘必须打 **tag `vdb`**，否则补副本失败：
```
Precheck failed ... disk tags [] do not match volume disk selector [vdb]
```

## 结果
- 26 个副本：`.76` 11、`hw21` 6、`hw41` 9，全部在独立数据盘；
- 系统盘不再承载副本；
- 有状态应用具备"任一节点故障仍可从另一副本恢复"的能力（仍需注意：RWO 卷 attach 时会有 detach/attach 窗口）。
