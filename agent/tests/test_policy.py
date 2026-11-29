import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from policy import check_manifests as cm  # noqa: E402

GOOD = """
apiVersion: apps/v1
kind: Deployment
metadata:
  name: good
  namespace: poc-demo
spec:
  template:
    spec:
      containers:
        - name: app
          image: swr.cn-north-9.myhuaweicloud.com/link-seek/edge-busybox:1.36
          resources:
            requests: {cpu: 10m, memory: 16Mi}
            limits: {cpu: 100m, memory: 64Mi}
"""


def mutate(old: str, new: str) -> str:
    return GOOD.replace(old, new)


class PolicyTest(unittest.TestCase):
    def test_good_manifest(self):
        self.assertEqual(cm.check_text("good.yaml", GOOD, "poc-demo"), [])

    def test_privileged(self):
        text = mutate(
            "      containers:",
            "      containers:\n        - name: bad\n          image: swr.cn-north-9.myhuaweicloud.com/link-seek/edge-busybox:1.36\n          securityContext: {privileged: true}\n          resources: {requests: {cpu: 10m, memory: 16Mi}, limits: {cpu: 100m, memory: 64Mi}}\n      #",
        )
        problems = cm.check_text("bad.yaml", text, "poc-demo")
        self.assertTrue(any("privileged" in p for p in problems))

    def test_latest_tag(self):
        text = mutate("edge-busybox:1.36", "edge-busybox:latest")
        self.assertTrue(any("latest" in p for p in cm.check_text("x.yaml", text, "poc-demo")))

    def test_missing_resources(self):
        text = GOOD.replace(
            "          resources:\n            requests: {cpu: 10m, memory: 16Mi}\n            limits: {cpu: 100m, memory: 64Mi}\n",
            "",
        )
        problems = cm.check_text("x.yaml", text, "poc-demo")
        self.assertTrue(any("resources" in p for p in problems))

    def test_host_path(self):
        text = mutate(
            "      containers:",
            "      volumes:\n        - name: host\n          hostPath: {path: /}\n      containers:",
        )
        self.assertTrue(any("host-path" in p for p in cm.check_text("x.yaml", text, "poc-demo")))

    def test_host_namespace(self):
        text = mutate("    spec:\n      containers:", "    spec:\n      hostNetwork: true\n      containers:")
        self.assertTrue(any("host-namespace" in p for p in cm.check_text("x.yaml", text, "poc-demo")))

    def test_registry(self):
        text = mutate("swr.cn-north-9.myhuaweicloud.com/link-seek/edge-busybox:1.36", "evil.example/app:1")
        self.assertTrue(any("registry" in p for p in cm.check_text("x.yaml", text, "poc-demo")))

    def test_namespace_filter(self):
        text = GOOD.replace("namespace: poc-demo", "namespace: other")
        self.assertEqual(cm.check_text("x.yaml", text, "poc-demo"), [])


if __name__ == "__main__":
    unittest.main()
