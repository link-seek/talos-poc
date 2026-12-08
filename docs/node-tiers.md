# 节点角色与容量划分（2026-12-08 确认）

> 原则：**小机器只做出入口，业务只跑在大机器上，数据盘只在华为。**

## 1. 三层划分

| tier | 节点 | 规格 | 允许跑什么 | 禁止 |
|---|---|---|---|---|
| **edge（出入口）** | `talos-ali-sz`（阿里深圳）、`talos-nh6-3nd`（OCI 东京） | 1.4 GiB / 0.45 GiB | ingress、socat 转发、go-policy 代理、cloudflared 等**流量组件** | 业务 Pod、有状态应用、Longhorn 副本 |
| **workload（业务）** | `host-192-168-1-76`、`talos-hw21`、`talos-hw41`（华为）；`talos-dxp-hrb`、`talos-edk-lpt`（OCI 东京 ARM） | 15G–64G / 4C–16C | 全部业务、控制器、Longhorn 组件 | — |
| **storage（数据）** | `host-192-168-1-76`（vdb 500G）、`talos-hw21`（vdb 161G）、`talos-hw41`（vdb 161G） | — | Longhorn 副本 | 非华为节点承载数据盘 |

> 数据盘只在华为三台；`talos-ali-sz` 与 `talos-nh6-3nd` **没有**数据盘（此前用系统盘目录凑的已停用）。

## 2. 实现机制（沿用仓库既有约定，不另造）

**taint**（`talos/patches/kubenode-worker.yaml` 已定义）：

```yaml
apiVersion: v1alpha1
kind: KubeNodeConfig
labels:
  topology.kubernetes.io/region: ap-tokyo-1
taints:
  dedicated: egress:NoSchedule
```

- edge 节点：`dedicated=egress:NoSchedule`
- 需要跑在 edge 的组件必须显式带 toleration：
  ```yaml
  tolerations:
    - {key: dedicated, operator: Equal, value: egress, effect: NoSchedule}
  ```

**标签**（仅用于观测/选择，不影响调度）：

| label | 值 |
|---|---|
| `node.link-seek/tier` | `edge` / `workload` |
| `node.link-seek/size` | `small`（1.4G / 0.45G 那两台） |

## 3. 现状（2026-12-08 实测）

| 节点 | tier | taint | 运行中 pod |
|---|---|---|---|
| host-192-168-1-76 | workload | — | 62 |
| talos-hw21 | workload | — | 29 |
| talos-hw41 | workload | — | 12 |
| talos-dxp-hrb | workload | `arch=arm64:NoSchedule` | 2 |
| talos-edk-lpt | workload | `arch=arm64:NoSchedule` | 2 |
| talos-nh6-3nd | edge | `dedicated=egress` | 9（入口类） |
| talos-ali-sz | edge | `dedicated=egress` + 不可达 | 0（节点失联） |

汇总：workload 107 / edge 9。

## 4. 已知问题：talos-ali-sz 失联

- 现象：2026-12-08 14:16 起 kubelet 停止上报；Talos API（tailnet 与内网）均超时；Longhorn manager/csi 在该节点 CrashLoop。
- **根因之一**：曾把 `opencode`（request 1Gi / limit 8Gi）调度到该节点（1.4GiB），内存被打爆。
- 已处理：cordon、强制删除卡住 Pod、Longhorn 停用其系统盘目录、opencode 加 `node.link-seek/size != small` 硬约束。
- **待办**：需要云侧（阿里 ECS 控制台/API）重启或升配该机；本维护台没有阿里云凭据。

## 5. 验证命令

```bash
# tier 分布
kubectl get pods -A -o json | jq -r '.items[] | select(.status.phase=="Running") | .spec.nodeName' | sort | uniq -c

# 确认业务没跑到 edge
kubectl get pods -A -o wide | awk '$7=="talos-nh6-3nd"||$7=="talos-ali-sz"'

# 确认 edge 节点上的 taint
kubectl get node talos-nh6-3nd -o jsonpath='{.spec.taints}'
```

## 6. 落仓计划（尚未完成）

- [ ] 把 `dedicated=egress` 与 `node.link-seek/tier` 写进各节点的 `KubeNodeConfig`（Talos patch），当前为命令式
- [ ] 新增 `talos-ali-sz` 的节点 patch 与 `nodes.yaml` 条目（目前不在受管列表）
- [ ] 业务 Deployment 统一加 `nodeAffinity: tier=workload`（preferred）

---
由 ops-oc 起草（2026-12-08）。关联 #174（存储与可用性路线图）、`docs/node-naming.md`。
