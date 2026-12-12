"""Windows/Qt review regression scenarios. Not part of installer startup probe."""

from pathlib import Path
import os, sys, tempfile, unittest
from unittest.mock import patch

PROFILE = tempfile.TemporaryDirectory(prefix="mask-cad-ui-")
os.environ["TALLYBEAM_DATA_DIR"] = PROFILE.name
sys.path.insert(0, str(Path(__file__).parents[1]))
from PySide6.QtWidgets import QApplication, QCheckBox, QLineEdit
from PySide6.QtCore import QEvent
from domain import Library
from ui_widgets import configure_application
from building_ui import Window
import cad_ui


class CadUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        configure_application(cls.qt)
        cls.qt.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.lib = Library(Path(self.temp.name) / "lib.sqlite")
        self.w = Window(self.lib)
        self.w.show()
        self.w.cad_example()
        self.qt.processEvents()

    def tearDown(self):
        self.w.dirty = False
        self.w.close()
        self.w.deleteLater()
        self.qt.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.lib.db.close()
        self.temp.cleanup()

    def test_complex_example_has_three_floors_and_review_table(self):
        self.assertEqual(self.w.page.count(), 3)
        self.assertEqual(self.w.cad_table.rowCount(), 17)
        self.assertEqual(self.w.v2_stack.currentIndex(), 7)

    def test_selected_room_opens_correct_floor(self):
        r = self.w.project.rooms[-1]
        self.w.focus_room(r.id)
        self.qt.processEvents()
        self.assertEqual(self.w.current, r.id)
        self.assertEqual(self.w.page.currentIndex(), r.page)
        self.assertEqual(self.w.v2_stack.currentIndex(), 2)

    def test_review_confirmation_and_rule_persist(self):
        def accept(d):
            for c in d.findChildren(QCheckBox):
                c.setChecked(True)
            for e in d.findChildren(QLineEdit):
                e.setText("Planda kontrol edildi")
            return True

        with patch.object(cad_ui, "accepted", side_effect=accept):
            self.w.cad_check()
        self.assertTrue(self.w.project.rooms[0].confirmed)
        self.assertTrue(self.w.project.construction["cad_rules"])

    def test_cancelled_review_does_not_approve(self):
        with patch.object(cad_ui, "accepted", return_value=False):
            self.w.cad_check()
        self.assertFalse(self.w.project.rooms[0].confirmed)

    def test_opening_dialog_cancel_preserves_deductions(self):
        before = len(self.w.project.pages[0].openings)
        with patch.object(cad_ui, "accepted", return_value=False):
            self.w.opening_candidates()
        self.assertEqual(before, len(self.w.project.pages[0].openings))

    def test_cancelled_height_profile_preserves_unknown_height(self):
        self.w.cad_table.selectRow(
            next(i for i, r in enumerate(self.w.project.rooms) if r.annotations.get("multiple_heights"))
        )
        r = self.w.cad_room()
        with patch.object(cad_ui, "accepted", return_value=False):
            self.w.height_profile()
        self.assertEqual(r.wall_heights, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
