"""Test çalıştırıcı.

Kullanım:
    python run_tests.py core [desen]   # desktop/tests (hesap, içe aktarma, CAD, rapor, kurucu)
    python run_tests.py qa   [desen]   # desktop/qa (PySide6 arayüz testleri, ekransız)

Bağımlılıklar: desktop/requirements.txt + requirements-dev.txt
"""

from pathlib import Path
import os
import sys
import unittest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "desktop"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

target = sys.argv[1] if len(sys.argv) > 1 else "core"
if target not in ("core", "qa"):
    raise SystemExit("Hedef 'core' veya 'qa' olmalı.")
folder = ROOT / "desktop" / ("tests" if target == "core" else "qa")
pattern = sys.argv[2] if len(sys.argv) > 2 else "test*.py"
suite = unittest.defaultTestLoader.discover(str(folder), pattern=pattern)
result = unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(not result.wasSuccessful())
