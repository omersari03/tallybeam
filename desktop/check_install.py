"""Bounded startup gate. Full, interactive UI regression tests are developer-only.

Only the standard library is imported here: DLL imports and the Qt event loop
run in a disposable child so the deadline also covers import-time hangs.
"""

from datetime import datetime, timezone
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile

APPLICATION = Path(__file__).resolve().parent
TIMEOUT_SECONDS = 60


def run_check(application=APPLICATION, timeout=TIMEOUT_SECONDS, *, probe_script=None):
    application = Path(application).resolve()
    log = application.parent / "startup-check.log"
    probe_script = Path(probe_script or application / "qa" / "startup_check.py")
    print(f"Bilesenler ve ana pencere kontrol ediliyor (en fazla {timeout:g} saniye).", flush=True)
    print("Acilis gunlugu: " + str(log), flush=True)
    try:
        with log.open("w", encoding="utf-8", buffering=1) as output:

            def record(message):
                output.write(message + "\n")
                output.flush()

            record("TallyBeam - startup check 2.3.0-preview")
            record("Started: " + datetime.now(timezone.utc).isoformat())
            record("Python: " + sys.version.replace("\n", " "))
            record("Application: " + str(application))
            with tempfile.TemporaryDirectory(prefix="tallybeam-startup-", ignore_cleanup_errors=True) as profile:
                receipt = Path(profile) / "result.json"
                env = dict(
                    os.environ,
                    TALLYBEAM_DATA_DIR=profile,
                    PYTHONIOENCODING="utf-8",
                    PYTHONUNBUFFERED="1",
                    QT_QPA_PLATFORM="windows" if os.name == "nt" else "offscreen",
                )
                command = [sys.executable, "-u", str(probe_script), "--result", str(receipt)]
                try:
                    # Stream both channels to disk; retain partial output on timeout.
                    # run() terminates/reaps this child on timeout. The probe does
                    # not create worker processes or touch the real user profile.
                    result = subprocess.run(
                        command,
                        cwd=str(application),
                        env=env,
                        stdout=output,
                        stderr=subprocess.STDOUT,
                        timeout=timeout,
                        check=False,
                    )
                except subprocess.TimeoutExpired:
                    record(f"FAILED: startup timed out after {timeout:g} seconds; child stopped.")
                    print("Acilis kontrolu zamaninda tamamlanamadi. Ayrintilar gunluge kaydedildi.", flush=True)
                    return 2
                except OSError as error:
                    record(f"FAILED: child could not start: {error}")
                    print("Acilis kontrolu baslatilamadi. Ayrintilar gunluge kaydedildi.", flush=True)
                    return 1
                if result.returncode != 0:
                    record(f"FAILED: child exit code {result.returncode}.")
                    print("Uygulama acilisinda hata bulundu. Ayrintilar gunluge kaydedildi.", flush=True)
                    return 1
                try:
                    data = json.loads(receipt.read_text(encoding="utf-8"))
                    complete = isinstance(data, dict) and data.get("protocol") == 1 and data.get("status") == "passed"
                except (OSError, ValueError):
                    complete = False
                if not complete:
                    record("FAILED: child exited without a valid completion receipt.")
                    print("Acilis kontrolunun tamamlandigi dogrulanamadi.", flush=True)
                    return 1
                record("PASSED: dependencies, isolated database, main window and Qt event loop.")
    except OSError as error:
        print("Acilis gunlugu yazilamadi: " + str(error), flush=True)
        return 1
    print("Kisa acilis kontrolu tamamlandi. Yeni surum etkinlestiriliyor.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(run_check())
