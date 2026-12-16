import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "ai_cli.py"
TMP_ROOT = ROOT / ".test-tmp"

sys.path.insert(0, str(ROOT))
import ai_cli


class SmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        TMP_ROOT.mkdir(exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        if TMP_ROOT.exists() and not any(TMP_ROOT.iterdir()):
            TMP_ROOT.rmdir()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ai-cli-", dir=TMP_ROOT)
        self.addCleanup(self.temp.cleanup)
        self.env = os.environ.copy()
        self.env["AI_CONFIG_DIR"] = str(Path(self.temp.name) / "config")
        self.env["AI_CACHE_DIR"] = str(Path(self.temp.name) / "cache")
        for name in ("AI_AGENT", "AI_AGENT_ARGS", "DSH_HOME", "CODEX_HOME"):
            self.env.pop(name, None)

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=self.env,
            stdin=subprocess.DEVNULL,
        )

    def test_help(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        output = result.stdout + result.stderr
        self.assertIn("ai install", output)
        self.assertIn("ai doctor", output)
        self.assertIn("CMD", output)

    def test_list_and_use(self):
        result = self.run_cli("--list")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("当前默认 agent:", result.stdout)

        result = self.run_cli("use", "codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        config = Path(self.env["AI_CONFIG_DIR"]) / "agent"
        self.assertEqual(config.read_text(encoding="utf-8").strip(), "codex")

        result = self.run_cli("use")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("当前默认 agent: codex", result.stdout)

    def test_normalize_rest(self):
        self.assertEqual(ai_cli.normalize_rest(["你好", "世界"]), ["你好 世界"])
        self.assertEqual(ai_cli.normalize_rest(["--json", "你好"]), ["--json", "你好"])
        self.assertEqual(ai_cli.normalize_rest(["你好"]), ["你好"])

    def test_raw_output_flags(self):
        self.assertTrue(ai_cli.has_raw_output_flag(["--json"]))
        self.assertTrue(ai_cli.has_raw_output_flag(["--output-format", "json"]))
        self.assertTrue(ai_cli.has_raw_output_flag(["--format=json"]))
        self.assertFalse(ai_cli.has_raw_output_flag(["你好"]))

    def test_render_markdown(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            ai_cli.render_markdown("# 标题\n\n**加粗**")
        rendered = buffer.getvalue()
        self.assertIn("标题", rendered)
        self.assertIn("加粗", rendered)
        self.assertNotIn("**", rendered)

    def test_install_sh(self):
        if os.name == "nt":
            self.skipTest("install.sh is POSIX-only")
        home = Path(self.temp.name) / "home"
        home.mkdir()
        env = os.environ.copy()
        env["HOME"] = str(home)
        env["AI_CLI_BASE_URL"] = ROOT.as_uri()
        for name in (
            "AI_AGENT",
            "AI_AGENT_ARGS",
            "AI_CONFIG_DIR",
            "AI_CACHE_DIR",
            "XDG_CONFIG_HOME",
            "XDG_CACHE_HOME",
            "ZDOTDIR",
        ):
            env.pop(name, None)
        result = subprocess.run(
            ["sh", str(ROOT / "install.sh")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            stdin=subprocess.DEVNULL,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((home / ".local" / "bin" / "ai_cli.py").is_file())
        self.assertTrue((home / ".local" / "bin" / "ai").is_file())
        self.assertTrue((home / ".config" / "ai" / "ai.zsh").is_file())


if __name__ == "__main__":
    unittest.main()
