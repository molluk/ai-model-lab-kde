"""Static GUI contracts: user-visible legacy CLI operations and preview guards."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class LegacyParityTests(unittest.TestCase):
    def test_controls_and_shared_module(self):
        source = (ROOT / "gui.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        methods = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        for method in ("scan_custom_roots", "manage_pi_bridge", "install_ultra_from_gui"):
            self.assertIn(method, methods)
            self.assertIn("self." + method, source)
        self.assertIn("pi_bridge_manager.install_global()", source)
        self.assertIn("pi_bridge_manager.uninstall_global()", source)
        self.assertIn("backend_manager.install_ultra_profile()", source)
        self.assertIn("plan_import(actual, roots=roots)", source)
        self.assertIn("plan_maintenance(actual, roots=roots)", source)
        self.assertIn("remove_missing=roots is None and missing_box.isChecked()", source)
        self.assertIn("pi_bridge_manager.py", (ROOT / "install.sh").read_text(encoding="utf-8"))

    def test_legacy_benchmark_parameters(self):
        source = (ROOT / "gui.py").read_text(encoding="utf-8")
        for key in ("startup_timeout", "speed_timeout", "compile_timeout", "speed_tokens",
                    "speed_repeats", "di_tokens", "sample_interval"):
            self.assertIn(repr(key), source)
        self.assertIn("self.test_output_tokens.value()", source)
        self.assertIn("self.test_target_tokens.value()", source)
        self.assertIn("key.replace('_', '-')", source)
