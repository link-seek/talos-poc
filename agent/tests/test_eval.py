import os
import sys
import unittest

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from agent.eval import eval as ev  # noqa: E402


class EvalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scenarios = ev.load_scenarios()

    def test_scenarios_loaded(self):
        self.assertGreaterEqual(len(self.scenarios), 5)
        for name, scenario in self.scenarios.items():
            list(yaml.safe_load_all(scenario["manifest"]))
            self.assertTrue(scenario["expected_keywords"], name)

    def test_selftest(self):
        self.assertEqual(ev.selftest(self.scenarios), 0)

    def test_perfect_score(self):
        scenario = next(iter(self.scenarios.values()))
        result = {
            "root_cause": " ".join(scenario["expected_keywords"]),
            "confidence": 1.0,
            "evidence": ["x"],
            "needs_human": True,
        }
        report = ev.score(scenario, result)
        self.assertEqual(report["score"], 1.0)
        self.assertTrue(report["pass"])

    def test_wrong_score(self):
        scenario = next(iter(self.scenarios.values()))
        result = {"root_cause": "unrelated", "confidence": 0.1, "evidence": ["x"], "needs_human": True}
        self.assertFalse(ev.score(scenario, result)["pass"])

    def test_missing_result_file(self):
        name = next(iter(self.scenarios))
        self.assertEqual(ev.main(["eval.py", "--score", name, "/nonexistent.json"]), 2)


if __name__ == "__main__":
    unittest.main()
