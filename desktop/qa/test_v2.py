"""Native Qt V2 regression suite. Developer-only, never run in the installer."""

from pathlib import Path
import tempfile, os, sys, time, unittest
from unittest.mock import patch

PROFILE = tempfile.TemporaryDirectory(prefix="mask-v2-ui-")
os.environ["TALLYBEAM_DATA_DIR"] = PROFILE.name
sys.path.insert(0, str(Path(__file__).parents[1]))
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QMessageBox, QLineEdit, QCheckBox
from PySide6.QtTest import QTest
from domain import Library, load_project
from ui_widgets import configure_application, Button
from building_ui import Window, SourceView
import building_ui
import building as b


class V2UiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        configure_application(cls.qt)
        cls.qt.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.lib = Library(Path(self.temp.name) / "library.sqlite")
        self.errors = []
        patch.object(QMessageBox, "warning", side_effect=lambda *args: self.errors.append(str(args[2]))).start()
        patch.object(QMessageBox, "information", return_value=QMessageBox.StandardButton.Ok).start()
        patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes).start()
        self.window = Window(self.lib)
        self.window.show()
        self.qt.processEvents()

    def tearDown(self):
        self.window.dirty = False
        self.window.close()
        self.qt.processEvents()
        self.window.deleteLater()
        self.qt.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.lib.db.close()
        patch.stopall()
        self.temp.cleanup()
        self.assertFalse(self.errors)

    def example(self):
        self.window.project = load_project(Path(__file__).parents[1] / "examples/V2_Demo_Bina.metraj")
        self.window.refresh_v2()
        self.window.update_controls()

    def test_eight_pages_and_empty_state(self):
        self.assertEqual(self.window.v2_stack.count(), 8)
        self.assertFalse(self.window.v2_buttons["Düzenle"].isEnabled())
        self.assertFalse(self.window.v2_buttons["Seçilen fiyatı düzenle"].isEnabled())
        self.assertIn("kontrol", self.window.project_status.text())

    def test_responsive_navigation_and_button_bounds(self):
        self.example()
        for width, height in [(900, 520), (1100, 650), (1366, 768), (1600, 900)]:
            self.window.resize(width, height)
            self.qt.processEvents()
            for index in range(8):
                self.window.navigate(index)
                self.qt.processEvents()
                self.assertEqual(self.window.v2_stack.currentIndex(), index)
                for widget in self.window.findChildren(Button):
                    if widget.isVisible():
                        self.assertGreaterEqual(widget.height(), widget.fontMetrics().height() + 20, widget.text())
            self.assertEqual(self.window.compact_nav.isVisible(), width < 1150)
        captures = os.environ.get("MASK_UI_CAPTURE_DIR")
        if captures:
            Path(captures).mkdir(parents=True, exist_ok=True)
            for index in range(8):
                self.window.navigate(index)
                self.qt.processEvents()
                self.window.grab().save(str(Path(captures) / f"v2-page-{index}.png"))

    def test_demo_totals_and_selection_actions(self):
        self.example()
        self.assertGreater(self.window.elements_table.rowCount(), 20)
        self.assertTrue(self.window.v2_buttons["Düzenle"].isEnabled())
        self.assertTrue(self.window.menu_actions["Excel"].isEnabled())
        self.assertFalse(b.checklist(self.window.project))
        self.assertNotIn("TASLAK", self.window.report_status.text())

    def test_filter_no_selection_disables_actions(self):
        self.example()
        self.window.element_search.setText("this does not exist")
        self.qt.processEvents()
        self.assertEqual(self.window.elements_table.rowCount(), 0)
        self.assertFalse(self.window.v2_buttons["Düzenle"].isEnabled())

    def test_cost_edit_changes_totals_and_requires_confirmation(self):
        self.example()

        def accept(dialog):
            inputs = dialog.findChildren(QLineEdit)
            inputs[0].setText("10")
            inputs[1].setText("1000")
            inputs[2].setText("10")
            inputs[3].setText("0")
            dialog.findChildren(QCheckBox)[0].setChecked(True)
            return True

        with patch.object(building_ui, "accepted", side_effect=accept):
            self.window.cost_options()
        self.assertEqual(b.state(self.window.project)["cost"]["general_percent"], 10)
        self.assertIsNotNone(b.summary(self.window.project)["total"])

    def test_reference_picker_returns_raw_distance(self):
        doc = {"name": "CAD", "cad": {"factor": 0.01, "items": [{"mode": "length", "points": [[0, 0], [400, 0]]}]}}
        picker = SourceView(self.window, doc, calibration=True)
        picker.view.line_done.emit([[0, 0], [4, 0]])
        self.assertEqual(picker.reference_units, 400)

    def test_new_project_clears_v2_records(self):
        self.example()
        self.window.dirty = False
        self.window.new()
        self.assertEqual(self.window.elements_table.rowCount(), 0)
        self.assertEqual(self.window.docs_table.rowCount(), 0)

    def test_pdf_export_worker_finishes(self):
        self.example()
        path = Path(self.temp.name) / "report.pdf"
        with patch.object(building_ui.QFileDialog, "getSaveFileName", return_value=(str(path), "")):
            self.window.export_building("pdf")
            deadline = time.monotonic() + 30
            while self.window.busy and time.monotonic() < deadline:
                self.qt.processEvents()
                QTest.qWait(10)
        self.assertFalse(self.window.busy)
        self.assertTrue(path.is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
