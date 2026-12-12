"""Windows transaction tests using a tiny, deterministic native startup probe.

The real full-runtime package receives a separate isolated smoke installation.
"""

import hashlib
import io
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time
import unittest
import zipfile

SOURCE = Path(__file__).resolve().parents[1]
PACKAGING = SOURCE / "packaging"
COMPILER = Path(os.environ.get("WINDIR", "C:/Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"


@unittest.skipUnless(os.name == "nt" and COMPILER.is_file(), "Windows .NET compiler required")
class NativeInstallerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build_temp = tempfile.TemporaryDirectory(prefix="tallybeam-installer-build-")
        cls.build = Path(cls.build_temp.name)
        cls.stub = cls.build / "setup.exe"
        cls.uninstaller = cls.build / "uninstall.exe"
        options = [
            str(COMPILER),
            "/nologo",
            "/target:winexe",
            "/platform:x64",
            "/reference:System.Windows.Forms.dll",
            "/reference:System.Drawing.dll",
            "/reference:System.IO.Compression.dll",
            "/reference:System.IO.Compression.FileSystem.dll",
            "/reference:System.Core.dll",
        ]
        for name, output in [("Setup.cs", cls.stub), ("Uninstaller.cs", cls.uninstaller)]:
            subprocess.run(
                options + ["/out:" + str(output), str(PACKAGING / "Common.cs"), str(PACKAGING / name)],
                check=True,
                capture_output=True,
            )
        probe = cls.build / "Probe.cs"
        probe.write_text(
            'using System; using System.IO; class Probe { static int Main() { string root = Path.GetFullPath(".."); File.WriteAllText(Path.Combine(root, "startup-check.log"), "TEST STARTUP CHECK"); if (File.Exists("wait.txt")) System.Threading.Thread.Sleep(20000); return File.Exists("fail.txt") ? 7 : 0; } }',
            encoding="utf-8",
        )
        cls.python = cls.build / "python.exe"
        subprocess.run(options + ["/out:" + str(cls.python), str(probe)], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.build_temp.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="tallybeam-transaction-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "Kurulum Ömer"
        self.exe = Path(self.temp.name) / "installer.exe"

    def package(self, *, fail=False, corrupt=False, extra=None):
        stream = io.BytesIO()
        content = {
            "app/app.py": b"APP VERSION 0.4.0",
            "app/check_install.py": b"",
            "runtime/python.exe": self.python.read_bytes(),
            "TallyBeam.exe": b"launcher",
            "Uninstall.exe": self.uninstaller.read_bytes(),
            "install-marker.txt": b"MASK-OFF-DESIGN-INSTALL-1\n",
        }
        if fail:
            content["app/fail.txt"] = b"fail"
        if extra:
            content.update(extra)
        content["installed-files.txt"] = ("\n".join(sorted([*content, "installed-files.txt"])) + "\n").encode()
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in content.items():
                archive.writestr(name, data)
        payload, stub = stream.getvalue(), self.stub.read_bytes()
        digest = b"0" * 32 if corrupt else hashlib.sha256(payload).digest()
        self.exe.write_bytes(stub + payload + struct.pack("<q", len(stub)) + digest + b"TALLYBEAM_PAYLD1")

    def run_installer(self):
        return subprocess.run(
            [str(self.exe), "--target", str(self.root), "--quiet", "--no-launch"], timeout=30
        ).returncode

    def seed_old(self):
        (self.root / "app").mkdir(parents=True)
        (self.root / "runtime").mkdir()
        (self.root / "app/app.py").write_bytes(b"PREVIOUS VERSION")
        (self.root / "app/user-project.metraj").write_bytes(b"PROJECT INSIDE APP")
        (self.root / "runtime/python.exe").write_bytes(b"PREVIOUS RUNTIME")
        (self.root / "MaskOfDesignMetraj.exe").write_bytes(b"OLD LAUNCHER")
        (self.root / "my-project.metraj").write_bytes(b"PROJECT AT ROOT")

    def assert_old_unchanged(self):
        self.assertEqual((self.root / "app/app.py").read_bytes(), b"PREVIOUS VERSION")
        self.assertEqual((self.root / "app/user-project.metraj").read_bytes(), b"PROJECT INSIDE APP")
        self.assertEqual((self.root / "my-project.metraj").read_bytes(), b"PROJECT AT ROOT")

    def test_fresh_install_works_with_unicode_path(self):
        self.package()
        self.assertEqual(self.run_installer(), 0)
        self.assertEqual((self.root / "app/app.py").read_bytes(), b"APP VERSION 0.4.0")
        self.assertTrue((self.root / "startup-check.log").is_file())
        self.assertFalse(list(self.root.glob(".install-*")))

    def test_upgrade_preserves_prior_application_and_all_user_files(self):
        self.seed_old()
        self.package()
        self.assertEqual(self.run_installer(), 0)
        backup = next((self.root / "backups").iterdir())
        self.assertEqual((backup / "app/app.py").read_bytes(), b"PREVIOUS VERSION")
        self.assertEqual((backup / "app/user-project.metraj").read_bytes(), b"PROJECT INSIDE APP")
        self.assertEqual((self.root / "my-project.metraj").read_bytes(), b"PROJECT AT ROOT")

    def test_rename_retires_old_launchers_and_restores_them_on_failure(self):
        for failing in (True, False):
            with self.subTest(failing=failing):
                if failing:
                    self.seed_old()
                    (self.root / "MaskOffDesign.exe").write_bytes(b"2.2.2 LAUNCHER")
                    (self.root / "startup-check.log").mkdir()
                else:
                    (self.root / "startup-check.log").rmdir()
                self.package()
                self.assertEqual(self.run_installer(), 1 if failing else 0)
                self.assertEqual((self.root / "TallyBeam.exe").exists(), not failing)
                for name, data in (
                    ("MaskOffDesign.exe", b"2.2.2 LAUNCHER"),
                    ("MaskOfDesignMetraj.exe", b"OLD LAUNCHER"),
                ):
                    self.assertEqual((self.root / name).exists(), failing)
                    if not failing:
                        self.assertTrue(any(f.read_bytes() == data for f in (self.root / "backups").glob("*/" + name)))

    def test_failed_startup_cannot_replace_previous_version(self):
        self.seed_old()
        self.package(fail=True)
        self.assertEqual(self.run_installer(), 1)
        self.assert_old_unchanged()

    def test_running_app_blocks_upgrade_without_killing_it(self):
        self.seed_old()
        shutil.copyfile(self.python, self.root / "runtime/python.exe")
        (self.root / "app/wait.txt").write_text("wait")
        self.package()
        process = subprocess.Popen([str(self.root / "runtime/python.exe")], cwd=self.root / "app")
        try:
            time.sleep(0.15)
            self.assertEqual(self.run_installer(), 1)
            self.assertIsNone(process.poll(), "Installer must not terminate a user process")
            self.assert_old_unchanged()
        finally:
            process.terminate()
            process.wait(timeout=5)

    def test_corrupted_payload_cannot_replace_previous_version(self):
        self.seed_old()
        self.package(corrupt=True)
        self.assertEqual(self.run_installer(), 1)
        self.assert_old_unchanged()

    def test_zip_path_traversal_rejected(self):
        self.package(extra={"../../escape.txt": b"BAD"})
        self.assertEqual(self.run_installer(), 1)
        self.assertFalse((Path(self.temp.name) / "escape.txt").exists())

    def test_nonproduct_directory_rejected_without_modification(self):
        self.root.mkdir()
        sentinel = self.root / "keep.txt"
        sentinel.write_bytes(b"KEEP")
        self.package()
        self.assertEqual(self.run_installer(), 1)
        self.assertEqual(list(self.root.iterdir()), [sentinel])

    def test_postactivation_failure_restores_previous_version(self):
        self.seed_old()
        self.package()
        # This directory makes the final success log copy fail after file promotion.
        (self.root / "startup-check.log").mkdir()
        self.assertEqual(self.run_installer(), 1)
        self.assert_old_unchanged()
        self.assertFalse((self.root / "TallyBeam.exe").exists())

    def test_uninstaller_preserves_user_added_files(self):
        self.package()
        self.assertEqual(self.run_installer(), 0)
        project = self.root / "app/user-project.metraj"
        project.write_bytes(b"KEEP PROJECT")
        command = [str(self.root / "Uninstall.exe"), "--quiet"]
        self.assertEqual(subprocess.run(command, timeout=10).returncode, 0)
        deadline = time.monotonic() + 10
        while (self.root / "installed-files.txt").exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertFalse((self.root / "installed-files.txt").exists())
        self.assertFalse((self.root / "app/app.py").exists())
        self.assertEqual(project.read_bytes(), b"KEEP PROJECT")
        self.assertEqual(self.run_installer(), 0, "Reinstall must accept a folder containing preserved user files")
        backups = list((self.root / "backups").glob("*/app/user-project.metraj"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), b"KEEP PROJECT")


if __name__ == "__main__":
    unittest.main(verbosity=2)
