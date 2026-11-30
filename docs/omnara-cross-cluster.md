# Omnara 跨集群验证（Talos 跑软件 → k3s 跑机器）

> 目标：证明「Omnara 软件在一个集群（Talos POC），机器 Pod 在另一个集群（k3s）」的形态可用。
> 上游背景：`omnara-ai/omnara#878`（kubernetes provider 要求 plain Pod、远端 API 调用、无 kubeconfig）。

## 拓扑

| 组件 | 位置 | 地址 |
|---|---|---|
| Omnara api/worker/maintenance/web | Talos POC `omnara` ns（华为 CP） | api NodePort `192.168.1.76:30080` |
| Postgres / Redis / rustfs | 同上，**emptyDir** | 集群内 Service |
| 机器 Pod | k3s `omnara-machines` ns | API `https://192.168.1.41:6443`（同 VPC 私网） |

Omnara 通过 SA `omnara-machines` 的长期 token + k3s CA 远端调用 k3s API；机器 Pod 启动后回调
`OMNARA_API_URL=http://192.168.1.76:30080/api/v1`（`daemon_api_url`），不依赖公网。

## 部署清单

| 路径 | 内容 |
|---|---|
| `apps/omnara/namespace.yaml` | `omnara` ns（PSS baseline） |
| `apps/omnara/postgres.yaml` | Postgres 18 + emptyDir 10Gi |
| `apps/omnara/data.yaml` | valkey 9 + rustfs 1.0.4（均 emptyDir） |
| `apps/omnara/jobs.yaml` | rustfs-init（建桶）、migrate（goose） |
| `apps/omnara/app.yaml` | api（8080/8081 + NodePort 30080）、worker、maintenance、web |
| `apps/kustomization.yaml` | 接入 Flux `./apps` |
| `.github/workflows/deploy-omnara.yml` | nodes-prod bootstrap：建密钥（不进仓）+ apply + 等待收敛 |
| `scripts/omnara_cross_cluster_validate.py` | 12 条验证矩阵（API + kubectl 证据） |

密钥：`omnara-env`（DB 密码/加密密钥/签名密钥/S3 密钥）与 `swr-pull` 由工作流现建，不进仓。
POC 开 `OMNARA_ALLOW_INSECURE_DEV_DEFAULTS=1` + `OMNARA_EMAIL_DRIVER=console`（无公网 TLS、无 SMTP），
生产 overlay 不开。

## P1 结果（2026-11-30）

```
$ kubectl -n omnara get pods -o wide
NAME                          READY   STATUS      RESTARTS        AGE   IP            NODE
api-6977fbfc7-crmkc           1/1     Running     3 (8m40s ago)   8m59s 10.244.0.74   host-192-168-1-76
maintenance-c948686db-brq4m   1/1     Running     2 (8m35s ago)   8m59s 10.244.0.73   host-192-168-1-76
migrate-ft48g                 0/1     Completed   0               8m59s 10.244.0.77   host-192-168-1-76
postgres-6d99c7cb46-znlvd     1/1     Running     0               8m59s 10.244.0.72   host-192-168-1-76
redis-5749bd78fd-c8l2k        1/1     Running     0               8m59s 10.244.0.71   host-192-168-1-76
rustfs-59b47c7c64-r79z5       1/1     Running     0               8m59s 10.244.0.75   host-192-168-1-76
rustfs-init-2bkcd             0/1     Completed   0               8m59s 10.244.0.78   host-192-168-1-76
web-854bc4b6b-l6g8q           1/1     Running     0               8m59s 10.244.0.76   host-192-168-1-76
worker-578fdbf75b-dc66z       1/1     Running     2 (8m35s ago)   8m59s 10.244.0.79   host-192-168-1-76

$ kubectl -n omnara get jobs
NAME          STATUS     COMPLETIONS   DURATION   AGE
migrate       Complete   1/1           38s        8m59s
rustfs-init   Complete   1/1           39s        8m59s
```

- `/healthz` → 200，`/install/omnarad.sh` → 200（机器安装脚本可取）
- 注册 / 邮箱验证 / 登录 / PAT / 建 org / 建 secret / 建池 / check-connection 全链路已打通

## 网络前提（已解决）

Talos CP 与 k3s 节点同在 `192.168.1.0/24`，但分属两个安全组：

| 节点 | 安全组 |
|---|---|
| Talos CP `192.168.1.76` | `default`（`bdc71f16-858c-4c30-aadc-2cc4a200c1c8`） |
| k3s server `192.168.1.41` | `sg-IES跳转机`（`72bbf358-f056-4e98-830d-1b760a26cfe3`） |

k3s 的 SG 只放通「组内互访 + 白名单 IP」，Talos CP 不在组内，所以 Pod 探测 `192.168.1.41:6443`
先是 CLOSED。该 SG 规则数已达 50 条上限（`VPC.9929`），不能新增规则；改用**把 k3s 的 SG 追加到
Talos CP 的端口**上（复用「组内互访」规则，不新增任何规则、不改现有 48 条入方向）：

```
$ hcloud ECS NovaListServerSecurityGroups --server_id=58fc2143-...
SG: default
SG: sg-IES跳转机
```

验证：

```
# Talos 宿主机（hostNetwork 的 flannel Pod 里）
192.168.1.41:6443 OPEN   192.168.1.41:22 OPEN

# Talos 业务 Pod
192.168.1.41:6443 OPEN
121.37.127.182:6443 CLOSED   # 公网 EIP 未放通，走私网即可
```

反向（k3s 机器 Pod → Talos api:30080）本来就通：Talos CP 的 `default` SG 有 `192.168.0.0/16`
全协议入方向。

## 验证矩阵

由 `scripts/omnara_cross_cluster_validate.py` 驱动，逐条输出「期望 / 实际 / 证据」：

| # | 用例 | 期望 |
|---|---|---|
| 1 | 正常连接 | check-connection 204 |
| 2 | CA 错误 | 422 + x509/certificate 文案（不是超时） |
| 3 | token 乱码 | 422 + expired or invalid |
| 4 | 60s 短 token | 先 204，过期后 422 expired |
| 5 | API 不可达（允许列表内死端口） | 424 upstream_unavailable，已有机器不判 gone |
| 6 | 建机器 | Pod 落在 k3s `omnara-machines`，名字=allocation name，带 `omnara-installation`/`omnara-machine` 标签 |
| 7 | Pod spec | `shareProcessNamespace=true`、`automountServiceAccountToken=false`、drop `NET_RAW`、`RuntimeDefault`、`restartPolicy=Never`、requests==limits |
| 8 | per-machine Secret | `envFrom` 引用，`ownerReference` 指向 Pod |
| 9 | 调度失败 | unschedulable 文案 |
| 10 | 镜像不存在 | ImagePull/ErrImagePull 文案 |
| 11 | 删除机器 | Pod+Secret 一起删；重复删除幂等 |
| 12 | 越权 | 该 token 在 `default` 建 Pod → 403 |

运行方式：

```bash
OMNARA_BASE=http://127.0.0.1:18080 \
OMNARA_PAT=... OMNARA_ORG=org_... OMNARA_PROJECT=proj_... \
K3S_CA_FILE=k3s-ca.pem K3S_TOKEN_FILE=k3s-token \
K3S_SHORT_TOKEN_FILE=k3s-short-token TALOS_CA_FILE=talos-ca.pem \
MACHINE_IMAGE=swr.cn-north-9.myhuaweicloud.com/link-seek/buildpack-deps@sha256:... \
python3 scripts/omnara_cross_cluster_validate.py
```

## 已取得结果（2026-11-30，SG 打通后）

| # | 用例 | 实际 |
|---|---|---|
| 2 | CA 错误 | `422 unprocessable` · `tls: failed to verify certificate: x509: certificate signed by unknown authority` |
| 3 | token 乱码 | `422 unprocessable` · `kubernetes credentials were rejected (HTTP 401): the ServiceAccount bearer token is expired or invalid` |
| 5 | API 不可达（死端口 16443） | `424 upstream_unavailable` · `dial tcp 192.168.1.41:16443: connect: connection refused`（不是裸超时） |

> 用例 1/4/6–12 需要 k3s SA token（`infra` PR #988 的现签口），拿到后由上面的脚本一次跑完。

## 遗留问题

- emptyDir：Pod 重建即丢库；反复测需重跑 migrate 并重建 org/pool
- api/worker/maintenance 的 memory 卷各自 emptyDir，不共享（生产是 NFS RWX）
- k3s token 目前用 `kubectl create token --duration=2160h` 现签，需补轮换流程
- flannel 不执行 NetworkPolicy：`omnara-machines` 的 metadata 封禁只是声明式
- `podPidsLimit` 未设
- cloudflared quick tunnel 429（只影响 kind CI，不影响本验证）
- POC 的 insecure dev（http + console 邮件）不可用于生产
