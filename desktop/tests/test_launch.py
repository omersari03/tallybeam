"""Startup errors must remain visible even if Qt or the window cannot load."""

from pathlib import Path
import contextlib, io, os, sys, tempfile, types, unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1]))
import launch


class LaunchTests(unittest.TestCase):
    def run_entry(self, module):
        with tempfile.TemporaryDirectory() as temp:
            popup = (
                patch("ctypes.windll.user32.MessageBoxW", return_value=1)
                if os.name == "nt"
                else contextlib.nullcontext()
            )
            with (
                patch.dict(os.environ, {"TALLYBEAM_DATA_DIR": temp}),
                patch.dict(sys.modules, {"app": module}),
                contextlib.redirect_stderr(io.StringIO()),
                popup,
            ):
                result = launch.main([])
            log = Path(temp) / "last_error.txt"
            return result, log.read_text("utf-8") if log.exists() else ""

    def test_missing_app_or_dependency_is_logged(self):
        result, log = self.run_entry(None)
        self.assertEqual(result, 1)
        self.assertIn("ModuleNotFoundError", log)

    def test_window_initialization_error_is_logged(self):
        def fail():
            raise RuntimeError("Synthetic window creation failure")

        result, log = self.run_entry(types.SimpleNamespace(main=fail))
        self.assertEqual(result, 1)
        self.assertIn("Synthetic window creation failure", log)

    def test_normal_exit_has_no_error_log(self):
        result, log = self.run_entry(types.SimpleNamespace(main=lambda: 0))
        self.assertEqual(result, 0)
        self.assertEqual(log, "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
