# 节点配置声明化：首次 codify 与漂移收敛（2026-11-29）

## 发现的漂移（verify.py 输出）

```
== host-192-168-1-76 (controlplane): 13 checks, 1 DRIFT
   - UnattendedInstallConfig.installer.image: want='factory...4a0d65...:v1.14.7' got='factory...376567...:v1.14.7'
== talos-nh6-3nd (worker): 13 checks, 3 DRIFT
   - ResolverConfig.nameservers: want=[223.5.5.5,119.29.29.29] got=None
   - ExtensionServiceConfig.environment[TS_EXTRA_ARGS]: want='--accept-dns=false' got=None
   - machine.certSANs: missing ['10.0.0.248','129.203.168.107']
```

第 1 条是真实隐患：CP 的 `machine.install.image` 还指向**不含 tailscale 扩展**的旧 schematic，一旦 `talosctl upgrade` 或重装，节点会丢掉 Tailscale。

## 收敛方式

```bash
python3 talos/render.py --from-live --out out          # 从现网取 base，剔除受管字段后重新打补丁
talosctl -e <ep> -n <ep> apply-config --file out/<node>.yaml --mode=no-reboot
```

> 用 `--mode=no-reboot` 是因为本次变更（install image、resolvers、扩展 env、certSANs）都不需要重启；
> 其余场景（KubeSpan/扩展安装）走 `--mode=try`，5 分钟内不健康自动回滚。

## 结果

```
== host-192-168-1-76 (controlplane): 13 checks, OK
== talos-nh6-3nd (worker): 13 checks, OK
RESULT: checks=26 drift=0 errors=0

talosctl apply-config --dry-run --file out/...  ->  No changes.
talosctl apply-config --dry-run --file out/...  ->  No changes.
```

## 经验

1. `talosctl patch mc` 对 list 是**追加合并**，所以仓库里只存补丁、运行时只做「完整渲染 + apply」。
2. `machine.install.image` 必须跟 schematic 一起纳入受管字段，否则升级会静默丢扩展。
3. 漂移比对要排除证书/令牌（`upgrade-k8s` 会轮转），否则永远红灯。
