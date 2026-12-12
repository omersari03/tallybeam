"""Real Qt widgets and events, without changing the user's project/database.

Run with TALLYBEAM_DATA_DIR pointing at a temporary folder and
QT_QPA_PLATFORM=offscreen. No test opens a browser or an external application.
"""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1]))
from PySide6.QtCore import Qt, QTimer, QEvent
from PySide6.QtWidgets import QApplication, QMessageBox, QDoubleSpinBox, QLineEdit, QDialog, QScrollArea
from PySide6.QtTest import QTest
import app as desktop
from dialogs import MaterialDialog, CostItemsDialog, Preview
from domain import Project, Library, Opening, area, cost_rows, measure
from engine import load_dxf, detect_rooms
from reports import pdf_report
from ui_widgets import Button, configure_application, form_dialog


class UiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.qt.setQuitOnLastWindowClosed(False)
        configure_application(cls.qt)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.library = Library(Path(self.temp.name) / "materials.sqlite")
        self.window = desktop.Window(self.library)
        self.window.show()
        self.qt.processEvents()
        self.errors = []
        self.warning = patch.object(
            QMessageBox, "warning", side_effect=lambda *args: self.errors.append(str(args[2]))
        ).start()
        self.info = patch.object(QMessageBox, "information", return_value=QMessageBox.StandardButton.Ok).start()
        self.question = patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes).start()

    def tearDown(self):
        if self.window.busy:
            self.wait_job()
        self.window.dirty = False
        self.window.close()
        self.qt.processEvents()
        self.window.deleteLater()
        self.qt.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.library.db.close()
        patch.stopall()
        self.temp.cleanup()
        self.assertFalse(self.errors, "Unexpected GUI error: " + "; ".join(self.errors))

    def fixture(self):
        pg = load_dxf(Path(__file__).parents[1] / "examples/Ornek_L_Plan.dxf")[0]
        pg.scale_confirmed = True
        project = Project(name="Arayüz doğrulaması", height=2.8, pages=[pg], rooms=detect_rooms(pg, 0))
        self.window.project = project
        self.window.page.blockSignals(True)
        self.window.page.clear()
        self.window.page.addItem(pg.name)
        self.window.page.blockSignals(False)
        self.window.refresh(True)
        self.qt.processEvents()
        return project

    def click(self, name, tab=None):
        if tab is not None:
            self.window.tabs.setCurrentIndex(tab)
        widget = self.window.controls[name]
        if widget.isAncestorOf(self.window):
            raise AssertionError("Invalid control")
        for scroll in [
            self.window.navigation,
            self.window.summary_scroll,
            self.window.material_scroll,
            self.window.edit_scroll,
        ]:
            if scroll.widget().isAncestorOf(widget):
                scroll.ensureWidgetVisible(widget, 5, 5)
        self.qt.processEvents()
        self.assertTrue(widget.isEnabled(), name + " disabled")
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=widget.rect().center())
        self.qt.processEvents()

    def wait_job(self):
        deadline = time.monotonic() + 25
        while self.window.busy and time.monotonic() < deadline:
            self.qt.processEvents()
            QTest.qWait(10)
        self.assertFalse(self.window.busy, "Worker did not complete")
        self.qt.processEvents()

    def test_empty_state_and_logo(self):
        self.assertIn("TallyBeam", self.window.windowTitle())
        self.assertFalse(self.window.windowIcon().isNull())
        self.assertFalse(self.window.controls["Assign"].isEnabled())
        self.assertFalse(self.window.controls["Report"].isEnabled())
        self.assertTrue(self.window.controls["Upload"].isEnabled())
        self.assertFalse(self.window.controls["DeleteRoom"].isEnabled())

    def test_layout_controls_do_not_shrink_at_small_heights(self):
        self.fixture()
        for width, height in [(900, 520), (1100, 650), (1366, 768), (1600, 900)]:
            self.window.resize(width, height)
            self.qt.processEvents()
            for tab in range(3):
                self.window.tabs.setCurrentIndex(tab)
                self.qt.processEvents()
                for widget in self.window.findChildren(Button):
                    if widget.isVisible():
                        self.assertGreaterEqual(
                            widget.height(), widget.fontMetrics().height() + 20, widget.objectName()
                        )
            self.assertGreater(self.window.summary_scroll.widget().height(), 0)
        self.window.resize(1100, 650)
        self.window.tabs.setCurrentIndex(0)
        self.qt.processEvents()
        output = os.environ.get("MASK_UI_CAPTURE_DIR")
        if output:
            Path(output).mkdir(parents=True, exist_ok=True)
            self.window.grab().save(str(Path(output) / "main-1100x650.png"))

    def test_scroll_can_reach_every_inspector_button(self):
        self.fixture()
        self.window.resize(900, 520)
        self.window.mode.setCurrentIndex(1)
        for tab, scroll in enumerate(
            [self.window.summary_scroll, self.window.material_scroll, self.window.edit_scroll]
        ):
            self.window.tabs.setCurrentIndex(tab)
            self.qt.processEvents()
            for widget in scroll.widget().findChildren(Button):
                if not widget.isVisible():
                    continue
                scroll.ensureWidgetVisible(widget, 0, 0)
                self.qt.processEvents()
                position = widget.mapTo(scroll.viewport(), widget.rect().center())
                self.assertTrue(scroll.viewport().rect().contains(position), widget.objectName())

    def test_upload_and_analysis_jobs(self):
        path = Path(__file__).parents[1] / "examples/Ornek_L_Plan.dxf"
        with (
            patch.object(desktop.QFileDialog, "getOpenFileName", return_value=(str(path), "DXF")),
            patch.object(desktop.Window, "scale_check"),
        ):
            self.click("Upload")
            self.wait_job()
        self.assertEqual(len(self.window.project.rooms), 6)
        self.click("Analyse")
        self.wait_job()
        self.assertEqual(len(self.window.project.rooms), 6)

    def test_failed_job_keeps_project_and_restores_controls(self):
        project = self.fixture()

        def fail(_):
            raise ValueError("Test için beklenen hata")

        self.window.run_job(fail, lambda _: None)
        self.wait_job()
        self.assertEqual(self.errors, ["Test için beklenen hata"])
        self.errors.clear()
        self.assertIs(self.window.project, project)
        self.assertTrue(self.window.centralWidget().isEnabled())

    def test_selection_search_approval_and_fit(self):
        project = self.fixture()
        self.window.room_search.setText("MUTFAK")
        self.qt.processEvents()
        self.assertEqual(self.window.rooms.count(), 1)
        self.assertEqual(self.window.get_room().name, "MUTFAK")
        self.click("ApproveRoom", 0)
        self.assertTrue(self.window.get_room().confirmed)
        self.window.room_search.clear()
        self.click("ApproveAll")
        self.assertTrue(all(r.confirmed for r in project.rooms))
        self.click("Fit")
        self.assertGreater(self.window.view.transform().m11(), 0)
        self.click("ToggleRooms")
        self.assertFalse(self.window.navigation.isVisible())
        self.click("ToggleRooms")
        self.assertTrue(self.window.navigation.isVisible())

    def test_material_assignment_replace_price_and_remove(self):
        self.fixture()
        room = self.window.get_room()
        material = self.library.list()[0]
        material.price = 100
        material.labor = 20
        material.waste = 10
        self.library.save(material)
        self.window.refresh_materials()
        self.window.kind.setCurrentText("Parke")
        self.click("Assign", 1)
        self.assertEqual(len(room.finishes), 1)
        self.assertEqual(cost_rows(self.window.project)[0]["price"], 100)

        def edit(dialog):
            inputs = dialog.findChildren(QDoubleSpinBox)
            inputs[0].setValue(150)
            inputs[1].setValue(25)
            inputs[2].setValue(5)
            return True

        with patch.object(desktop, "accepted", side_effect=edit):
            self.click("EditAssignment", 1)
        self.assertEqual(cost_rows(self.window.project)[0]["price"], 150)
        self.window.kind.setCurrentText("Zemin seramiği")
        self.click("Assign", 1)
        self.assertEqual([a.kind for a in room.finishes], ["Zemin seramiği"])
        self.click("RemoveAssignment", 1)
        self.assertFalse(room.finishes)

    def test_material_add_keeps_unsaved_prices(self):
        dialog = MaterialDialog(self.window, self.library)
        dialog.show()
        self.qt.processEvents()
        dialog.table.item(0, 4).setText("1.250,50")
        dialog.add()
        self.assertEqual(dialog.table.item(0, 4).text(), "1.250,50")
        dialog.table.item(dialog.table.rowCount() - 1, 0).setText("Deneme malzemesi")
        self.assertTrue(dialog.save())
        self.assertAlmostEqual(self.library.list()[0].price, 1250.5)
        dialog.close()

    def test_invalid_material_is_not_saved(self):
        dialog = MaterialDialog(self.window, self.library)
        before = [m.price for m in self.library.list()]
        dialog.table.item(0, 4).setText("nan")
        self.assertFalse(dialog.save())
        self.errors.clear()
        self.assertEqual([m.price for m in self.library.list()], before)
        dialog.dirty = False
        dialog.close()

    def test_cost_items_add_edit_delete(self):
        dialog = CostItemsDialog(self.window, [])
        dialog.add()
        dialog.table.item(0, 0).setText("Nakliye")
        dialog.table.item(0, 5).setText("2.500,00")
        dialog.save()
        self.assertEqual(dialog.value[0]["price"], 2500)
        editor = CostItemsDialog(self.window, dialog.value)
        editor.table.item(0, 3).setText("2")
        editor.save()
        self.assertEqual(editor.value[0]["net"], 2)
        editor = CostItemsDialog(self.window, dialog.value)
        editor.table.setCurrentCell(0, 0)
        editor.remove()
        editor.save()
        self.assertEqual(editor.value, [])

    def test_expert_tools_and_cancel(self):
        self.fixture()
        self.click("ExpertEnable", 2)
        self.assertEqual(self.window.mode.currentIndex(), 1)
        for name, expected in [
            ("DrawRoom", "polygon"),
            ("RedrawRoom", "polygon"),
            ("DrawBuilding", "polygon"),
            ("Door", "door"),
            ("Window", "window"),
        ]:
            self.click(name, 2)
            self.assertEqual(self.window.view.mode, expected)
            self.click("CancelDrawing", 2)
            self.assertEqual(self.window.view.mode, "select")
        self.window.mode.setCurrentIndex(0)
        self.assertFalse(self.window.controls["DrawRoom"].isEnabled())

    def test_polygon_drawing_and_new_room(self):
        project = self.fixture()
        self.window.mode.setCurrentIndex(1)
        self.click("DrawRoom", 2)
        with patch.object(desktop.QInputDialog, "getText", return_value=("Yeni oda", True)):
            self.window.view.points = [[20, 0], [24, 0], [24, 3], [20, 3]]
            QTest.keyClick(self.window.view, Qt.Key.Key_Return)
        self.assertEqual(len(project.rooms), 7)
        self.assertEqual(project.rooms[-1].name, "Yeni oda")
        self.assertAlmostEqual(measure(project, project.rooms[-1])["area"], 12)

    def test_opening_geometry_and_room_update(self):
        project = self.fixture()
        before = len(project.pages[0].openings)
        self.window.mode.setCurrentIndex(1)
        self.click("Door", 2)
        self.window.line_selected([[0, 0], [0.9, 0]])
        self.assertEqual(len(project.pages[0].openings), before + 1)
        self.assertAlmostEqual(project.pages[0].openings[-1].width, 0.9)

    def test_indent_changes_real_polygon(self):
        self.fixture()
        room = self.window.get_room()
        before = area(room.polygon)
        self.window.mode.setCurrentIndex(1)
        with patch.object(desktop, "accepted", return_value=True):
            self.click("Indent", 2)
        self.assertAlmostEqual(area(room.polygon), before - 0.5)

    def test_missing_height_asked_once_for_wall_material(self):
        project = self.fixture()
        project.height = None
        self.window.kind.setCurrentText("Duvar boyası")
        with patch.object(desktop.QInputDialog, "getDouble", return_value=(280, True)) as question:
            self.click("Assign", 1)
            self.click("Assign", 1)
        self.assertEqual(question.call_count, 1)
        self.assertEqual(project.height, 2.8)

    def test_save_open_and_excel_menu(self):
        self.fixture()
        path = str(Path(self.temp.name) / "proje.metraj")
        with patch.object(desktop.QFileDialog, "getSaveFileName", return_value=(path, "")):
            self.window.menu_actions["Save"].trigger()
        self.assertTrue(Path(path).exists())
        self.assertFalse(self.window.dirty)
        self.window.project.name = "Değişen başlık"
        with patch.object(desktop.QFileDialog, "getOpenFileName", return_value=(path, "")):
            self.window.menu_actions["Open"].trigger()
        self.assertEqual(self.window.project.name, "Arayüz doğrulaması")
        output = str(Path(self.temp.name) / "rapor")
        with patch.object(desktop.QFileDialog, "getSaveFileName", return_value=(output, "")):
            self.window.menu_actions["Excel"].trigger()
        self.assertTrue(Path(output + ".xlsx").exists())

    def test_long_settings_forms_scroll(self):
        dialog = form_dialog(self.window, "Uzun form", [(f"Alan {i}", desktop.spin(i)) for i in range(20)])
        dialog.resize(520, 400)
        dialog.show()
        self.qt.processEvents()
        scroll = dialog.findChild(QScrollArea, "FormScroll")
        self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
        for widget in dialog.findChildren(QDoubleSpinBox):
            self.assertGreaterEqual(widget.height(), 38)
        dialog.reject()

    def test_pdf_preview_navigation_save_and_close(self):
        project = self.fixture()
        source = Path(self.temp.name) / "rapor.pdf"
        pdf_report(source, project)
        dialog = Preview(self.window, source)
        dialog.show()
        self.qt.processEvents()
        dialog.show_page()
        self.assertFalse(dialog.previous.isEnabled())
        self.assertTrue(dialog.next.isEnabled())
        QTest.mouseClick(dialog.next, Qt.MouseButton.LeftButton)
        self.assertEqual(dialog.index, 1)
        output = Path(self.temp.name) / "kopya.pdf"
        with patch.object(desktop.QFileDialog, "getSaveFileName", return_value=(str(output), "")):
            dialog.save()
        self.assertEqual(source.read_bytes(), output.read_bytes())
        dialog.reject()
        self.assertTrue(dialog.closed)

    def test_report_button_runs_worker(self):
        self.fixture()
        # Simulate a real dismissal, including done() releasing the PDF handle.
        with patch.object(Preview, "exec", new=lambda dialog: (dialog.reject(), QDialog.DialogCode.Rejected)[1]):
            self.click("Report")
            self.wait_job()
        self.assertTrue((desktop.ROOT / "preview.pdf").exists())

    def test_new_project_cancel_preserves_work(self):
        project = self.fixture()
        self.window.dirty = True
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            self.window.menu_actions["New"].trigger()
        self.assertIs(self.window.project, project)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Discard):
            self.window.menu_actions["New"].trigger()
        self.assertFalse(self.window.project.pages)
        self.assertFalse(self.window.dirty)

    def test_settings_and_room_dialog_buttons(self):
        project = self.fixture()

        def edit(dialog):
            text = dialog.findChildren(QLineEdit)
            if dialog.windowTitle() == "Proje ve ortak varsayılanlar":
                text[0].setText("Yeni proje başlığı")
            else:
                text[0].setText("Düzenlenen oda")
            return True

        with patch.object(desktop, "accepted", side_effect=edit):
            self.click("Settings")
            self.click("RoomSettings", 0)
        self.assertEqual(project.name, "Yeni proje başlığı")
        self.assertEqual(self.window.get_room().name, "Düzenlenen oda")
        self.click("Calculation", 0)
        self.assertTrue(self.info.called)

    def test_opening_review_button_and_validation(self):
        project = self.fixture()
        room = self.window.get_room()

        def edit(dialog):
            table = dialog.findChild(desktop.QTableWidget, "OpeningTable")
            self.assertGreater(table.rowCount(), 0)
            table.item(0, 1).setText("1,20")
            return True

        with patch.object(desktop, "accepted", side_effect=edit):
            self.click("Openings", 0)
        self.assertTrue(room.openings_reviewed)
        self.assertTrue(any(abs(op.width - 1.2) < 1e-8 for op in project.pages[0].openings))

    def test_scale_confirmation_and_missing_button(self):
        self.fixture()
        pg = self.window.current_page()
        pg.scale_confirmed = False
        original_exec = QMessageBox.exec

        def confirm_when_ready(dialog):
            confirmation = next((item for item in dialog.buttons() if item.text() == "Doğru"), None)
            self.assertIsNotNone(confirmation, "Scale confirmation button missing")
            # click() processes events BEFORE clicking. Queue the reply only
            # once the dialog exists, immediately before its nested event loop.
            QTimer.singleShot(0, confirmation.click)
            return original_exec(dialog)

        with patch.object(QMessageBox, "exec", new=confirm_when_ready):
            self.click("Scale")
        self.assertTrue(pg.scale_confirmed)
        self.click("CompleteMissing")
        self.assertTrue(self.info.called)

    def test_reference_calibration_updates_measured_opening_width(self):
        project = self.fixture()
        pg = project.pages[0]
        opening = Opening(point=[0, 1], width=0.9, height=2.1, measured_units=0.9)
        pg.openings.append(opening)
        pg.factor = None
        self.click("Scale")
        self.assertEqual(self.window.view.mode, "calibrate")
        with patch.object(desktop.QInputDialog, "getDouble", return_value=(400, True)):
            self.window.line_selected([[0, 0], [2, 0]])
        self.assertEqual(pg.factor, 2)
        self.assertAlmostEqual(opening.width, 1.8)
        self.assertTrue(pg.scale_confirmed)
        self.assertTrue(all(not room.confirmed for room in project.rooms))

    def test_material_and_extra_cost_launcher_buttons(self):
        project = self.fixture()
        with patch.object(MaterialDialog, "exec", return_value=QDialog.DialogCode.Rejected) as dialog:
            self.click("Materials")
            self.click("MaterialLibrary", 1)
        self.assertEqual(dialog.call_count, 2)

        def extra(dialog):
            dialog.value = [
                dict(name="Nakliye", group="Diğer giderler", unit="iş", net=1, price=2500, labor_price=0, waste=0)
            ]
            return True

        with patch.object(desktop, "accepted", side_effect=extra):
            self.click("ExtraCosts")
        self.assertEqual(project.extras[0]["price"], 2500)

    def test_symbols_delete_and_example_buttons(self):
        with patch.object(desktop.Window, "scale_check"):
            self.click("Example")
            self.wait_job()
        project = self.window.project
        self.window.mode.setCurrentIndex(1)
        signature = project.pages[0].symbols[0]["signature"]
        with patch.object(desktop.QInputDialog, "getItem", side_effect=[(signature, True), ("Kapı", True)]):
            self.click("Symbols", 2)
        self.assertEqual(self.library.symbol(signature), "Kapı")
        count = len(project.rooms)
        self.click("DeleteRoom", 2)
        self.assertEqual(len(project.rooms), count - 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
