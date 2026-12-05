import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from agent import propose  # noqa: E402


class ProposeIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="aiops-propose-")
        os.makedirs(os.path.join(self.tmp, "apps", "demo"))
        with open(os.path.join(self.tmp, "apps", "demo", "demo.yaml"), "w", encoding="utf-8") as fh:
            fh.write("spec:\n  limits:\n    cpu: 100m\n")
        subprocess.run(["git", "init", "-q", self.tmp], check=True)
        subprocess.run(["git", "-C", self.tmp, "add", "-A"], check=True)
        subprocess.run(
            ["git", "-C", self.tmp, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"],
            check=True,
        )
        self.triage = os.path.join(self.tmp, "triage.json")
        with open(self.triage, "w", encoding="utf-8") as fh:
            json.dump({
                "root_cause": "limits 过低",
                "confidence": 0.6,
                "evidence": ["manifest"],
                "suggested_change": {"target_file": "apps/demo/demo.yaml", "summary": "调整 limits"},
                "needs_human": True,
            }, fh)

    def _run(self, diff):
        with mock.patch.dict(os.environ, {"TALOSCONFIG": "", "KUBECONFIG": ""}, clear=False):
            with contextlib.redirect_stdout(io.StringIO()):
                return propose.main([
                    "propose.py", "--repo-dir", self.tmp,
                    "--triage-file", self.triage, "--dry-run", "--stub-diff", diff,
                ])

    def test_dry_run_valid_diff(self):
        diff = (
            "--- a/apps/demo/demo.yaml\n"
            "+++ b/apps/demo/demo.yaml\n"
            "@@ -1,3 +1,3 @@\n"
            " spec:\n"
            "   limits:\n"
            "-    cpu: 100m\n"
            "+    cpu: 200m\n"
        )
        self.assertEqual(self._run(diff), 0)

    def test_dry_run_rejects_forbidden_path(self):
        diff = (
            "--- a/.github/workflows/x.yml\n"
            "+++ b/.github/workflows/x.yml\n"
            "@@ -1 +1 @@\n"
            "-old\n"
            "+new\n"
        )
        with self.assertRaises(propose.ProposeError):
            self._run(diff)

    def test_dry_run_rejects_bad_patch(self):
        diff = (
            "--- a/apps/demo/demo.yaml\n"
            "+++ b/apps/demo/demo.yaml\n"
            "@@ -1,3 +1,3 @@\n"
            " spec:\n"
            "   limits:\n"
            "-    cpu: 999m\n"
            "+    cpu: 200m\n"
        )
        with self.assertRaises(propose.ProposeError):
            self._run(diff)


if __name__ == "__main__":
    unittest.main()
