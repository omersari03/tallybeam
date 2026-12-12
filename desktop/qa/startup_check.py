"""Noninteractive startup probe launched by check_install.py, never the full suite."""

from pathlib import Path
import argparse
import importlib
import json
import os
import sys
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--result", type=Path, required=True)
    args = parser.parse_args()
    profile = os.environ.get("TALLYBEAM_DATA_DIR")
    if not profile or args.result.resolve().parent != Path(profile).resolve():
        raise RuntimeError("Startup check requires its own temporary profile.")
    for name in (
        "PySide6.QtWidgets",
        "numpy",
        "scipy",
        "PIL",
        "ezdxf",
        "shapely",
        "pdfplumber",
        "pypdfium2",
        "reportlab",
        "xlsxwriter",
        "domain",
        "engine",
        "reports",
        "ui_widgets",
        "dialogs",
        "app",
        "building",
        "building_io",
        "building_reports",
        "building_ui",
        "cad_reader",
        "cad_analysis",
        "cad_topology",
        "cad_ui",
        "cad_reporting",
        "wall_network",
        "trace_links",
    ):
        print("IMPORT " + name, flush=True)
        importlib.import_module(name)
        print("OK " + name, flush=True)

    from PySide6.QtCore import QEvent, QObject, Qt, QTimer
    from PySide6.QtWidgets import QApplication, QDialog
    from building_ui import Window
    from domain import Library, ROOT
    from ui_widgets import configure_application

    if ROOT.resolve() != Path(profile).resolve():
        raise RuntimeError("Startup check must not use the real user database.")
    print("CREATE QApplication (platform: " + os.environ["QT_QPA_PLATFORM"] + ")", flush=True)
    qt = QApplication([])
    qt.setQuitOnLastWindowClosed(False)
    configure_application(qt)
    errors = []

    def exception(kind, value, tb):
        errors.append(str(value))
        traceback.print_exception(kind, value, tb)
        qt.exit(1)

    sys.excepthook = exception

    class DialogGuard(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.Show and isinstance(obj, QDialog):
                errors.append("Unexpected dialog during startup: " + obj.windowTitle())
                print("FAILED: " + errors[-1], flush=True)
                QTimer.singleShot(0, obj.reject)
            return False

    guard = DialogGuard(qt)
    qt.installEventFilter(guard)
    print("CREATE isolated material database", flush=True)
    library = Library(Path(profile) / "materials.sqlite")
    window = None
    try:
        print("CREATE main window", flush=True)
        window = Window(library)
        if window.windowIcon().isNull() or not all(key in window.controls for key in ("Upload", "Analyse", "Report")):
            raise RuntimeError("Main window assets or controls are missing.")
        if window.v2_stack.count() != 8:
            raise RuntimeError("The V2 work pages are missing.")
        if not all(key in window.menu_actions for key in ("ManualOpen", "ManualDownload")):
            raise RuntimeError("Manual menu actions are missing.")
        if [action.text() for action in window.menuBar().actions()] != ["Dosya", "Yardım", "Ayarlar"]:
            raise RuntimeError("The Settings menu must follow Help.")
        if set(window.theme_actions) != {"light", "soft", "dark"}:
            raise RuntimeError("The theme controls are missing.")
        if not window.manual_path().read_bytes().startswith(b"%PDF-"):
            raise RuntimeError("The packaged PDF manual is missing or invalid.")
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        window.show()
        print("RUN short Qt event loop", flush=True)
        QTimer.singleShot(250, qt.quit)
        result = qt.exec()
        if result != 0 or errors:
            raise RuntimeError("Main window startup failed: " + "; ".join(errors))
    finally:
        if window is not None:
            window.dirty = False
            window.close()
        library.db.close()
    if errors:
        raise RuntimeError("Main window shutdown failed: " + "; ".join(errors))
    args.result.write_text(json.dumps({"protocol": 1, "status": "passed"}), encoding="utf-8")
    print("STARTUP COMPLETE", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
