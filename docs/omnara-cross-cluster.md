> 2026-12-08 存档说明：hw41（192.168.1.41）已重装为 Talos CP，原 k3s（:6443/:16443）入口永久失效。本文仅保留历史记录，跨集群脚手架按 #110 T6 清理。

# Omnara 跨集群验证（Talos 跑软件 → k3s 跑机器）

> 目标：证明「Omnara 软件在一个集群（Talos POC），机器 Pod 在另一个集群（k3s）」的形态可用。
> 上游背景：`omnara-ai/omnara#878`（kubernetes provider 要求 plain Pod、远端 API 调用、无 kubeconfig）。

## 拓扑

| 组件 | 位置 | 地址 |
|---|---|---|
| Omnara api/worker/maintenance/web | Talos POC `omnara` ns（华为 CP） | `https://omnara.xieyucheng.top`（公网，Cloudflare Tunnel）／`https://omnara.192.168.1.76.nip.io:31724`（内网直连，自签 CA） |
| Cloudflare Tunnel connector | 同上，`cloudflared` 2 副本 | 回源 `https://192.168.1.76:31724`（noTLSVerify） |
| Postgres / Redis / rustfs | 同上，**emptyDir** | 集群内 Service |
| 机器 Pod | k3s `omnara-machines` ns | API `https://192.168.1.41:6443`（同 VPC 私网） |

Omnara 通过 SA `omnara-machines` 的长期 token + k3s CA 远端调用 k3s API；机器 Pod 启动后回调
`OMNARA_PUBLIC_URL`（现为 `https://omnara.xieyucheng.top`，走 Cloudflare 边缘，证书是公共 CA）。
如果希望机器 Pod 完全不依赖公网出口，可以把 `OMNARA_PUBLIC_URL` 换回
`https://omnara.192.168.1.76.nip.io:31724`（机器镜像内置 POC CA），但那样浏览器侧入口会与
PUBLIC_URL 不一致，登录/CSRF 会失败——POC 选公网域名。

## 部署清单

| 路径 | 内容 |
|---|---|
| `apps/omnara/namespace.yaml` | `omnara` ns（PSS baseline） |
| `apps/omnara/postgres.yaml` | Postgres 18 + emptyDir 10Gi |
| `apps/omnara/data.yaml` | valkey 9 + rustfs 1.0.4（均 emptyDir） |
| `apps/omnara/jobs.yaml` | rustfs-init（建桶）、migrate（goose） |
| `apps/omnara/app.yaml` | api（8080/8081 + NodePort 30080）、worker、maintenance、web |
| `apps/omnara/ingress.yaml` | ingress-nginx HTTPS（`omnara.xieyucheng.top` + `omnara.192.168.1.76.nip.io`，secret `omnara-poc-tls`） |
| `apps/omnara/tunnel.yaml` | cloudflared 2 副本（token 来自 Secret `omnara-tunnel`） |
| `apps/omnara/tunnel.json` | tunnel 声明：zone / hostname / origin / tunnel_name |
| `.github/workflows/cf-omnara-tunnel.yml` | 声明式对账 tunnel + DNS（plan/apply，org `CF_PARENT_TOKEN`） |
| `apps/kustomization.yaml` | 接入 Flux `./apps` |
| `.github/workflows/deploy-omnara.yml` | nodes-prod bootstrap：建密钥（不进仓）+ apply + 等待收敛 |
| `scripts/omnara_cross_cluster_validate.py` | 12 条验证矩阵（API + kubectl 证据） |

密钥/证书：`omnara-env`、`swr-pull`、`omnara-poc-tls` 由工作流/现场生成，不进仓。
POC 开 `OMNARA_ALLOW_INSECURE_DEV_DEFAULTS=1` + `OMNARA_EMAIL_DRIVER=console`（生产 overlay 不开）。

### 为什么还需要自签 HTTPS（内网那一跳）

`omnarad` 拒绝非 https 的远程 API URL（`API URL must use https unless the host is local`），
ingress 必须有 TLS；公网这一跳虽然由 Cloudflare 终止，cloudflared 回源仍然打 `https://…:31724`，
所以 ingress 继续用自签证书（tunnel 侧 `noTLSVerify` 跳过校验）。具体做法：

1. 生成 POC CA + 证书（SAN：`omnara.192.168.1.76.nip.io`、`192.168.1.76`）
2. `omnara-poc-tls` 交给 ingress-nginx 终止 TLS
3. 机器镜像 `link-seek/omnara-machine:poc-1` 内置同一个 CA（`update-ca-certificates`）：
   走公网域名时用不到（边缘是公共 CA），保留是为了内网 nip.io 回调仍可用

## P1 结果（2026-11-30，上一轮实例）

```
$ kubectl -n omnara get pods
api / worker / maintenance / web / postgres / redis / rustfs   1/1 Running
cloudflared                                                    2/2 Running
migrate / rustfs-init                                          Completed
$ curl --cacert poc-ca.crt https://omnara.192.168.1.76.nip.io:31724/healthz
200
$ curl .../install/omnarad.sh
200
```

注册 / 邮箱验证（console 日志取 token）/ 登录 / PAT / 建 org / 建 secret / 建池 / check-connection 全链路通过。

## 2026-12-05 重建后复验

上一轮实例在 12-04 的 Talos 重建中被替换，数据库是空的（`orgs/users/projects/machine_pools/machines = 0`）。
12-05 重新走了一遍跨集群链路，结论仍然成立：

```
check-connection                 204
建池                             201（poc-k3s-pool）
建机器                           201；machine active + connection_state=online
k3s Pod                          Running 1/1（omnara-mch-...，k3s 节点）
Pod spec                         shareProcessNamespace=true / automount=false /
                                 NET_RAW drop / RuntimeDefault / restartPolicy=Never /
                                 requests==limits / secret envFrom + ownerRef
删池                             204；Pod 和 per-machine Secret 一起消失，
                                 只留下 omnara-machines-token
```

当前保留的是**已配置但 0 台机器**的 `poc-k3s-pool`，`check-connection` 仍为 204；需要时可在
Omnara 里从该池拉起机器。

注意：当前运行的镜像是 `0.2.29-k8s.6`，**不接受** `provider_config.daemon_api_url`
（该字段在 11-30 的 fork 提交里才有）；因此本次 pool 的 `provider_config` 只有
`api_base_url` + `namespace`，机器回调用公共 `OMNARA_PUBLIC_URL`。公网入口在 CN 容器侧偶发
TLS 握手套接超时，daemon 日志会出现 `TLS handshake timeout`，但机器仍保持 online；这不影响
k3s Pod 生命周期。

## 公网入口（Cloudflare Tunnel）

```
浏览器 → Cloudflare 边缘（omnara.xieyucheng.top 的 CNAME → <tunnel-id>.cfargotunnel.com）
      → Cloudflare Tunnel（outbound-only）
      → cloudflared（ns omnara，2 副本，amd64）
      → https://192.168.1.76:31724（ingress-nginx，自签证书，noTLSVerify）
```

- **为什么新建 tunnel 而不是复用**：现有 tunnel 的 connector 不在 Talos 同 VPC，私网 `192.168.1.76`
  不可达；EIP 80/443 未放通；把 connector 放进集群就不用动安全组，也不依赖外部 connector 的网络。
- **声明式**：`cf-omnara-tunnel.yml` 幂等创建/更新 tunnel config 与 DNS CNAME，并把 tunnel token
  写进本仓 Secret `OMNARA_TUNNEL_TOKEN`；`deploy-omnara.yml` 再据此建/刷新 `omnara-tunnel`。
  不需要在 Cloudflare 控制台点任何东西，也不需要容器里的窄权限 token。
- **证书**：边缘用 Cloudflare 通用证书；回源这一跳是 `noTLSVerify`，POC 自签证书继续用。
  机器 Pod 回调用的是 `OMNARA_PUBLIC_URL`（公网域名 + 公共 CA），不再依赖内置 POC CA。
- **验证**（2026-12-01）：`/healthz` 100/100 200（avg 1.01s、TTFB 1.00s、max 2.26s）；
  `/` 50/50 200；`/install/omnarad.sh` 10/10 200（15 KB）；`/api/v1/me` 401 JSON、静态 JS 200。

## 调度约束

Omnara 全部镜像（api/worker/maintenance/web/postgres/valkey/rustfs/cloudflared）只有 **amd64**，
而两台 ARM worker 已按需求去掉 arm64 污点。因此所有 Pod 模板显式
`nodeSelector: kubernetes.io/arch=amd64`，否则会出现 `no match for platform in manifest`
（拉镜像失败）或 `exec format error`（容器起不来）。

副作用：这些 Pod 只能落在 CP 节点。Job（`rustfs-init`/`migrate`）的 pod 模板不可变，
所以 `deploy-omnara.yml` 每次 apply 前先删这两个 Job 再重建（两者都幂等）。

## 网络

Talos CP 与 k3s 节点同 VPC 同子网，但分属两个安全组；k3s 的 `sg-IES跳转机` 只放通「组内互访」。
该 SG 规则数已达 50 条上限（`VPC.9929`），因此把 k3s 的 SG **追加**到 Talos CP 的端口
（复用组内互访，不新增规则、不动现有 48 条入方向）：

```
$ kubectl exec（hostNetwork 的 flannel Pod）-- nc -z 192.168.1.41 6443
OPEN
$ Talos 业务 Pod
192.168.1.41:6443 OPEN
```

反向（k3s 机器 Pod → Talos `:31724`）由 Talos CP 的 `default` SG（`192.168.0.0/16` 全协议）放通。

## 验证矩阵与结果（2026-11-30，上一轮实例）

| # | 用例 | 结果 | 证据 |
|---|---|---|---|
| 1 | 正常连接 | ✅ | `POST /machine-pools/check-connection` → **204** |
| 2 | CA 错误 | ✅ | `422` · `tls: failed to verify certificate: x509: certificate signed by unknown authority` |
| 3 | token 乱码 | ✅ | `422` · `kubernetes credentials were rejected (HTTP 401): the ServiceAccount bearer token is expired or invalid` |
| 4 | 短 token 过期 | ✅ | 立即 `204`；过期后 `422` · `... token is expired or invalid` |
| 5 | API 不可达 | ✅ | `424 upstream_unavailable`；把同一 pool 的 `api_base_url` 切到死端口 16443 并等 150s，机器仍 `active`+`online`、`deleted_at=null`；恢复后仍 `active`+`online` |
| 6 | 建机器 | ✅ | machine `active` + `connection_state=online`；Pod `omnara-mch-bpdh...` 在 k3s `omnara-machines`，node `.41` |
| 7 | Pod spec | ✅ | `shareProcessNamespace=true`、`automountServiceAccountToken=false`、`restartPolicy=Never`、`seccompProfile=RuntimeDefault`、`capabilities.drop=[NET_RAW]`、requests==limits（`cpu=1`,`memory=2Gi`） |
| 8 | per-machine Secret | ✅ | `envFrom.secretRef=omnara-mch-...-env`；Secret `ownerReferences=[{kind:Pod,name:omnara-mch-...}]` |
| 9 | 配额打满 | ✅（quota 变体，已确认接受） | `403 ... exceeded quota: omnara-machines, requested: 20, used: 40, limited: 40`（k3s quota 控制器 used 卡死；节点 taint 不可用：只有 CP 可调度） |
| 10 | 镜像不存在 | ✅ | machine `provision_failed`；Pod `ImagePullBackOff` · `failed to resolve reference ".../omnara-does-not-exist:nope": not found` |
| 11 | 删除机器 | ✅ | 删池 `204`，Pod+Secret 一起消失；重复删 `404 not_found`（幂等） |
| 12 | 越权 | ✅ | 用该 token 在 `default` 建 Pod → `403 cannot create resource "pods" ... namespace "default"` |

### 各用例原始输出（节选）

**5（断连期间不判 gone）**

```
BEFORE  mch_agrcxl2uknycbdi3rhojhbrxma active online
pool update 200 {'api_base_url': 'https://192.168.1.41:16443', ...}
AFTER 150s mch_agrcxl2uknycbdi3rhojhbrxma active online deleted_at= None last_observed=2026-11-30T09:07:55Z
restore 200
AFTER RESTORE mch_agrcxl2uknycbdi3rhojhbrxma active online None
```

**2 / 3 / 5**

```json
{"code":"unprocessable","details":"... tls: failed to verify certificate: x509: certificate signed by unknown authority"}
{"code":"unprocessable","details":"kubernetes credentials were rejected (HTTP 401): the ServiceAccount bearer token is expired or invalid"}
{"code":"upstream_unavailable","details":"... dial tcp 192.168.1.41:16443: connect: connection refused"}
```

**7 / 8（`kubectl get pod -o yaml` 节选）**

```yaml
metadata:
  name: omnara-mch-bpdhtmvwtfnffgsxlzuxjy654y
  labels:
    omnara-installation: inst_agrcw7c7j55erc27u6zhyzbpyi
    omnara-machine: mch_agrcxapq2b3dhhobdyxeefv7du
spec:
  shareProcessNamespace: true
  automountServiceAccountToken: false
  restartPolicy: Never
  securityContext: {seccompProfile: {type: RuntimeDefault}}
  containers:
    - envFrom: [{secretRef: {name: omnara-mch-bpdhtmvwtfnffgsxlzuxjy654y-env}}]
      securityContext: {capabilities: {drop: [NET_RAW]}, seccompProfile: {type: RuntimeDefault}}
      resources:
        requests: {cpu: "1", memory: 2Gi, ephemeral-storage: 1Gi}
        limits:   {cpu: "1", memory: 2Gi, ephemeral-storage: 1Gi}
# secret ownerReferences:
#   [{apiVersion: v1, kind: Pod, name: omnara-mch-bpdhtmvwtfnffgsxlzuxjy654y, uid: f00e0537-...}]
```

**9（quota）**

```
launch machine provisioning failed ... error="kubernetes API returned HTTP 403:
pods \"omnara-mch-...\" is forbidden: exceeded quota: omnara-machines,
requested: limits.cpu=20,requests.cpu=20, used: limits.cpu=40,requests.cpu=40,
limited: limits.cpu=40,requests.cpu=40: permanent provider error"
```

**10（镜像不存在）**

```
machine state=provision_failed
pod status: Pending
ImagePullBackOff: Back-off pulling image ".../omnara-does-not-exist:nope":
  ErrImagePull: ... failed to resolve reference "...:nope": not found
```

**11（删除幂等）**

```
pool delete#1 204
pool delete#2 404 {"code":"not_found", ...}
k3s: pods=[]  secrets=[omnara-machines-token]   # 机器 Secret 已随 Pod 删除
```

**12（越权）**

```
Error from server (Forbidden): pods is forbidden: User
"system:serviceaccount:omnara-machines:omnara-machines" cannot create resource
"pods" in API group "" in the namespace "default"
```

## 复现方式

```bash
# 1) 建 CA + TLS secret
openssl ...  # SAN: omnara.192.168.1.76.nip.io / 192.168.1.76
kubectl -n omnara create secret tls omnara-poc-tls --cert=tls.crt --key=tls.key

# 2) 机器镜像（内置 CA）
#    基于 link-seek/buildpack-deps:24.04-curl，把 CA 写进
#    /usr/local/share/ca-certificates/ 后 update-ca-certificates
#    产物：swr.cn-north-9.myhuaweicloud.com/link-seek/omnara-machine:poc-1

# 3) k3s token
#    当前 k3s 已有 legacy Secret omnara-machines-token；也可用 infra omnara-token-mint.yml 现签

# 4) 跑矩阵（从容器/本机直连 NodePort，避开 Cloudflare 抖动；Host 必须是公共域名）
OMNARA_BASE=http://192.168.1.76:30080 \
OMNARA_ORIGIN=https://omnara.xieyucheng.top \
OMNARA_PAT=... OMNARA_ORG=... OMNARA_PROJECT=... \
K3S_CA_FILE=k3s-ca.pem K3S_TOKEN_FILE=k3s-token \
MACHINE_IMAGE=swr.cn-north-9.myhuaweicloud.com/link-seek/omnara-machine:poc-1 \
python3 scripts/omnara_cross_cluster_validate.py
```

> 脚本会为 NodePort 请求补 `Host: omnara.xieyucheng.top`；不补会被 API 的 Host 校验 404。
> 当前 `k8s.6` 镜像不支持 `daemon_api_url`，脚本已改为在 `OMNARA_DAEMON_API` 为空时省略该字段。

## 已确认接受的 POC 偏离（2026-11-30）

| 项 | 决定 |
|---|---|
| 用例 9（调度失败） | 接受 **quota 变体**：k3s `omnara-machines` 的 quota 控制器 `used` 计数在 Pod 删除后卡死，新请求到不了 scheduler；不对生产节点做 taint/cordon |
| S3 | 用集群内 rustfs（emptyDir，`http://rustfs:9000`）替代现网 `https://omnara-s3.linkseek.net.cn`；不把测试 artifact 写进生产桶 |
| SMTP | 用 `OMNARA_EMAIL_DRIVER=console`（验证链接打到 api 日志）替代 163 SMTP；不真发邮件 |
| token 有效期 | `--duration=2160h`（90 天），与目标括号里的命令一致；到期前用 `infra/omnara-token-mint.yml` 重签 |

## 遗留问题

- emptyDir：Pod 重建即丢库。验证期间 POC 节点出现过一次 Kyverno webhook 短暂不可用，导致
  Deployment 重建、Postgres 数据丢失，需重跑 migrate 并重建 org/pool。长期应换 local PV / NFS。
- api/worker/maintenance 的 memory 卷各自 emptyDir，不共享（生产是 NFS RWX）。
- k3s token：`--duration=2160h`（90 天）——**与目标括号里的命令一致，已确认接受**；到期前用
  `infra/omnara-token-mint.yml` 重签。apiserver 的 token 最短有效期是 10 分钟
  （`--duration=60s` 会被拒绝），过期用例用 10 分钟 token 验证。
- k3s `omnara-machines` 的 ResourceQuota 在 Pod 删除后曾出现 `used` 计数滞后；
  2026-12-05 复验时已恢复为 `0/20`，本次建/删机器未复现。
- 当前 k3s 使用的是 legacy Secret `omnara-machines-token`，本身不过期；若按 90 天策略轮换，
  用 `infra` 的 `omnara-token-mint.yml` 现签并更新 Omnara org secret。
- 自签 CA 的证书 1 年有效；机器镜像需与该 CA 同步更新。
- cloudflared quick tunnel 429（本验证最终没用它，改走 ingress-nginx）。
- flannel 不执行 NetworkPolicy：`omnara-machines` 的 metadata 封禁只是声明式。
- `podPidsLimit` 未设。
- POC 的 insecure dev（console 邮件）不可用于生产；生产用 SMTP + 公网 TLS。
- Omnara 镜像只有 amd64，`nodeSelector` 钉在 CP 节点；ARM worker 目前不承载 Omnara，
  要做 ARM 需要先出多架构镜像（opencode-tools 同理）。
- 公网入口的客户端 IP 依赖 `X-Forwarded-For` 链（Cloudflare → cloudflared → ingress-nginx），
  POC 未给 ingress 配 `proxy-real-ip-cidr`，审计里看到的可能是转发的内网地址。
