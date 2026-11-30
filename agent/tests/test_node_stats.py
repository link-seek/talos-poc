import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from scripts import node_stats  # noqa: E402

STAT0 = """cpu  100 0 100 800 0 0 0 0 0 0
cpu0 50 0 50 400 0 0 0 0 0 0
cpu1 50 0 50 400 0 0 0 0 0 0
intr 12345
"""

STAT1 = """cpu  140 0 120 840 0 0 0 0 0 0
cpu0 70 0 60 420 0 0 0 0 0 0
cpu1 70 0 60 420 0 0 0 0 0 0
intr 12346
"""


class NodeStatsTest(unittest.TestCase):
    def test_parse_stat_skips_intr(self):
        parsed = node_stats.parse_stat(STAT0)
        self.assertEqual(sorted(parsed), ["cpu", "cpu0", "cpu1"])
        self.assertEqual(parsed["cpu"][0], 100)

    def test_busy_total_excludes_idle_and_iowait(self):
        total, busy = node_stats.busy_total([100, 0, 100, 800, 50, 0, 0, 0])
        self.assertEqual(total, 1050)
        self.assertEqual(busy, 200)

    def test_cpu_usage_delta(self):
        usage = node_stats.cpu_usage(node_stats.parse_stat(STAT0), node_stats.parse_stat(STAT1))
        # 总窗口 100 jiffies，busy 增量 60 → 60%
        self.assertEqual(usage["cpu"], 60.0)
        self.assertEqual(usage["cpu0"], 60.0)
        self.assertEqual(usage["cpu1"], 60.0)

    def test_cpu_usage_ignores_zero_delta(self):
        parsed = node_stats.parse_stat(STAT0)
        self.assertEqual(node_stats.cpu_usage(parsed, parsed), {})

    def test_parse_loadavg(self):
        self.assertEqual(node_stats.parse_loadavg("0.42 0.31 0.25 2/345 6789\n"), [0.42, 0.31, 0.25])

    def test_parse_meminfo(self):
        mem = node_stats.parse_meminfo(
            "MemTotal:       16384000 kB\nMemAvailable:    8192000 kB\nHugePages_Total:       0\n"
        )
        self.assertEqual(mem["MemTotal"], 16384000)
        self.assertEqual(mem["MemAvailable"], 8192000)

    def test_render_markdown_contains_key_numbers(self):
        d = {
            "endpoint": "100.1.2.3",
            "cores": 2,
            "cpu_pct": 60.0,
            "per_core": {"cpu0": 60.0, "cpu1": 60.0},
            "load": [0.5, 0.4, 0.3],
            "load_per_core": 0.25,
            "mem_total_gib": 15.63,
            "mem_used_gib": 7.81,
            "mem_pct": 50.0,
            "interval": 3.0,
        }
        text = node_stats.render_markdown("node-a", d)
        self.assertIn("60.0%", text)
        self.assertIn("7.81 / 15.63 GiB", text)
        self.assertIn("c0=60.0%", text)


if __name__ == "__main__":
    unittest.main()
