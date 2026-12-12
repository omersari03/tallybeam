"""Compile and exercise the real launcher, including concurrent Excel trace use."""

from pathlib import Path
import os, subprocess, tempfile, time, unittest

PACKAGING = Path(__file__).resolve().parents[1] / "packaging"
COMPILER = Path(os.environ.get("WINDIR", "C:/Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
PROBE = r"""
using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;
internal static class Probe {
    private static int Main(string[] args) {
        string folder=Environment.GetEnvironmentVariable("TALLYBEAM_PROBE_DIR");
        string receipt=Path.Combine(folder,"args-"+Process.GetCurrentProcess().Id+".txt");
        File.WriteAllLines(receipt,args,new UTF8Encoding(false));
        Console.WriteLine("native-probe-ready");
        for(int i=0;i<600;i++) {
            if(File.Exists(Path.Combine(folder,"release"))) return 0;
            Thread.Sleep(50);
        }
        return 9;
    }
}
"""


@unittest.skipUnless(os.name == "nt" and COMPILER.is_file(), "Requires Windows .NET Framework C# compiler")
class NativeLauncherTests(unittest.TestCase):
    def test_concurrent_launchers_forward_unicode_trace_without_log_lock(self):
        with tempfile.TemporaryDirectory(prefix="tallybeam-launcher-") as tmp:
            root = Path(tmp) / "Örnek program"
            (root / "runtime").mkdir(parents=True)
            (root / "app").mkdir()
            profile = Path(tmp) / "Yalıtılmış profil"
            profile.mkdir()
            probe = Path(tmp) / "probe.cs"
            probe.write_text(PROBE, encoding="utf-8")
            subprocess.run(
                [str(COMPILER), "/nologo", "/target:exe", "/out:" + str(root / "runtime/python.exe"), str(probe)],
                check=True,
                capture_output=True,
            )
            executable = root / "TallyBeam.exe"
            subprocess.run(
                [
                    str(COMPILER),
                    "/nologo",
                    "/target:winexe",
                    "/reference:System.Windows.Forms.dll",
                    "/out:" + str(executable),
                    str(PACKAGING / "Common.cs"),
                    str(PACKAGING / "Launcher.cs"),
                ],
                check=True,
                capture_output=True,
            )
            env = dict(os.environ, TALLYBEAM_DATA_DIR=str(profile), TALLYBEAM_PROBE_DIR=str(profile))
            # The Unicode URL is intentionally passed as one argument, including
            # spaces. The Python trace parser, separately tested, URL-decodes it.
            url = "maskmetraj://select?project=C:%5CProjeler%5CÖmer çalışma.metraj&id=" + "a" * 32 + "&kind=room"
            first = subprocess.Popen([str(executable)], env=env, creationflags=subprocess.CREATE_NO_WINDOW)
            second = None
            try:
                deadline = time.monotonic() + 12
                while not list(profile.glob("args-*.txt")) and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertEqual(
                    len(list(profile.glob("args-*.txt"))), 1, "First native launcher did not reach its interpreter."
                )
                second = subprocess.Popen(
                    [str(executable), "--trace", url], env=env, creationflags=subprocess.CREATE_NO_WINDOW
                )
                deadline = time.monotonic() + 12
                while len(list(profile.glob("args-*.txt"))) < 2 and time.monotonic() < deadline:
                    time.sleep(0.05)
                receipts = [p.read_text(encoding="utf-8").splitlines() for p in profile.glob("args-*.txt")]
                self.assertEqual(
                    len(receipts),
                    2,
                    "Second native launcher blocked before starting Python, possibly due to its log file lock.",
                )
                self.assertIn(["-u", str(root / "app/launch.py"), "--trace", url], receipts)
                self.assertIn(["-u", str(root / "app/launch.py")], receipts)
                (profile / "release").write_text("done", encoding="utf-8")
                self.assertEqual(first.wait(timeout=8), 0)
                self.assertEqual(second.wait(timeout=8), 0)
                logs = list(profile.glob("launcher*.log"))
                self.assertEqual(len(logs), 2)
                self.assertTrue(all("native-probe-ready" in log.read_text(encoding="utf-8") for log in logs))
            finally:
                (profile / "release").write_text("cleanup", encoding="utf-8")
                for process in [first, second]:
                    if process is None:
                        continue
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
