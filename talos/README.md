# talos/ — 集群节点层的唯一真相源

这一层负责 **Talos machine config**（OS/节点/KubeSpan/扩展），与 `apps/`（业务）、`clusters/`（集群插件）分离。

## 文件

| 文件 | 作用 |
|---|---|
| `version` | Talos 版本单一来源 |
| `schematic.yaml` | 系统扩展清单（Factory schematic 输入） |
| `nodes.yaml` | 每节点身份：角色、私网/IP、EIP、tailnet、安装盘、hostname |
| `patches/common.yaml` | DNS resolver、hostDNS |
| `patches/kubespan-l1.yaml` | L1：KubeSpan 纯公网端点 |
| `patches/kubespan-l0.yaml` | L0：公网优先 + tailnet 兜底（与 L1 二选一） |
| `patches/extension-tailscale.yaml` | Tailscale 扩展（authkey 由 CI 注入） |
| `patches/controlplane.yaml` | 控制面额外 SAN |
| `managed-keys.yaml` | 漂移比对范围（只比受管字段，忽略证书/令牌轮转） |
| `render.py` | 渲染每节点完整 machine config |
| `verify.py` | 只读漂移检查（CI `talos-verify` 使用） |

## 两种模式

```bash
# 1) 用 secrets + 补丁渲染（CI 正常路径；secrets 来自 GitHub Secret / SOPS）
python3 talos/render.py --secrets /run/secrets/secrets.yaml --out out/

# 2) 从现网引导（首次 codify / 灾备重建）：抓取现网配置，剔除受管字段后重新打补丁
python3 talos/render.py --from-live --talosconfig ~/.talos/config --out out/

# 漂移检查（只读，非零退出即漂移）
python3 talos/verify.py --talosconfig ~/.talos/config
```

## 纪律

1. **永不 `talosctl patch mc`**：Talos 对 list 是追加合并，补丁会越打越长；只能「渲染完整配置 + `apply-config`」。
2. **渲染结果才允许 apply**：`apply-config --dry-run` 必须显示无变更，才允许 `--mode=try`。
3. **密钥不进 Git**：`TS_AUTHKEY`、CA、token 由 CI 注入；仓库可以是 public。
4. **漂移只比受管字段**：`upgrade-k8s` 会轮转证书，全量比对必然误报（见 Sidero 文档 "reproducible machine configuration"）。
