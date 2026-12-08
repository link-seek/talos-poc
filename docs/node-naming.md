# 节点命名规范与改名流程（2026-12-08）

> 背景：现有节点名来源不一（`host-192-168-1-76` / `talos-hw21` / `talos-dxp-hrb` …），
> 无法从名字判断云厂商、区域、角色、规格。本文定义规范，并给出改名的影响面与操作顺序。

## 1. 现状对照

| 现有节点名 | 规范名 | 云 / 区域 | 角色 | 规格 | 公网 |
|---|---|---|---|---|---|
| `host-192-168-1-76` | `hw-cn9-cp1` | 华为 cn-north-9（IES） | control-plane | 4C / 16G | 121.37.127.178 |
| `talos-hw21` | `hw-cn9-cp2` | 华为 cn-north-9 | control-plane | 16C / 64G | 121.37.127.187 |
| `talos-hw41` | `hw-cn9-cp3` | 华为 cn-north-9 | control-plane | 8C / 32G | 121.37.127.182 |
| `talos-ali-sz` | `ali-sz-wk1` | 阿里云 cn-shenzhen | worker | 2C / 1.4G | 出口 120.77.76.20 |
| `talos-dxp-hrb` | `oci-tky-wk1` | OCI ap-tokyo-1 | worker (arm64) | 1C / 5.4G | 168.110.31.221 |
| `talos-edk-lpt` | `oci-tky-wk2` | OCI ap-tokyo-1 | worker (arm64) | 1C / 5.4G | 168.110.17.207 |
| `talos-nh6-3nd` | `oci-tky-wk3` | OCI ap-tokyo-1 | worker | 2C / 0.5G | 129.203.168.107 |

> 云厂商/区域取自节点 `topology.kubernetes.io/region`；规格取自 `status.allocatable`。

## 2. 命名规范

```
<云>-<区域简写>-<角色><序号>
```

| 段 | 取值 |
|---|---|
| 云 | `hw`=华为云 / `ali`=阿里云 / `oci`=Oracle |
| 区域 | `cn9`=cn-north-9 / `sz`=cn-shenzhen / `tky`=ap-tokyo-1 |
| 角色 | `cp`=control-plane / `wk`=worker / `edge`=边界 |
| 序号 | 从 1 开始，不补零 |

示例：`hw-cn9-cp1`、`oci-tky-wk2`、`ali-sz-wk1`。

## 3. 已做的低风险改进：显示名注解

不改 hostname，只加注解（可随时删除，零风险）：

```bash
kubectl annotate node <node> \
  "ops.link-seek/display-name=hw-cn9-cp2 (华为 控制面·16C64G·EIP 121.37.127.187)" --overwrite
```

查看：
```bash
kubectl get nodes -o custom-columns=\
'NAME:.metadata.name,DISPLAY:.metadata.annotations.ops\.link-seek/display-name,STATUS:.status.conditions[-1].type'
```

## 4. 真改名（hostname）的影响面

K8s 的 node name 不可原地修改，只能**删除 Node 对象 + 改 hostname + 重新注册**。牵连：

| 牵连项 | 影响 | 处理 |
|---|---|---|
| **etcd member 名**（= hostname） | CP 改名后新 member 加入，旧 member 残留 → 占 quorum | 改名前 `etcd remove-member`，改后等待新 member 同步 |
| **Longhorn `nodes.longhorn.io`** | 对象名 = node 名；改名后旧对象残留、该节点副本变孤儿 | 删除旧 longhorn node 对象；确保卷 ≥2 副本后再做 |
| **KubeSpan 对端** | 对端按 hostname 识别 | 改名后自动重新配对，但期间网络抖动 |
| **PV / 调度** | Longhorn 副本临时 degrade | 有 2 副本时可自愈 |

**风险等级**：worker 中（可接受）；CP 高（etcd 成员变更）。

## 5. 改名操作顺序（等维护窗口）

1. 确认目标卷副本 ≥2 且 healthy（`kubectl -n longhorn-system get volumes.longhorn.io`）；
2. etcd 快照（CP 必须）：`talosctl etcd snapshot`；
3. **先 worker 后 CP**，每次一台：
   - `kubectl drain <node> --ignore-daemonsets --delete-emptydir-data`
   - 改 Talos `HostnameConfig.hostname` → `talosctl patch mc` → 重启
   - 节点以新名注册 → `kubectl delete node <旧名>`（仅删对象）
   - 清理旧 `nodes.longhorn.io/<旧名>`
   - `kubectl uncordon <新名>`
4. CP 改名额外步骤：`talosctl etcd remove-member <旧 member id>` → 等待新 member `STARTED`；
5. 全部完成后 `talos-verify` 应无漂移（`nodes.yaml` 同步更新）。

## 6. 回滚

- 每台改名前的 hostname 记录在 issue 里；
- 改回原 hostname 同样走"patch mc + 重启 + 删对象"；
- etcd 成员异常时：用改名前的快照 `bootstrap --recover-from`（成本高，故 CP 改名放在最后）。

## 7. 新节点规则

新增节点直接用规范名，不再沿用旧习惯；`talos/nodes.yaml` 的 `name` 与 `tailscale_hostname` 保持一致。

---
由 ops-oc 起草（2026-12-08）。关联 #110（A 集群整改）、#174（存储/可用性路线图）。
