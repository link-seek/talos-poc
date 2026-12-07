# 灰云域名自动 TLS（cert-manager + Let's Encrypt DNS-01）

解决：`home-oc.xieyucheng.top` / `opencode-ops.xieyucheng.top` 等灰云直连域名 443 只有
`TRAEFIK DEFAULT CERT`（自签），浏览器报证书错误。

方案：cert-manager（vendored 官方静态清单 v1.21.3）签一张通配符 `*.xieyucheng.top`（DNS-01 走 Cloudflare），设为 Traefik 默认证书。
**DNS 保持 proxied=false（灰云直连）**，大陆用户境内一跳，不绕 Cloudflare 境外边缘。

## 前置（一次性）

0. cert-manager 用仓内 `addons/cert-manager/install.yaml`（v1.21.3 静态清单）安装，不依赖 charts.jetstack.io。

1. **quay.io 镜像**：`talos/patches/common.yaml` 已加 quay.io → `quay.m.daocloud.io` 的 RegistryMirrorConfig；
   需 `talos-apply`/改机后生效（否则 cert-manager 镜像拉不动）。
2. **Cloudflare API Token**（Zone.DNS:Edit，限 `xieyucheng.top`）放进 Secret：
   ```bash
   kubectl -n cert-manager create secret generic cloudflare-api-token \
     --from-literal=api-token='<CF_TOKEN>'
   ```
   （若走 GitOps：做成 SOPS 密文 `addons/traefik-tls/cloudflare-token.enc.yaml`，由 kustomize-controller 解密。）
3. 集群 apply 两个 Flux Kustomization（或重建时 talos-rebuild 自动带）：
   ```bash
   kubectl apply -f clusters/poc/addons-cert-manager.yaml
   kubectl apply -f clusters/poc/addons-tls.yaml
   ```

## 验证

```bash
kubectl -n cert-manager get pods          # 3 个 controller Running
kubectl get clusterissuer letsencrypt-cloudflare -o wide   # Ready=True
kubectl -n traefik get certificate wildcard-xieyucheng -o wide  # Ready=True
kubectl -n traefik get secret wildcard-xieyucheng-tls      # 证书已签发
curl -vI https://home-oc.xieyucheng.top/ 2>&1 | grep -E 'subject|issuer|HTTP'
# 期望 issuer: Let's Encrypt，http 200
```

## 排障

- ClusterIssuer 不 Ready：`kubectl -n cert-manager logs deploy/cert-manager` 看 DNS-01 是否过了 Cloudflare。
- 证书 Ready 但 Traefik 仍用自签：确认 Traefik 的 CRD provider 是否 watch `traefik` 命名空间的 TLSStore；
  必要时在 IngressRoute 上显式 `tls.secretName: wildcard-xieyucheng-tls`。
