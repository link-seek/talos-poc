import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from agent import commands  # noqa: E402
from agent.mcp.readonly_mcp import Server  # noqa: E402

WRITE_VERBS = {
    "apply", "upgrade", "reset", "delete", "exec", "patch", "edit",
    "scale", "bootstrap", "reboot", "shutdown", "rm", "create", "replace",
}


class ProfilesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profiles = commands.load_profiles()

    def test_profiles_have_no_write_verbs(self):
        for tool in commands.all_tools(self.profiles):
            tokens = [tool["profile"], tool["name"], *tool.get("args", [])]
            for token in tokens:
                self.assertNotIn(
                    str(token).lower(), WRITE_VERBS,
                    f"只读工具面出现写动词: {tool['profile']}__{tool['name']} -> {token}",
                )

    def test_build_argv_talos(self):
        profile = commands.get_profile(self.profiles, "talos")
        tool = commands.get_tool(profile, "get")
        env = {"TALOSCONFIG": "/tmp/talosconfig", "TALOS_ENDPOINT": "100.123.248.30"}
        argv = commands.build_argv(profile, tool, {"kind": "members"}, env)
        self.assertEqual(argv[0], "talosctl")
        self.assertIn("--talosconfig", argv)
        self.assertIn("/tmp/talosconfig", argv)
        self.assertIn("members", argv)
        self.assertNotIn(";", " ".join(argv))

    def test_build_argv_k8s(self):
        profile = commands.get_profile(self.profiles, "k8s")
        tool = commands.get_tool(profile, "get_ns")
        env = {"KUBECONFIG": "/tmp/kubeconfig"}
        argv = commands.build_argv(
            profile, tool, {"resource": "pods", "namespace": "poc-demo"}, env
        )
        self.assertEqual(argv[:2], ["kubectl", "--kubeconfig"])
        self.assertIn("-n", argv)
        self.assertIn("poc-demo", argv)

    def test_reject_metacharacters(self):
        profile = commands.get_profile(self.profiles, "talos")
        tool = commands.get_tool(profile, "get")
        with self.assertRaises(commands.CommandError):
            commands.build_argv(
                profile, tool, {"kind": "members; rm -rf /"}, {"TALOSCONFIG": "x", "TALOS_ENDPOINT": "y"}
            )

    def test_reject_leading_dash(self):
        profile = commands.get_profile(self.profiles, "talos")
        tool = commands.get_tool(profile, "get")
        with self.assertRaises(commands.CommandError):
            commands.build_argv(
                profile, tool, {"kind": "-o"}, {"TALOSCONFIG": "x", "TALOS_ENDPOINT": "y"}
            )

    def test_reject_enum_violation(self):
        profile = commands.get_profile(self.profiles, "k8s")
        tool = commands.get_tool(profile, "get")
        with self.assertRaises(commands.CommandError):
            commands.build_argv(
                profile, tool, {"resource": "secrets"}, {"KUBECONFIG": "x"}
            )

    def test_reject_unknown_param(self):
        profile = commands.get_profile(self.profiles, "talos")
        tool = commands.get_tool(profile, "version")
        with self.assertRaises(commands.CommandError):
            commands.build_argv(profile, tool, {"exec": "sh"}, {"TALOSCONFIG": "x", "TALOS_ENDPOINT": "y"})

    def test_missing_env(self):
        profile = commands.get_profile(self.profiles, "talos")
        tool = commands.get_tool(profile, "version")
        with self.assertRaises(commands.CommandError):
            commands.build_argv(profile, tool, {}, {})

    def test_unknown_tool(self):
        profile = commands.get_profile(self.profiles, "talos")
        with self.assertRaises(commands.CommandError):
            commands.get_tool(profile, "apply_config")


class McpServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server(commands.load_profiles(), "talos")

    def test_tools_list_matches_profile(self):
        resp = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        names = {tool["name"] for tool in resp["result"]["tools"]}
        self.assertIn("get", names)
        self.assertNotIn("apply", names)

    def test_unknown_tool_rejected(self):
        resp = self.server.handle({
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "../apply", "arguments": {}},
        })
        self.assertTrue(resp["result"]["isError"])

    def test_initialize(self):
        resp = self.server.handle({"jsonrpc": "2.0", "id": 3, "method": "initialize"})
        self.assertEqual(resp["result"]["serverInfo"]["name"], "readonly-talos")


if __name__ == "__main__":
    unittest.main()
