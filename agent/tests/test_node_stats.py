import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from talos.scripts import node_stats  # noqa: E402

CORE0 = {"user": 100.0, "nice": 0.0, "system": 50.0, "idle": 800.0, "iowait": 50.0, "irq": 0.0, "softIrq": 0.0, "steal": 0.0}
CORE1 = {"user": 20.0, "nice": 0.0, "system": 10.0, "idle": 970.0, "iowait": 0.0, "irq": 0.0, "softIrq": 0.0, "steal": 0.0}


def bump(core, **delta):
    out = dict(core)
    for k, v in delta.items():
        out[k] += v
    return out


class NodeStatsTest(unittest.TestCase):
    def test_core_usage_half(self):
        after = bump(CORE0, user=30.0, system=0.0, idle=30.0)
        # 窗口 60：busy 30、idle 30 → 50%
        self.assertEqual(node_stats.core_usage(CORE0, after), 50.0)

    def test_iowait_counts_as_idle(self):
        after = bump(CORE1, user=10.0, idle=40.0, iowait=10.0)
        # busy 10 / total 60
        self.assertEqual(node_stats.core_usage(CORE1, after), 16.7)

    def test_zero_window_returns_none(self):
        self.assertIsNone(node_stats.core_usage(CORE0, CORE0))

    def test_memory_table_parse(self):
        text = (
            "NODE             TOTAL   USED   FREE    SHARED   BUFFERS   CACHE   AVAILABLE\n"
            "100.1.2.3        64283   2519   57845   157      3         3914    61052\n"
        )
        orig = node_stats.talosctl
        node_stats.talosctl = lambda ep, *a: text  # type: ignore[assignment]
        try:
            mem = node_stats.read_memory("100.1.2.3")
        finally:
            node_stats.talosctl = orig  # type: ignore[assignment]
        self.assertEqual(mem["total_mb"], 64283)
        self.assertEqual(mem["used_mb"], 2519)

    def test_render_markdown_contains_key_numbers(self):
        d = {
            "endpoint": "100.1.2.3",
            "cores": 2,
            "cpu_pct": 12.5,
            "per_core": {0: 8.0, 1: 17.0},
            "busiest_core": 1,
            "mem_total_gib": 62.8,
            "mem_used_gib": 2.5,
            "mem_pct": 4.0,
            "interval": 5.0,
        }
        text = node_stats.render_markdown("node-a", d)
        self.assertIn("12.5%", text)
        self.assertIn("2.5 / 62.8 GiB", text)
        self.assertIn("c0=8.0%", text)


if __name__ == "__main__":
    unittest.main()
