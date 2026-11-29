import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from agent import commands, triage  # noqa: E402

VALID = {
    "root_cause": "kustomization talos-poc 同步失败，OCIRepository 拉取超时",
    "confidence": 0.7,
    "evidence": ["flux__get kustomizations: False", "k8s__describe_ns: failed to pull artifact"],
    "suggested_change": None,
    "needs_human": True,
}


class TriageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profiles = commands.load_profiles()

    def test_stub_agent_returns_valid_result(self):
        result, tool_log = triage.run_agent(triage.StubLLM(VALID), self.profiles, "ctx")
        self.assertEqual(result["root_cause"], VALID["root_cause"])
        self.assertEqual(tool_log, [])

    def test_render_markdown_has_machine_marker(self):
        body = triage.render_markdown(VALID, [])
        self.assertIn("<!-- ai-triage-b64:", body)
        self.assertIn("AI 只读诊断", body)

    def test_tool_call_loop_executes_and_recovers(self):
        class FlakyClient:
            def __init__(self):
                self.calls = 0

            def chat(self, messages, tools=None, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    return {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": "talos__version",
                                "arguments": "{}",
                            },
                        }],
                    }
                return {"role": "assistant", "content": __import__("json").dumps(VALID)}

        result, tool_log = triage.run_agent(FlakyClient(), self.profiles, "ctx")
        self.assertEqual(result["root_cause"], VALID["root_cause"])
        self.assertEqual(len(tool_log), 1)
        self.assertEqual(tool_log[0]["tool"], "talos__version")
        # 没有 TALOSCONFIG 时应优雅返回错误，而不是抛异常
        self.assertNotEqual(tool_log[0]["exit_code"], 0)

    def test_bad_stub_rejected(self):
        from agent import schema
        with self.assertRaises(schema.SchemaError):
            schema.validate_result({"root_cause": "x"})


if __name__ == "__main__":
    unittest.main()
