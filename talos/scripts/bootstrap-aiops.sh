#!/usr/bin/env bash
# 一次性准备 AI triage 的最小只读身份（需要当前机器有 admin talosconfig + kubectl）。
# 本脚本只授予只读权限，不授予任何写权限；执行前请确认当前 context 是 POC 集群。
set -euo pipefail
cd "$(dirname "$0")/../.."

REPO="${REPO:-link-seek/talos-poc}"
CP="${CP:-$(python3 -c "import yaml;print([n['talos_endpoint'] for n in yaml.safe_load(open('talos/nodes.yaml'))['nodes'] if n['role']=='controlplane'][0])")}"

command -v talosctl >/dev/null || { echo "缺少 talosctl"; exit 1; }
command -v kubectl >/dev/null || { echo "缺少 kubectl"; exit 1; }
command -v gh >/dev/null || { echo "缺少 gh"; exit 1; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "== 1/3 只读 Talos 凭证（os:reader, 30 天） =="
talosctl -n "$CP" config new "$TMP/reader" --roles os:reader --crt-ttl 720h
base64 -w0 "$TMP/reader" | gh secret set TALOS_READER_CONFIG_B64 -R "$REPO"

echo "== 2/3 只读 K8s SA（ai-ops/ai-triage） =="
kubectl apply -f policy/k8s/ai-triage-rbac.yaml
TOKEN="$(kubectl -n ai-ops create token ai-triage --duration=2160h)"
SERVER="$(kubectl config view --minify -o jsonpath='{.clusters[0].cluster.server}')"
CA="$(kubectl config view --minify --raw -o jsonpath='{.clusters[0].cluster.certificate-authority-data}')"
cat > "$TMP/kubeconfig" <<EOF
apiVersion: v1
kind: Config
clusters:
  - name: talos-poc
    cluster:
      server: ${SERVER}
      certificate-authority-data: ${CA}
users:
  - name: ai-triage
    user:
      token: ${TOKEN}
contexts:
  - name: ai-triage
    context:
      cluster: talos-poc
      user: ai-triage
current-context: ai-triage
EOF
base64 -w0 "$TMP/kubeconfig" | gh secret set KUBECONFIG_B64 -R "$REPO"

echo "== 3/3 完成 =="
echo "还差模型凭证：设置 LITELLM_BASE_URL/LITELLM_API_KEY 或 OPENCODE_API_KEY，"
echo "然后合并 PR，给 issue 打 ai-triage 标签。"
