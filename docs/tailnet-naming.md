# Tailscale 网络命名统一（设计）

> 前置：`docs/node-naming.md`（K8s 节点命名规范）。本文解决 **tailnet 设备名混乱**：
> `talos-*` / `mesh-*` / `*-1` 后缀重复 / CI 临时设备混杂，且与 K8s 节点名不对应。
> 目标：**tailnet 名 = K8s 节点规范名**，临时设备单独前缀，陈旧设备有清理规则。

## 1. 现状（2026-12-08 实测快照）

| tailnet 名 | IP | 状态 | 实际是什么 |
|---|---|---|---|
| `talos-poc-cp` | 100.103.138.13 | 在线 | A 集群 CP1（K8s: host-192-168-1-76） |
| `talos-poc-cp-1` | 100.127.163.22 | **离线** | 旧注册残留（重装前设备） |
| `talos-hw21` | 100.92.157.97 | 在线 | A 集群 CP2（K8s: talos-hw21） |
| `talos-hw41`（未见） | — | — | A 集群 CP3，尚未接入 tailnet |
| `talos-poc-worker` | 100.99.14.109 | 在线 | A 集群 worker（nh6-3nd） |
| `talos-ali-sz-1` | 100.126.150.106 | 在线 | 阿里 worker（**带 -1 后缀**） |
| `talos-ali-sz` | 100.74.132.63 | **离线** | 旧注册残留 |
| `talos-dxp-hrb` | 100.71.71.93 | 在线 | OCI 东京 worker1 |
| `talos-dxp-hrb-1` | 100.124.44.25 | **离线** | 旧注册残留 |
| `talos-edk-lpt` | 100.78.139.91 | 在线 | OCI 东京 worker2 |
| `talos-edk-lpt-1` | 100.67.113.71 | **离线** | 旧注册残留 |
| `mesh-hw-69` | 100.93.119.21 | **离线 11h** | B 集群宿主（救生艇 CP） |
| `mesh-hw-21-1` | 100.100.246.95 | **离线 22h** | 宿主 mesh 设备（旧） |
| `mesh-hw-41-1` | 100.73.182.4 | 在线 | 宿主 mesh 设备 |
| `mesh-ali-gz` | 100.85.128.116 | **离线 1d** | 阿里宿主 mesh |
| `mesh-oci-proxy` | 100.73.221.121 | **离线 10h** | OCI 代理（旧入口目标） |
| `ci-*`（多个） | 100.x | 临时 | GitHub runner（ephemeral，自动过期） |

**问题归纳**：
1. 同一台机器有 `X` 和 `X-1` 两个设备（重装导致新 key → 新设备）；
2. 命名前缀不统一（`talos-` / `mesh-`）；
3. tailnet 名与 K8s 名不对应（`talos-poc-cp` ↔ `host-192-168-1-76`）；
4. 陈旧设备长期占用（离线 10h–1d 仍在），影响 `talnet-ip.py` 解析（脚本按 hostname 前缀匹配、优先 online）。

## 2. 设备身份：一台机器 = 一个设备（重复设备必须删，改名救不了）

Tailscale 的设备身份由 **node key** 决定，**名字只是属性**。因此：

| 情形 | 结果 | 处理 |
|---|---|---|
| 同一 node key 改 hostname | 设备名**原地更新**，不产生新设备 | 直接改（前提 `TS_AUTH_ONCE=false`） |
| 节点重装 / 清 STATE / 换 key 后重新注册 | **新增一台设备**，旧设备以 offline 留存 → 出现 `X` 与 `X-1` | 改名无效，**必须删除旧设备** |
| 同一台机器跑两个客户端（宿主 mesh + Talos 扩展） | 两个设备（不同用途） | 按用途分别命名，明确归属，不能同名 |

**流程固定为：先去重（删旧设备）→ 再改名（原地更新）→ 最后验收。**

### 2.1 去重判定

1. 列出所有设备（含 offline）：
   ```bash
   tailscale status --json | jq -r '.Peer[] | [.HostName, .TailscaleIPs[0], (.Online|tostring), .LastSeen] | @tsv'
   ```
2. 对 `nodes.yaml` 中每台机器，确定其**当前**设备：满足「Online=true」且「该 IP 能连 Talos API 50000」；
3. 其余同前缀且 offline 的，判定为陈旧设备；
4. 删除前记录：设备名、IP、LastSeen、删除时间（写进跟踪 issue）。

### 2.2 删除操作

```bash
# 管理台：Admin console → Machines → 选中陈旧设备 → Remove
# 或 API（需 tailnet API key）
curl -X DELETE "https://api.tailscale.com/api/v2/device/<deviceId>" \
  -H "Authorization: Bearer $TS_API_KEY"
```

**删前必须确认该 IP 不是在用节点**（否则节点失联）：从任一在线节点执行
`talosctl -e <ip> -n <ip> version`，能通即视为在用，不可删。

### 2.3 去重后的期望状态

| 对象 | 设备数 | 名字 |
|---|---|---|
| 每台 A 集群节点 | **恰好 1** | `hw-cn9-cp1` … |
| B 集群节点 | 恰好 1 | `lb-cn9-cp1` |
| 宿主 mesh 客户端 | 恰好 1 | `host-hw-cn9-mesh1` 等 |
| CI | N（ephemeral 自动过期） | `ci-*` |

**验收**：`非CI设备数 == A节点数 + B节点数 + 宿主数`，且**不允许存在 `*-1` 这类副本**。

## 3. 命名规范

```
<云>-<区域>-<角色><序号>          # 与 K8s 节点一致
```

| 类别 | 规范 | 示例 |
|---|---|---|
| A 集群节点 | 同 `node-naming.md` | `hw-cn9-cp1`、`hw-cn9-cp2`、`hw-cn9-cp3`、`oci-tky-wk1`、`oci-tky-wk2`、`oci-tky-wk3`、`ali-sz-wk1` |
| B 集群（救生艇） | `lb-` 前缀 | `lb-cn9-cp1`（hw69）、`lb-tky-edge1`（OCI proxy） |
| 宿主/基础设施（非 K8s 节点） | `host-<云>-<区域>-<用途>` | `host-hw-cn9-mesh1`、`host-ali-sz-mesh1` |
| CI 临时 | `ci-<用途>-<runid>` | `ci-verify-1234`（ephemeral 自动过期） |
| 个人设备 | `<owner>-<device>` | `xyc-laptop`、`xyc-phone` |

**标签（tag）** 与名字分离，沿用现有：`tag:kb-node`（K8s 节点）、`tag:github`（CI）、`tag:lifeboat`（B 集群）、`tag:infra`（宿主/代理）。

## 4. 改名方式（Talos 节点）

Tailscale 设备名来自客户端上报的 hostname。Talos 由 `ExtensionServiceConfig` 注入：

```yaml
apiVersion: v1alpha1
kind: ExtensionServiceConfig
name: tailscale
environment:
  - TS_HOSTNAME=<新名>
  - TS_AUTH_ONCE=false      # 关键：允许重启后沿用同一身份
```

操作：
```bash
talosctl -e <ep> -n <ep> patch mc --patch @new-hostname.yaml --mode no-reboot
talosctl -e <ep> -n <ep> service ext-tailscale restart
```
- `TS_AUTH_ONCE=false` 时，重启不会产生新设备（沿用 node key），设备名会被更新；
- 若历史上是 `true`，重启会新建设备——那时必须先删旧设备，否则又出现 `-1` 后缀。

**同步修改**：`talos/nodes.yaml` 的 `tailscale_hostname` 必须一起改，否则 `talnet-ip.py` / `talnet-targets.py` 解析不到。

## 5. 执行顺序与风险

| 顺序 | 对象 | 风险 |
|---|---|---|
| 0 | **先去重：删除陈旧离线设备** | 无（删前确认 IP 不在用） |
| 1 | CI 临时设备 | 无（自动过期） |
| 2 | 陈旧离线设备（`*-1`） | 无（先确认离线 >7 天且非在用） |
| 3 | worker（`oci-tky-wk1/2/3`、`ali-sz-wk1`） | 低：ext-tailscale 重启约 5–10s |
| 4 | CP（`hw-cn9-cp1/2/3`） | 中：tailscale 重启瞬间节点间 KubeSpan/tailnet 抖动；**一次一台**，间隔等 Ready |
| 5 | B 集群（`lb-*`） | 中：救生艇自身通道，需在现场或经 LAN |

> **禁止**同时改 3 台 CP——etcd 心跳虽走 LAN（`advertisedSubnets` 已固定内网），但 tailnet 抖动会影响 apiserver 的 EIP/备用路径。

## 6. 验收

1. `tailscale status` 中所有在用设备名符合规范，无 `-1` 后缀；
2. `python3 talos/scripts/talnet-targets.py <ts.json>` 全节点解析成功；
3. `kubectl get nodes` 全 Ready，无 NotReady 抖动；
4. `talosctl etcd members` 3/3 稳定；
5. `talos-verify` 无漂移。

## 7. 回滚

- 每台改动前的 `TS_HOSTNAME` 记录在 issue；
- 改回并 `restart ext-tailscale` 即恢复；
- 若误删设备：用原 `TS_AUTHKEY` 重新 `tailscale up --hostname=<原名>` 重新注册（IP 可能变化，需同步 `nodes.yaml`）。

## 8. 与 K8s 改名的关系

两者独立，但建议顺序：**先统一 tailnet 名 → 再改 K8s hostname**（K8s 改名会重注册，tailnet 名若无 `TS_AUTH_ONCE=false` 会跟着变，先稳定 tailnet 可减少变量）。

---
由 ops-oc 起草（2026-12-08）。关联 `docs/node-naming.md`、#110。
