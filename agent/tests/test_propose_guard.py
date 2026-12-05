import os
import subprocess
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
        propose.check_paths(["talos/nodes.yaml", "apps/demo/demo.yaml", "policy/check_manifests.py"])

    def test_reject_workflow(self):
        with self.assertRaises(propose.ProposeError):
            propose.check_paths([".github/workflows/ai-propose.yml"])

    def test_reject_agent_selfmod(self):
        with self.assertRaises(propose.ProposeError):
            propose.check_paths(["agent/mcp/profiles.yaml"])

    def test_reject_traversal(self):
        with self.assertRaises(propose.ProposeError):
            propose.check_paths(["talos/../../etc/passwd"])

    def test_extract_edits(self):
        text = '```json\n{"edits":[{"file":"docs/ai-ops.md","old":"a","new":"b"}]}\n```'
        self.assertEqual(propose.extract_edits(text), [{"file": "docs/ai-ops.md", "old": "a", "new": "b"}])

    def test_extract_empty_edits(self):
        self.assertEqual(propose.extract_edits('{"edits": []}'), [])

    def test_apply_edits_generates_diff(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "docs"))
            with open(os.path.join(tmp, "docs", "x.md"), "w", encoding="utf-8") as fh:
                fh.write("hello old world\n")
            subprocess.run(["git", "init", "-q", tmp], check=True)
            subprocess.run(["git", "-C", tmp, "add", "-A"], check=True)
            subprocess.run(["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"], check=True)
            diff = propose.apply_edits(tmp, [{"file": "docs/x.md", "old": "old", "new": "new"}])
            self.assertIn("+hello new world", diff)

    def test_apply_edits_requires_unique_old(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "docs"))
            with open(os.path.join(tmp, "docs", "x.md"), "w", encoding="utf-8") as fh:
                fh.write("dup dup\n")
            with self.assertRaises(propose.ProposeError):
                propose.apply_edits(tmp, [{"file": "docs/x.md", "old": "dup", "new": "x"}])

    def test_stage_all_excludes_pycache(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "__pycache__"))
            with open(os.path.join(tmp, "a.py"), "w", encoding="utf-8") as fh:
                fh.write("x = 1\n")
            with open(os.path.join(tmp, "__pycache__", "a.pyc"), "w", encoding="utf-8") as fh:
                fh.write("junk")
            subprocess.run(["git", "init", "-q", tmp], check=True)
            propose.stage_all(tmp)
            cp = subprocess.run(["git", "-C", tmp, "diff", "--cached", "--name-only"], capture_output=True, text=True, check=True)
            self.assertIn("a.py", cp.stdout)
            self.assertNotIn(".pyc", cp.stdout)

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
