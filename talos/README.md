# talos/ — 集群节点层的唯一真相源

这一层负责 **Talos machine config**（OS/节点/KubeSpan/扩展），与 `apps/`（业务）、`clusters/`（集群插件）分离。
配置生成只用官方 `talosctl gen config`，仓里不再有自研 render/verify 逻辑。

## 文件

| 文件 | 作用 |
|---|---|
| `version` | Talos 版本单一来源 |
| `schematic.yaml` / `schematic-id` | Factory schematic（含 tailscale 扩展） |
| `nodes.yaml` | 每节点身份：角色、私网 IP、EIP、安装盘、tailnet hostname、cluster_endpoint |
| `secrets.enc.yaml` | 集群 secrets bundle，SOPS 密文（真值只在 CI 解密） |
| `patches/common.yaml` | DNS resolver / hostDNS / 镜像 mirror |
| `patches/installer.yaml` | 安装语义（wipe=true） |
| `patches/kubespan-l1.yaml` | KubeSpan 纯公网端点 |
| `patches/extension-tailscale.yaml` | Tailscale 扩展（authkey 由 SOPS/CI 解密注入） |
| `patches/tailscale-auth.enc.yaml` | reusable TS auth key，SOPS 密文 |
| `patches/post-controlplane.yaml` | 单 CP：删默认 NoSchedule taint |
| `patches/nodes/<name>.yaml` | 每节点：HostnameConfig / KubeSpan EIP / KubeNodeConfig / certSANs |

## 生成与收敛（全部官方命令）

```bash
# CI 正常路径：解密 SOPS -> 官方 gen config -> validate
SOPS_AGE_KEY_FILE=/tmp/age.key ./talos/scripts/gen-configs.sh

# 单机 dry-run（CI talos-apply / talos-verify 使用）
talosctl -e <tailnet-ip> -n <tailnet-ip> apply-config --dry-run --file out/<node>.yaml

# 收敛
talosctl -e <tailnet-ip> -n <tailnet-ip> apply-config --file out/<node>.yaml --mode try
```

## 纪律

1. **只存补丁，不存渲染产物**：`talosctl gen config` 每次从 Git+SOPS 生成完整配置。
2. **apply 前必须 dry-run**：`--dry-run` 输出 `No changes` 才算收敛；`talos-verify` 用这个判定漂移。
3. **密钥不进 Git 明文**：`secrets.enc.yaml` / `tailscale-auth.enc.yaml` 是 SOPS 密文；age 私钥只在 GitHub Secrets。
4. **不写死 tailnet IP**：拆建会重建 tailnet 设备，CI 用 `talos/scripts/talnet-ip.py` 现查。
5. **不用 full reset**：子网/安全列表只放行 mgmt 跳板进 50000，full reset 后远程建不回来；拆建走官方 staged + 擦 EPHEMERAL（见 `docs/runbooks/rebuild-official.md`）。

## 相关脚本

配置生成、tailnet 解析、节点统计等 CLI 在 `talos/scripts/`，索引见 [`talos/scripts/README.md`](scripts/README.md)；本目录其余部分只放声明式输入（`nodes.yaml` / `patches/` / `secrets.enc.yaml`），不放 `out/` 渲染产物。
