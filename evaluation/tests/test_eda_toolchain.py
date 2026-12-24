"""Regression for the hardware evaluator's subprocess environment."""

import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "experiments" / "eda_4cond" / "toolchain.py"


class ToolchainEnvironmentTests(unittest.TestCase):
    def test_icarus_uses_python_writable_temp_location(self):
        spec = importlib.util.spec_from_file_location("eda_toolchain_test", MODULE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with patch.object(module.tempfile, "gettempdir", return_value="writable-temp"):
            env = module._env()
        self.assertEqual(env["TEMP"], "writable-temp")
        self.assertEqual(env["TMP"], "writable-temp")
        self.assertEqual(env["TMPDIR"], "writable-temp")


if __name__ == "__main__":
    unittest.main()

