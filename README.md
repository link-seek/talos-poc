# Talos 跨云 POC（华为云 + OCI）

Talos Linux + Kubernetes + Flux + Kyverno，跨云单集群；网络走 KubeSpan（数据面）与 Tailscale（运维面/兜底）两条通道。

## 现状

| 角色 | 位置 | 地址 | 版本 |
|---|---|---|---|
| control-plane | 华为云 ECS（cn-north-9） | 私网 `192.168.1.76`，EIP `121.37.127.178`，tailnet `100.123.248.30` | Talos v1.14.7 / K8s v1.37.1 |
| worker | OCI Tokyo（VM.Standard.E2.1.Micro） | 私网 `10.0.0.248`，公网 `129.203.168.107`，tailnet `100.99.14.109` | Talos v1.14.7 / K8s v1.37.1 |
| worker（arm64） | OCI Tokyo（A1.Flex 1 OCPU / 6 GB） | 私网 `10.0.0.166`，公网 `168.110.17.207`，tailnet `100.74.230.25` | Talos v1.14.7 / K8s v1.37.1 |
| worker（arm64） | OCI Tokyo（A1.Flex 1 OCPU / 6 GB） | 私网 `10.0.0.68`，公网 `168.110.31.221`，tailnet `100.80.60.101` | Talos v1.14.7 / K8s v1.37.1 |

集群组件：

- **GitOps**：`GitRepository`/`Kustomization` 同步本仓 `./apps`（`poc-demo` 里的 `demo-web` 在华为、`edge-oci` 在 OCI）
- **护栏**：Kyverno `ValidatingPolicy disallow-privileged`，特权 Pod 被拒（消息带 `(GitOps)`）
- **跨云数据面**：KubeSpan（WireGuard），`mtu: 1280`，Flannel VXLAN（手工把 `kube-flannel-cfg` MTU 调到 1200，Pod MTU 1150）

## 网络架构

```
华为 ECS 192.168.1.76 ──(KubeSpan/WireGuard over 公网 UDP 51820)── OCI 10.0.0.248
        │                                                              │
        └────────── tailnet 100.123.248.30 ──(TS/DERP)── 100.99.14.109 ┘
                         （运维通道 + 可选兜底候选）
```

- 两台节点都装了 `siderolabs/tailscale` 扩展（Factory schematic 带扩展），入网用 `link-seek/infra` 的 `ts-mint` 一次性密钥，随后用 `ts-acl-apply mode=tag-device` 改成 `tag:oci`。
- KubeSpan 端点通过 `KubeSpanEndpointsConfig.extraAnnouncedEndpoints` 手工宣告 EIP（`metal` 平台 / 云 VM 自己学不到公网地址）。
- 华为 SG 与 OCI 安全列表分别放行对端公网 IP 的 `51820/udp`。

## 两种模式（L0 / L1）

两者数据面都是 KubeSpan 公网直连，差别只在 **tailnet 是否作为 KubeSpan 的候选端点**。

| | L0：公网优先 + tailnet 兜底 | L1：纯公网，TS 只做运维 |
|---|---|---|
| KubeSpan 端点 | 公网 IP + `100.64.0.0/10` | 仅公网 IP |
| 公网路径劣化时 | 自动切 tailnet（再不行走 DERP） | 无自动兜底，靠上层重传/人工切换 |
| 封装层数 | 通常 1 层（公网），兜底时 2 层 | 恒 1 层 |
| 适用 | 链路抖动、要求可用性 | 追求零第三方依赖、链路可接受 |

### L1（当前部署）

两台节点相同的 KubeSpan 段：

```yaml
apiVersion: v1alpha1
kind: KubeSpanConfig
enabled: true
mtu: 1280
harvestExtraEndpoints: false
filters:
  endpoints:
    - 0.0.0.0/0
    - "!10.0.0.0/8"
    - "!172.16.0.0/12"
    - "!192.168.0.0/16"
    - "!100.64.0.0/10"
---
apiVersion: v1alpha1
kind: KubeSpanEndpointsConfig
extraAnnouncedEndpoints:
  - 121.37.127.178:51820   # CP 填自己的 EIP；worker 填 129.203.168.107:51820
```

### L0（保留兜底）

在 L1 的 `filters.endpoints` 里加回一行 `- 100.64.0.0/10`（允许 tailnet 地址参与广告），其余不变。

### 切换方法

⚠️ `talosctl patch mc` 对 **list 是追加合并**，改 filter 用 patch 会留下旧条目。必须走完整配置覆盖：

```bash
talosctl -n <node> get machineconfig -o yaml > mc.yaml
# 取出 spec 字段为 machineconfig（多文档 YAML），只修改 KubeSpanConfig.filters.endpoints
talosctl -n <node> apply-config --file <machineconfig> --mode=no-reboot
talosctl -n <node> get kubespanconfigs -o yaml   # 核对 endpointFilters
```

## 稳定性验证（2026-11-29，L1）

16 轮采样、约 19 分钟：

| 指标 | 结果 |
|---|---|
| CP peer `up` | 16/16，端点恒为 `129.203.168.107:51820` |
| worker peer `up` | 16/16，端点恒为 `121.37.127.178:51820` |
| 节点 Ready | 2/2（全部采样） |
| 跨云 Service（OCI Pod → 华为 Pod） | 16/16 成功 |
| KubeSpan handshake 间隔 | 中位 120s，最大 127s |
| Pod 间 RTT | 181–190ms（均值 183ms） |
| 丢包 | 均值 16.2%，区间 0–40%，5/16 轮为 0% |

独立验证：把 CP 的 `ext-tailscale` 停掉（`tailscale0` 地址数为 0）后，KubeSpan 仍在公网端点 `up`、两节点 Ready、跨云 Service 正常 → **数据面不依赖 Tailscale**。

结论：L1 在 19 分钟内零掉线、零端点漂移；唯一风险是跨境链路的 UDP 丢包（0–40% 波动），属于链路质量而非叠加层问题。

## 已知限制 / 坑

- **跨境链路丢包**：两个方向都有 10–20%（峰值 40%），TCP 可用但吞吐受限；要自动兜底就用 L0。
- **OCI 公网 IP 会变**：实例重建后需同步更新华为 SG 的 `51820/udp` 源地址与 `extraAnnouncedEndpoints`；建议后续给 OCI 预留固定公网 IP。
- **CP 的 node InternalIP 目前是 tailnet 地址** `100.123.248.30`：彻底卸载 Tailscale 前必须先把 kubelet 节点地址迁回私网，否则 Node/PodCIDR 会抖动。
- **控制面污点**：Talos 升级后会给 CP 重新加 `node-role.kubernetes.io/control-plane:NoSchedule`；单节点集群会导致 Kyverno 全部 Pending、webhook fail-closed 连 Pod 都建不了，需要手工 `kubectl taint ...-`（`cluster.allowSchedulingOnControlPlanes` patch 不生效）。
- **DNS**：华为 VPC DNS `100.125.1.250` 落在 `100.64.0.0/10` 内，会被 tailnet 路由抢走；节点必须显式配置 `ResolverConfig.nameservers: [{address: 223.5.5.5}]`（注意是对象数组）。Tailscale 扩展要加 `TS_EXTRA_ARGS=--accept-dns=false`。
- **Flux 拉 GitHub**：Go 1.24 的 ML-KEM ClientHello 在 GFW 下 100% `TLS handshake timeout`；给 source-controller 设 `GODEBUG=tlsmlkem=0,http2client=0` 后稳定。
- **MTU**：双层封装（KubeSpan+TS）时 Pod MTU 需压到 1150；`kube-flannel-cfg` 的 MTU 是手工改的，Talos 重建配置后可能回滚到 1420。

## 节点角色（2026-11-30）

分工和 k3s 一致：**华为 = 计算，OCI = 出口/边缘**。

| 节点 | 角色 | 约束 |
|---|---|---|
| `host-192-168-1-76`（华为 CP） | 计算 | 无 taint；`topology.kubernetes.io/region=cn-north-9` |
| `talos-nh6-3nd`（OCI worker） | 出口/边缘 | `dedicated=egress:NoSchedule`；`topology.kubernetes.io/region=ap-tokyo-1` |

- 声明在 `talos/patches/kubenode-{controlplane,worker}.yaml`（`KubeNodeConfig`）。
- 下发：`gh workflow run talos-node-role.yml -f node=talos-nh6-3nd -f patch=talos/patches/kubenode-worker.yaml`（走 `nodes-prod` 审批）。
- ⚠️ v1.14.7 实测：`KubeNodeConfig` 能写进 machineconfig，但不会 reconcile 到 Node 对象；workflow 实际用 cluster-admin `kubectl label/taint` 落地
  （官方对已注册节点的推荐方式）。节点重建/重装后需重跑一次。
- 只有带 `dedicated=egress:NoSchedule` toleration 的负载（当前是 `poc-demo/edge-oci`）才会落到 OCI。
- OCI 只有 1 GiB（allocatable 448 MiB），**不要往上面放计算**；系统组件 + 边缘探针约 625 MiB。

## 运维手册

```bash
# 集群状态
kubectl get nodes -o wide
kubectl -n flux-system get gitrepository,kustomization
kubectl get validatingpolicy

# KubeSpan（在华为 CP 上执行）
talosctl -e 192.168.1.76 -n 192.168.1.76 get kubespanpeerstatuses
talosctl -e 192.168.1.76 -n 192.168.1.76 get kubespanpeerspecs

# worker 的 Talos API：经 tailnet（容器/hw21 或 CP 侧 hostNetwork Pod）
talosctl --talosconfig <talosconfig> -e 100.99.14.109 -n 100.99.14.109 version

# 强制 Flux 重新拉取
kubectl -n flux-system annotate gitrepository talos-poc reconcile.fluxcd.io/requestedAt="$(date +%s)" --overwrite
```

## AI 运维半边

只读诊断 + PR 提案；集群写操作仍由流水线 + 人工闸门执行。详见 `docs/ai-ops.md`。

- `agent/mcp/profiles.yaml`：唯一只读工具面（talos / k8s / flux），无 apply/upgrade/reset
- `agent/triage.py`：issue → 只读排障 → 结构化根因（base64 藏在评论里）
- `agent/propose.py`：triage JSON → 最小 diff → 路径白名单 + 仓内校验 → PR（零集群权限）
- `apps/kyverno-policy.yaml`：6 条 CEL 策略（privileged/hostNamespace/hostPath/resources/latest/registry）
- `policy/check_manifests.py`：PR 阶段同规则检查；`talos/check_nodes.py`：节点声明校验（纯静态）
- `policy/k8s/ai-triage-rbac.yaml`：只读 SA（手工 apply，不进 Flux）
- CI：`ai-triage`（label `ai-triage`）、`ai-propose`（label `ai-propose`）、`ai-eval`、`policy-check`

快速自检（不需要集群/模型）：

```bash
./scripts/verify.sh
```

## 目录结构（声明式分层）

完整树、目录边界和命名约定见 [`docs/architecture/repo-layout.md`](docs/architecture/repo-layout.md)。

```
talos/            节点层：版本 / schematic / nodes.yaml / patch / SOPS secrets
talos/scripts/    Talos CLI：gen-configs / talnet-* / node_stats / 运维脚本
clusters/poc/     Flux 交付层：OCIRepository(SWR) + 各 Kustomization
apps/             业务工作负载（omnara / omnara-machines / demo）
addons/           集群插件（ingress-nginx / kyverno / metrics-server / flannel-mtu）
agent/            AI triage agent（代码 / prompts / schema / tests）
policy/           清单检查、RBAC、Kyverno 正反例
infra/terraform/  云资源（import 现有）
scripts/          仓库级 CLI（verify / omnara 跨集群验证）
docs/             架构、交付记录、runbook
```

`apps/` 下的演示清单：`apps/kyverno-policy.yaml`（禁止特权 Pod）、`apps/demo/`（`poc-demo` 命名空间、demo-web、edge-oci、ingress-demo）。

CI：`talos-verify`（漂移）、`talos-apply`（dry-run/try）、`talos-upgrade`（快照+逐台+失败即停+Environment 审批）、`artifact-push`（SWR 制品）、`tf-validate`、`policy-check`、`ai-triage`、`ai-propose`、`ai-eval`。

详见 `docs/gitops-rollout.md`。
## server / agent 对照

| k3s | Talos | 本集群 |
|---|---|---|
| server | `machine.type: controlplane` | `host-192-168-1-76` |
| agent | `machine.type: worker` | `talos-nh6-3nd` |

Talos 是整机 OS：同一镜像，角色由 machine config 决定（`talos/nodes.yaml` 的 `role`），不是"在已有系统上装 agent"。
K8s 侧的 role label / taint 由 `KubeNodeConfig` 声明（`talos/patches/nodes/*.yaml`，`talos-verify` 用官方 dry-run 校验）。
