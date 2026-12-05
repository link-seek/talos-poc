#!/usr/bin/env bash
# 节点重建后：把 tailnet 设备重新打上 tag:oci（否则 ACL 不允许节点互访）。
# 依赖：gh 已登录，且有 link-seek/infra 的 workflow_dispatch 权限。
set -euo pipefail
DEVICES=("$@")
if [ ${#DEVICES[@]} -eq 0 ]; then
  DEVICES=(talos-poc-cp talos-poc-worker)
fi
for d in "${DEVICES[@]}"; do
  echo "== tag $d =="
  gh workflow run ts-acl-apply.yml --repo link-seek/infra \
    -f mode=tag-device -f device="$d" -f tags=tag:oci -f confirm=yes
done
echo "已触发；查看结果： gh run list --repo link-seek/infra --workflow ts-acl-apply.yml --limit 3"
