"""Windows Qt regressions for real example interactions and failed mutations."""

from pathlib import Path
import os, sys, tempfile, unittest, time, copy
from unittest.mock import patch

PROFILE = tempfile.TemporaryDirectory(prefix="mask-v22-ui-")
os.environ["TALLYBEAM_DATA_DIR"] = PROFILE.name
sys.path.insert(0, str(Path(__file__).parents[1]))
from PySide6.QtWidgets import (
    QApplication,
    QPushButton,
    QTableWidget,
    QMessageBox,
    QComboBox,
    QLineEdit,
    QGraphicsSimpleTextItem,
)
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QEvent
from PySide6.QtTest import QTest
from domain import Library, Opening
from building_ui import Window
from ui_widgets import configure_application
from themes import apply_theme
import app as desktop
import building_ui


class V22UiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        configure_application(cls.qt)
        cls.qt.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = Library(Path(self.tmp.name) / "lib.sqlite")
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
        self.tmp.cleanup()
        apply_theme(self.qt, "light")

    def test_selection_preserves_scene_and_zoom(self):
        self.w.navigate(2)
        self.qt.processEvents()
        item = self.w._room_shapes[self.w.project.rooms[0].id]
        self.w.view.scale(1.5, 1.5)
        scale = self.w.view.transform().m11()
        before = self.w.view.scene().items()
        self.w.select_room(self.w.project.rooms[1].id)
        self.assertEqual(self.w.view.transform().m11(), scale)
        self.assertIs(item, self.w._room_shapes[self.w.project.rooms[0].id])
        self.assertEqual(set(before), set(self.w.view.scene().items()))

    def test_real_example_all_pages_and_themes(self):
        for theme in ("light", "soft", "dark"):
            apply_theme(self.qt, theme)
            for size in ((900, 520), (1366, 768)):
                self.w.resize(*size)
                self.qt.processEvents()
                for index in range(8):
                    self.w.navigate(index)
                    self.qt.processEvents()
                    self.assertEqual(self.w.v2_stack.currentIndex(), index)
            self.w.navigate(7)
            self.qt.processEvents()
            capture = os.environ.get("MASK_UI_CAPTURE_DIR")
            if capture:
                Path(capture).mkdir(parents=True, exist_ok=True)
                self.w.grab().save(str(Path(capture) / f"v22-{theme}.png"))

    def test_manual_download_exact_bytes_and_cancel(self):
        source = self.w.manual_path()
        target = Path(self.tmp.name) / "Ömer kılavuz.pdf"
        with patch.object(desktop.QFileDialog, "getSaveFileName", return_value=(str(target), "PDF")):
            self.w.menu_actions["ManualDownload"].trigger()
        self.assertEqual(source.read_bytes(), target.read_bytes())
        with patch.object(desktop.QFileDialog, "getSaveFileName", return_value=("", "")):
            self.w.download_manual()
        self.assertEqual(source.read_bytes(), target.read_bytes())

    def test_manual_open_uses_local_pdf(self):
        with patch.object(QDesktopServices, "openUrl", return_value=True) as opening:
            self.w.menu_actions["ManualOpen"].trigger()
        self.assertTrue(opening.call_args.args[0].isLocalFile())
        self.assertEqual(Path(opening.call_args.args[0].toLocalFile()), self.w.manual_path())

    def test_shared_opening_delete_and_cancel(self):
        self.w.navigate(2)
        pg = self.w.project.pages[0]
        rooms = [r for r in self.w.project.rooms if r.page == 0][:2]
        op = Opening(point=list(rooms[0].polygon[0]), width=0.9, height=2.1)
        pg.openings.append(op)
        for r in rooms:
            r.opening_ids.append(op.id)
            r.openings_reviewed = True
        self.w.current = rooms[0].id

        def edit(d, save):
            table = d.findChild(QTableWidget, "OpeningTable")
            table.setCurrentCell(table.rowCount() - 1, 0)
            d.findChild(QPushButton, "OpeningDelete").click()
            return save

        with patch.object(desktop, "accepted", side_effect=lambda d: edit(d, False)):
            self.w.openings()
        self.assertIn(op, pg.openings)
        with patch.object(desktop, "accepted", side_effect=lambda d: edit(d, True)):
            self.w.openings()
        self.assertNotIn(op, pg.openings)
        self.assertTrue(all(op.id not in r.opening_ids for r in rooms))
        self.assertFalse(rooms[1].openings_reviewed)

    def test_failed_import_keeps_current_project(self):
        path = Path(self.tmp.name) / "broken.dxf"
        path.write_bytes(b"not a drawing")
        old = self.w.project
        room_ids = [r.id for r in old.rooms]
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Ok) as warning:
            self.w.import_path(str(path))
            end = time.monotonic() + 15
            while self.w.busy and time.monotonic() < end:
                self.qt.processEvents()
                QTest.qWait(10)
            self.assertFalse(self.w.busy)
            self.assertTrue(warning.called)
        self.assertIs(old, self.w.project)
        self.assertEqual(room_ids, [r.id for r in old.rooms])

    def test_expert_tools_visible_without_mode_switch(self):
        self.w.navigate(2)
        self.w.tabs.setCurrentIndex(2)
        self.qt.processEvents()
        self.assertTrue(self.w.expert.isEnabled())
        self.assertFalse(self.w.mode.isVisible())
        self.assertFalse(self.w.controls["ExpertEnable"].isVisible())

    def test_automatic_notes_not_labeled_human_approval(self):
        values = [self.w.cad_table.item(row, 4).text() for row in range(self.w.cad_table.rowCount())]
        self.assertTrue(any("Otomatik not kontrolü" in v for v in values))
        self.assertFalse(any(v.startswith("Kullanıcı not onayı") for v in values))

    def test_settings_menu_order_and_routes(self):
        self.assertEqual([a.text() for a in self.w.menuBar().actions()], ["Dosya", "Yardım", "Ayarlar"])
        for action, method in [
            ("ProgramSettings", "settings"),
            ("ProjectSettings", "project_options"),
            ("CostSettings", "cost_options"),
            ("CadSettings", "cad_rules"),
            ("LibrarySettings", "materials"),
        ]:
            with patch.object(self.w, method) as called:
                self.w.menu_actions[action].trigger()
                called.assert_called_once_with()
        self.w.project.pages = []
        self.w.update_controls()
        self.assertFalse(self.w.menu_actions["CadSettings"].isEnabled())

    def test_theme_menu_preserves_project_drawing_and_persists(self):
        self.w.navigate(2)
        self.qt.processEvents()
        self.w.dirty = False
        project = copy.deepcopy(self.w.project)
        items = set(self.w.view.scene().items())
        self.w.view.scale(1.5, 1.5)
        transform = self.w.view.transform()
        selected = self.w.current
        for theme in ("dark", "soft", "light", "dark"):
            self.w.menu_actions["Theme_" + theme].trigger()
            self.qt.processEvents()
            self.assertEqual(self.qt.property("theme"), theme)
            self.assertEqual(self.lib.setting("theme"), theme)
            self.assertEqual([key for key, a in self.w.theme_actions.items() if a.isChecked()], [theme])
            self.assertEqual(self.w.project, project)
            self.assertFalse(self.w.dirty)
            self.assertEqual(self.w.view.transform(), transform)
            self.assertEqual(self.w.current, selected)
            self.assertEqual(set(self.w.view.scene().items()), items)
            for item in items:
                if isinstance(item, QGraphicsSimpleTextItem):
                    self.assertEqual(item.brush().color(), self.qt.palette().text().color())
        other_library = Library(Path(self.tmp.name) / "lib.sqlite")
        other = Window(other_library)
        try:
            self.assertEqual(other.theme, "dark")
            self.assertTrue(other.theme_actions["dark"].isChecked())
        finally:
            other.dirty = False
            other.close()
            other.deleteLater()
            self.qt.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            other_library.db.close()

    def test_settings_theme_cancel_and_theme_only_save(self):
        before = copy.deepcopy(self.w.project)
        self.w.dirty = False

        def edit(dialog, save):
            dialog.findChild(QComboBox, "SettingsTheme").setCurrentIndex(2)
            return save

        with patch.object(building_ui, "accepted", side_effect=lambda d: edit(d, False)):
            self.w.settings()
        self.assertEqual(self.w.theme, "light")
        self.assertIsNone(self.lib.setting("theme"))
        with patch.object(building_ui, "accepted", side_effect=lambda d: edit(d, True)):
            self.w.settings()
        self.assertEqual(self.w.theme, "dark")
        self.assertTrue(self.w.theme_actions["dark"].isChecked())
        self.assertEqual(self.w.project, before)
        self.assertFalse(self.w.dirty)

    def test_settings_invalid_height_does_not_apply_theme_or_values(self):
        before = copy.deepcopy(self.w.project)

        def invalid(dialog):
            dialog.findChild(QComboBox, "SettingsTheme").setCurrentIndex(2)
            dialog.findChild(QLineEdit, "Settings_height").setText("0")
            return True

        with patch.object(building_ui, "accepted", side_effect=invalid):
            with self.assertRaises(ValueError):
                self.w.settings()
        self.assertEqual(self.w.theme, "light")
        self.assertEqual(self.w.project, before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
