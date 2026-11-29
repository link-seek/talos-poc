import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from talos import check_nodes  # noqa: E402


class NodesTest(unittest.TestCase):
    def test_repo_nodes_yaml(self):
        problems = check_nodes.check(os.path.join(ROOT, "talos", "nodes.yaml"), ROOT)
        self.assertEqual(problems, [])

    def test_missing_required(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as fh:
            fh.write("version_file: talos/version\nnodes:\n- name: n1\n  role: worker\n")
            path = fh.name
        try:
            problems = check_nodes.check(path, ROOT)
            self.assertTrue(any("缺少 address" in p for p in problems))
        finally:
            os.unlink(path)

    def test_duplicate_name(self):
        import tempfile
        with open(os.path.join(ROOT, "talos", "nodes.yaml"), encoding="utf-8") as fh:
            text = fh.read()
        dup = text.replace("name: talos-nh6-3nd", "name: host-192-168-1-76")
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as fh:
            fh.write(dup)
            path = fh.name
        try:
            problems = check_nodes.check(path, ROOT)
            self.assertTrue(any("name 重复" in p for p in problems))
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
