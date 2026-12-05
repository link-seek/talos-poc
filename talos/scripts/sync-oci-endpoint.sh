#!/usr/bin/env bash
# OCI 实例公网 IP 变化后，同步两处：
#   1) 华为 SG 的 KubeSpan 入站规则（udp/51820 来源）
#   2) worker 的 KubeSpanEndpointsConfig.extraAnnouncedEndpoints
# 用法：
#   HUAWEI_SG_AK=... HUAWEI_SG_SK=... talos/scripts/sync-oci-endpoint.sh [--dry-run]
# 说明：hcloud 默认 profile 的 AK 若没有 SG 权限，会报 explicit deny；此时用上面的环境变量。
set -euo pipefail

DRY="${1:-}"
IID="${OCI_INSTANCE_ID:-ocid1.instance.oc1.ap-tokyo-1.anxhiljrrk7og6qcrjql6a37bcupri5rhak3pcq745cfti3twknwbpweukcq}"
SG="${HUAWEI_SG_ID:-bdc71f16-858c-4c30-aadc-2cc4a200c1c8}"
RULE_DESC="kubespan-oci-talos4"
REGION_HW="${HUAWEI_REGION:-cn-north-9}"
WORKER="${WORKER_ENDPOINT:-100.99.14.109}"

AUTH=()
if [ -n "${HUAWEI_SG_AK:-}" ] && [ -n "${HUAWEI_SG_SK:-}" ]; then
  AUTH=(--cli-access-key="$HUAWEI_SG_AK" --cli-secret-key="$HUAWEI_SG_SK")
fi

NEW_IP="$(oci compute instance list-vnics --instance-id "$IID" --query 'data[0]."public-ip"' --raw-output)"
[ -n "$NEW_IP" ] || { echo "FAIL: 取不到 OCI 公网 IP"; exit 1; }
echo "OCI public ip: $NEW_IP"

RULE="$(hcloud VPC ListSecurityGroupRules/v3 --cli-region="$REGION_HW" --security_group_id.1="$SG" --limit=200 "${AUTH[@]}" 2>/dev/null \
  | python3 -c "import sys,json; rs=json.load(sys.stdin).get('security_group_rules',[]); print(next((r['id'] for r in rs if r.get('description')=='$RULE_DESC'),''))")"

if [ -n "$RULE" ]; then
  echo "update sg rule $RULE -> $NEW_IP/32"
  if [ "$DRY" != "--dry-run" ]; then
    hcloud VPC UpdateSecurityGroupRule/v3 --cli-region="$REGION_HW" --security_group_rule_id="$RULE" \
      --security_group_rule.remote_ip_prefix="$NEW_IP/32" \
      --security_group_rule.description="$RULE_DESC" "${AUTH[@]}" >/dev/null
  fi
else
  echo "create sg rule udp/51820 <- $NEW_IP/32"
  if [ "$DRY" != "--dry-run" ]; then
    hcloud VPC CreateSecurityGroupRule/v3 --cli-region="$REGION_HW" \
      --security_group_rule.direction=ingress \
      --security_group_rule.protocol=udp \
      --security_group_rule.multiport=51820 \
      --security_group_rule.remote_ip_prefix="$NEW_IP/32" \
      --security_group_rule.description="$RULE_DESC" \
      --security_group_rule.security_group_id="$SG" "${AUTH[@]}" >/dev/null
  fi
fi

echo "update worker extraAnnouncedEndpoints -> $NEW_IP:51820"
if [ "$DRY" != "--dry-run" ]; then
  cat <<YAML | talosctl -e "$WORKER" -n "$WORKER" patch mc --patch @-
apiVersion: v1alpha1
kind: KubeSpanEndpointsConfig
extraAnnouncedEndpoints:
  - $NEW_IP:51820
YAML
fi
echo "done"
