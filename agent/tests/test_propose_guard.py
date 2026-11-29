import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from agent import propose  # noqa: E402

DIFF = """```diff
--- a/talos/nodes.yaml
+++ b/talos/nodes.yaml
@@ -1,3 +1,3 @@
-  node_cidr: 192.168.1.0/24
+  node_cidr: 192.168.1.0/25
```"""


class ProposeGuardTest(unittest.TestCase):
    def test_reject_when_talosconfig_present(self):
        with mock.patch.dict(os.environ, {"TALOSCONFIG": "/x"}, clear=False):
            with self.assertRaises(propose.ProposeError):
                propose.ensure_no_cluster_credentials()

    def test_reject_when_kubeconfig_present(self):
        with mock.patch.dict(os.environ, {"KUBECONFIG": "/x"}, clear=False):
            with self.assertRaises(propose.ProposeError):
                propose.ensure_no_cluster_credentials()

    def test_no_credentials_ok(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            propose.ensure_no_cluster_credentials()

    def test_extract_diff(self):
        self.assertIn("--- a/talos/nodes.yaml", propose.extract_diff(DIFF))

    def test_extract_empty_diff(self):
        with self.assertRaises(propose.ProposeError):
            propose.extract_diff("```diff\n```")

    def test_paths(self):
        self.assertEqual(propose.diff_paths(propose.extract_diff(DIFF)), ["talos/nodes.yaml"])

    def test_path_allowlist(self):
        propose.check_paths(["talos/nodes.yaml", "apps/demo.yaml", "policy/check_manifests.py"])

    def test_reject_workflow(self):
        with self.assertRaises(propose.ProposeError):
            propose.check_paths([".github/workflows/ai-propose.yml"])

    def test_reject_agent_selfmod(self):
        with self.assertRaises(propose.ProposeError):
            propose.check_paths(["agent/mcp/profiles.yaml"])

    def test_reject_traversal(self):
        with self.assertRaises(propose.ProposeError):
            propose.check_paths(["talos/../../etc/passwd"])

    def test_build_prompt_includes_target_file(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "docs"))
            with open(os.path.join(tmp, "docs", "ai-ops.md"), "w", encoding="utf-8") as fh:
                fh.write("SMOKE-MARKER\n")
            triage = {
                "root_cause": "x", "confidence": 0.5, "evidence": ["x"],
                "suggested_change": {"target_file": "docs/ai-ops.md", "summary": "append"},
                "needs_human": True,
            }
            prompt = propose.build_prompt(triage, tmp)
            self.assertIn("SMOKE-MARKER", prompt)

    def test_reject_secret_like(self):
        with self.assertRaises(propose.ProposeError):
            propose.check_paths(["talos/secrets.yaml"])


if __name__ == "__main__":
    unittest.main()
