import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from agent import triage  # noqa: E402


class RedactTest(unittest.TestCase):
    def test_redact_password(self):
        self.assertNotIn("hunter2", triage.redact("password=hunter2"))

    def test_redact_token(self):
        out = triage.redact("Authorization: Bearer abc.def.ghi")
        self.assertNotIn("abc.def.ghi", out)

    def test_redact_private_key(self):
        text = "-----BEGIN RSA PRIVATE KEY-----\nMIIE\n-----END RSA PRIVATE KEY-----"
        self.assertEqual(triage.redact(text), "***PRIVATE KEY***")

    def test_redact_result_deep(self):
        result = {
            "root_cause": "token=abc123 导致失败",
            "confidence": 0.5,
            "evidence": ["password=p@ss", "normal evidence"],
            "suggested_change": {"target_file": "apps/demo/demo.yaml", "summary": "api_key=xyz"},
            "needs_human": True,
        }
        out = triage.redact_result(result)
        self.assertNotIn("abc123", out["root_cause"])
        self.assertNotIn("p@ss", out["evidence"][0])
        self.assertNotIn("xyz", out["suggested_change"]["summary"])
        self.assertEqual(out["evidence"][1], "normal evidence")


if __name__ == "__main__":
    unittest.main()
