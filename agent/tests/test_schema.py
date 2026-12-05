import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from agent import schema  # noqa: E402

VALID = {
    "root_cause": "Pod demo-web 因 image 拉取失败处于 ImagePullBackOff",
    "confidence": 0.82,
    "evidence": ["k8s__get pods: demo-web ImagePullBackOff", "k8s__describe_ns: Failed to pull image"],
    "suggested_change": {"target_file": "apps/demo/demo.yaml", "summary": "修正镜像 tag"},
    "needs_human": True,
}


class SchemaTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(schema.validate_result(dict(VALID)), VALID)

    def test_confidence_out_of_range(self):
        bad = dict(VALID, confidence=1.5)
        with self.assertRaises(schema.SchemaError):
            schema.validate_result(bad)

    def test_empty_evidence(self):
        with self.assertRaises(schema.SchemaError):
            schema.validate_result(dict(VALID, evidence=[]))

    def test_target_outside_allowlist(self):
        bad = dict(VALID, suggested_change={"target_file": ".github/workflows/x.yml", "summary": "x"})
        with self.assertRaises(schema.SchemaError):
            schema.validate_result(bad)

    def test_empty_target_normalized(self):
        out = schema.validate_result(dict(VALID, suggested_change={"target_file": "", "summary": "x"}))
        self.assertIsNone(out["suggested_change"]["target_file"])

    def test_target_traversal(self):
        bad = dict(VALID, suggested_change={"target_file": "talos/../../etc/passwd", "summary": "x"})
        with self.assertRaises(schema.SchemaError):
            schema.validate_result(bad)

    def test_extract_fenced_json(self):
        text = '说明\n```json\n{"root_cause": "x"}\n```\n'
        self.assertEqual(schema.extract_json(text), {"root_cause": "x"})

    def test_extract_plain_json(self):
        self.assertEqual(schema.extract_json('prefix {"a": 1} suffix'), {"a": 1})

    def test_extract_no_json(self):
        with self.assertRaises(schema.SchemaError):
            schema.extract_json("no json here")


if __name__ == "__main__":
    unittest.main()
