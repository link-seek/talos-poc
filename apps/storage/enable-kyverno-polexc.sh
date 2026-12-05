#!/bin/bash
# 启用 Kyverno PolicyException（仅放行 exceptionNamespace=longhorn-system 的异常），用于让 longhorn-system 的 privileged/hostPath 通过校验。
set -euo pipefail
NS=kyverno; D=kyverno-admission-controller
kubectl -n $NS get deploy $D -o json > /tmp/kyv.json
python3 - <<'PY'
import json
d=json.load(open('/tmp/kyv.json'))
c=d['spec']['template']['spec']['containers'][0]
args=c.get('args',[])
out=[]; has_en=False; has_exc=False
for a in args:
    if a.startswith('--enablePolicyException'):
        out.append('--enablePolicyException=true'); has_en=True
    elif a.startswith('--exceptionNamespace'):
        out.append('--exceptionNamespace=longhorn-system'); has_exc=True
    else:
        out.append(a)
if not has_en: out.append('--enablePolicyException=true')
if not has_exc: out.append('--exceptionNamespace=longhorn-system')
c['args']=out
d.pop('status',None)
json.dump(d,open('/tmp/kyv2.json','w'))
print('new args:', out)
PY
kubectl replace -f /tmp/kyv2.json
kubectl -n $NS rollout status deploy/$D --timeout=200s
echo "== args now =="
kubectl -n $NS get deploy $D -o jsonpath='{.spec.template.spec.containers[0].args}{"\n"}'
