"""Exercise the installer supervisor with real child processes, without Qt.

These tests prove timeout/error/logging behavior, not Windows GUI compatibility.
"""

import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_install import run_check


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.application = self.root / "Uygulama Ömer"
        self.application.mkdir()
        self.script = self.application / "probe.py"
        self.log = self.root / "startup-check.log"
        self.header = "import os, sys, json\nfrom pathlib import Path\nreceipt = Path(sys.argv[2])\n"
        self.pass_receipt = "receipt.write_text(json.dumps({'protocol': 1, 'status': 'passed'}), encoding='utf-8')\n"

    def run_script(self, body, timeout=5):
        self.script.write_text(self.header + body, encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = run_check(self.application, timeout, probe_script=self.script)
        return code, self.log.read_text(encoding="utf-8"), output.getvalue()

    def test_success_requires_receipt_and_keeps_both_output_streams(self):
        code, log, _ = self.run_script(
            "print('Açılış tamamlandı', flush=True)\nprint('stderr detail', file=sys.stderr, flush=True)\n"
            + self.pass_receipt
        )
        self.assertEqual(code, 0)
        self.assertIn("Açılış tamamlandı", log)
        self.assertIn("stderr detail", log)
        self.assertIn("PASSED:", log)

    def test_user_profile_is_isolated_and_its_files_are_preserved(self):
        real_profile = self.root / "Existing profile"
        real_profile.mkdir()
        library = real_profile / "materials.sqlite"
        library.write_bytes(b"EXISTING MATERIAL PRICES")
        with patch.dict(os.environ, {"TALLYBEAM_DATA_DIR": str(real_profile)}):
            code, log, _ = self.run_script(
                "profile = Path(os.environ['TALLYBEAM_DATA_DIR'])\nassert profile == receipt.parent\n(profile / 'materials.sqlite').write_bytes(b'TEST DATABASE')\nprint('PROFILE=' + str(profile), flush=True)\n"
                + self.pass_receipt
            )
        self.assertEqual(code, 0)
        self.assertEqual(library.read_bytes(), b"EXISTING MATERIAL PRICES")
        isolated = next(line.removeprefix("PROFILE=") for line in log.splitlines() if line.startswith("PROFILE="))
        self.assertFalse(Path(isolated).exists(), "Temporary profile must be cleaned up")

    def test_timeout_retains_partial_log_and_stops_only_the_probe(self):
        heartbeat = self.root / "heartbeat.txt"
        body = "import time\nprint('LAST STEP: create window', flush=True)\nprint('partial stderr', file=sys.stderr, flush=True)\n"
        body += f"heartbeat = Path({str(heartbeat)!r})\n"
        body += "while True:\n    with heartbeat.open('a') as stream: stream.write('tick\\n')\n    time.sleep(0.02)\n"
        started = time.monotonic()
        code, log, console = self.run_script(body, timeout=1)
        self.assertEqual(code, 2)
        self.assertLess(time.monotonic() - started, 5)
        self.assertIn("LAST STEP: create window", log)
        self.assertIn("partial stderr", log)
        self.assertIn("timed out", log)
        self.assertNotIn("PASSED:", log)
        self.assertNotIn("Traceback", console)
        size = heartbeat.stat().st_size
        time.sleep(0.12)
        self.assertEqual(heartbeat.stat().st_size, size, "Probe must not keep running after timeout")

    def test_nonzero_exit_fails_even_with_success_receipt(self):
        code, log, _ = self.run_script(self.pass_receipt + "print('failure detail', flush=True)\nsys.exit(7)\n")
        self.assertEqual(code, 1)
        self.assertIn("child exit code 7", log)
        self.assertNotIn("PASSED:", log)

    def test_exit_zero_without_receipt_is_not_a_pass(self):
        code, log, _ = self.run_script("print('premature exit')\n")
        self.assertEqual(code, 1)
        self.assertIn("without a valid completion receipt", log)

    def test_invalid_or_wrong_receipt_is_not_a_pass(self):
        for payload in (
            "not json",
            "[]",
            "{}",
            '{"protocol": 2, "status": "passed"}',
            '{"protocol": 1, "status": "failed"}',
        ):
            with self.subTest(payload=payload):
                code, log, _ = self.run_script(f'receipt.write_text({payload!r}, encoding="utf-8")\n')
                self.assertEqual(code, 1)
                self.assertNotIn("PASSED:", log)

    def test_import_failure_is_logged_without_parent_traceback(self):
        code, log, console = self.run_script("import missing_tallybeam_test_dependency\n")
        self.assertEqual(code, 1)
        self.assertIn("ModuleNotFoundError", log)
        self.assertNotIn("Traceback", console)

    def test_missing_probe_is_logged(self):
        with contextlib.redirect_stdout(io.StringIO()):
            code = run_check(self.application, 5, probe_script=self.application / "missing.py")
        self.assertEqual(code, 1)
        self.assertIn("missing.py", self.log.read_text(encoding="utf-8"))

    def test_cannot_start_child_is_logged(self):
        with patch("check_install.sys.executable", str(self.root / "missing-python.exe")):
            code, log, console = self.run_script(self.pass_receipt)
        self.assertEqual(code, 1)
        self.assertIn("child could not start", log)
        self.assertNotIn("Traceback", console)


if __name__ == "__main__":
    unittest.main(verbosity=2)
