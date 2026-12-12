"""Editable material/cost tables and native, paginated report preview."""

import copy
import json
import shutil
from dataclasses import asdict
from pathlib import Path
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QAbstractItemView,
    QMessageBox,
    QComboBox,
    QLabel,
    QScrollArea,
    QFileDialog,
)
from domain import Material, parse_number, validate_material
from reports import fmt
from ui_widgets import button, label, size_dialog

UNITS = ["m²", "m³", "m", "adet", "kg", "ton", "ay", "gün", "iş"]
GROUPS = ["Kaba işler", "İnce işler", "Diğer giderler"]


def configure_table(table, headings):
    table.setColumnCount(len(headings))
    table.setHorizontalHeaderLabels(headings)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.verticalHeader().setDefaultSectionSize(40)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    table.horizontalHeader().setStretchLastSection(True)
    table.horizontalHeader().setMinimumSectionSize(85)
    table.setColumnWidth(0, 225)
    for column in range(1, len(headings)):
        table.setColumnWidth(column, 125)


class MaterialDialog(QDialog):
    def __init__(self, parent, library):
        super().__init__(parent)
        self.lib = library
        self.materials = copy.deepcopy(library.list())
        self.deleted = []
        self.dirty = False
        self.setWindowTitle("Malzemeler ve fiyatlar")
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        root.addWidget(label("Malzeme kütüphanen", "SectionTitle"))
        root.addWidget(
            label(
                "Fiyatları bir kez kaydet. Mevcut projeye atanmış fiyatlar, yeniden uygulayana kadar korunur.",
                "Muted",
                True,
            )
        )
        self.table = QTableWidget(0, 7)
        self.table.setObjectName("MaterialTable")
        configure_table(self.table, ["Ürün", "Marka", "Kod", "Birim", "Malzeme fiyatı", "İşçilik fiyatı", "Fire %"])
        root.addWidget(self.table, 1)
        for material in self.materials:
            self.append_row(material)
        self.table.cellChanged.connect(self.mark_dirty)
        row = QHBoxLayout()
        row.addWidget(button("Yeni malzeme", self.add, name="MaterialAdd"))
        row.addWidget(button("Seçiliyi sil", self.remove, variant="danger", name="MaterialDelete"))
        row.addStretch()
        row.addWidget(button("Kaydet", self.save, True, name="MaterialSave"))
        row.addWidget(button("Kapat", self.close, name="MaterialClose"))
        root.addLayout(row)
        size_dialog(self, 1040, 590)

    def append_row(self, material):
        row = self.table.rowCount()
        self.table.blockSignals(True)
        self.table.insertRow(row)
        for column, value in enumerate(
            [
                material.name,
                material.brand,
                material.code,
                material.unit,
                fmt(material.price),
                fmt(material.labor),
                fmt(material.waste),
            ]
        ):
            self.table.setItem(row, column, QTableWidgetItem(str(value)))
        self.table.blockSignals(False)

    def mark_dirty(self, *_):
        self.dirty = True

    def add(self):
        material = Material()
        self.materials.append(material)
        self.append_row(material)
        self.table.setCurrentCell(self.table.rowCount() - 1, 0)
        self.table.editItem(self.table.item(self.table.rowCount() - 1, 0))
        self.dirty = True

    def remove(self):
        row = self.table.currentRow()
        if row < 0:
            return
        if (
            QMessageBox.question(
                self, "Malzemeyi kaldır", "Seçili malzeme kütüphaneden kaldırılsın mı? Projeye atanmış kopyası korunur."
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.deleted.append(self.materials.pop(row).id)
        self.table.removeRow(row)
        self.dirty = True

    def values(self):
        result = []
        for row, original in enumerate(self.materials):
            values = [self.table.item(row, column).text().strip() for column in range(7)]
            material = Material(
                id=original.id,
                name=values[0],
                brand=values[1],
                code=values[2],
                unit=values[3],
                price=parse_number(values[4]),
                labor=parse_number(values[5]),
                waste=parse_number(values[6]),
            )
            validate_material(material)
            result.append(material)
        return result

    def save(self):
        self.table.clearFocus()
        try:
            materials = self.values()
            with self.lib.db:
                for material_id in self.deleted:
                    self.lib.db.execute("delete from materials where id=?", (material_id,))
                for material in materials:
                    self.lib.db.execute(
                        "insert or replace into materials values(?,?)",
                        (material.id, json.dumps(asdict(material), ensure_ascii=False)),
                    )
            self.materials = materials
            self.deleted.clear()
            self.dirty = False
            return True
        except (ValueError, TypeError) as error:
            QMessageBox.warning(self, "Bilgiyi kontrol edin", str(error))
            return False

    def may_close(self):
        if self.dirty:
            choice = QMessageBox.question(
                self,
                "Kaydedilmemiş fiyatlar",
                "Değişiklikleri kaydetmek ister misiniz?",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
            )
            if choice == QMessageBox.StandardButton.Cancel or (
                choice == QMessageBox.StandardButton.Save and not self.save()
            ):
                return False
        self.dirty = False
        return True

    def closeEvent(self, event):
        if self.may_close():
            event.accept()
        else:
            event.ignore()

    def reject(self):
        if self.may_close():
            super().reject()


class CostItemsDialog(QDialog):
    def __init__(self, parent, values):
        super().__init__(parent)
        self.value = copy.deepcopy(values)
        self.setWindowTitle("Kaba işler ve diğer giderler")
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.addWidget(label("Ek maliyet kalemleri", "SectionTitle"))
        root.addWidget(
            label(
                "Yeni kalem ekleyebilir, miktar ve fiyatları değiştirebilir veya yanlış satırı kaldırabilirsin.",
                "Muted",
                True,
            )
        )
        self.table = QTableWidget(0, 7)
        configure_table(
            self.table, ["İş kalemi", "Grup", "Birim", "Net miktar", "Fire %", "Malzeme fiyatı", "İşçilik fiyatı"]
        )
        root.addWidget(self.table, 1)
        for value in self.value:
            self.append(value)
        row = QHBoxLayout()
        row.addWidget(button("Kalem ekle", self.add, name="CostAdd"))
        row.addWidget(button("Seçiliyi kaldır", self.remove, variant="danger", name="CostDelete"))
        row.addStretch()
        row.addWidget(button("Kaydet", self.save, True, name="CostSave"))
        row.addWidget(button("Vazgeç", self.reject, name="CostCancel"))
        root.addLayout(row)
        size_dialog(self, 1060, 590)

    def append(self, value):
        row = self.table.rowCount()
        self.table.insertRow(row)
        cells = [
            value.get("name", ""),
            value.get("group", "Diğer giderler"),
            value.get("unit", "iş"),
            fmt(value.get("net", 1)),
            fmt(value.get("waste", 0)),
            fmt(value.get("price", 0)),
            fmt(value.get("labor_price", 0)),
        ]
        for column, item in enumerate(cells):
            self.table.setItem(row, column, QTableWidgetItem(item))
        for column, options in [(1, GROUPS), (2, UNITS)]:
            combo = QComboBox()
            combo.addItems(options)
            combo.setCurrentText(cells[column])
            self.table.setCellWidget(row, column, combo)

    def add(self):
        self.append({})
        self.table.setCurrentCell(self.table.rowCount() - 1, 0)
        self.table.editItem(self.table.currentItem())

    def remove(self):
        if self.table.currentRow() >= 0:
            self.table.removeRow(self.table.currentRow())

    def save(self):
        self.table.clearFocus()
        try:
            values = []
            for row in range(self.table.rowCount()):
                name = self.table.item(row, 0).text().strip()
                if not name:
                    raise ValueError(f"{row+1}. satır için bir iş kalemi adı yazın.")
                numbers = [parse_number(self.table.item(row, column).text()) for column in range(3, 7)]
                if min(numbers) < 0 or numbers[1] > 100:
                    raise ValueError("Miktar ve fiyat negatif olamaz; fire %0–100 arasında olmalı.")
                values.append(
                    dict(
                        name=name,
                        group=self.table.cellWidget(row, 1).currentText(),
                        unit=self.table.cellWidget(row, 2).currentText(),
                        net=numbers[0],
                        waste=numbers[1],
                        price=numbers[2],
                        labor_price=numbers[3],
                    )
                )
            self.value = values
            self.accept()
        except ValueError as error:
            QMessageBox.warning(self, "Bilgiyi kontrol edin", str(error))


class Preview(QDialog):
    def __init__(self, parent, path):
        super().__init__(parent)
        import pypdfium2 as pdfium

        self.path = str(path)
        self.pdf = pdfium.PdfDocument(self.path)
        self.index = 0
        self.closed = False
        self.setWindowTitle("TallyBeam · Rapor")
        root = QVBoxLayout(self)
        row = QHBoxLayout()
        self.previous = button("Önceki", lambda: self.move(-1), name="PreviewPrevious")
        self.next = button("Sonraki", lambda: self.move(1), name="PreviewNext")
        self.page_label = label()
        row.addWidget(self.previous)
        row.addWidget(self.page_label)
        row.addWidget(self.next)
        row.addStretch()
        self.zoom = QComboBox()
        self.zoom.addItems(["Sayfaya sığdır", "%75", "%100", "%125", "%150"])
        self.zoom.currentIndexChanged.connect(self.show_page)
        row.addWidget(self.zoom)
        row.addWidget(button("PDF kaydet", self.save, True, name="PreviewSave"))
        root.addLayout(row)
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll = QScrollArea()
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setWidget(self.image)
        root.addWidget(self.scroll, 1)
        size_dialog(self, 1060, 900)
        QTimer.singleShot(0, self.show_page)

    def show_page(self, *_):
        if self.closed:
            return
        page = self.pdf[self.index]
        try:
            factor = [0.0, 0.75, 1.0, 1.25, 1.5][self.zoom.currentIndex()]
            if factor == 0:
                factor = max(
                    0.25,
                    min(
                        (self.scroll.viewport().width() - 28) / page.get_width(),
                        (self.scroll.viewport().height() - 28) / page.get_height(),
                    ),
                )
            bitmap = page.render(scale=factor)
            try:
                image = bitmap.to_pil().convert("RGB")
                qimage = QImage(
                    image.tobytes(), image.width, image.height, image.width * 3, QImage.Format.Format_RGB888
                ).copy()
                self.image.setPixmap(QPixmap.fromImage(qimage))
                self.image.resize(qimage.size())
            finally:
                bitmap.close()
        finally:
            page.close()
        self.page_label.setText(f"{self.index+1} / {len(self.pdf)}")
        self.previous.setEnabled(self.index > 0)
        self.next.setEnabled(self.index < len(self.pdf) - 1)

    def move(self, delta):
        self.index = max(0, min(len(self.pdf) - 1, self.index + delta))
        self.show_page()

    def save(self):
        path, _ = QFileDialog.getSaveFileName(self, "PDF raporunu kaydet", "Metraj_Raporu.pdf", "PDF (*.pdf)")
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".pdf":
            target = target.with_suffix(".pdf")
        try:
            if target.resolve() != Path(self.path).resolve():
                shutil.copy2(self.path, target)
        except OSError as error:
            QMessageBox.warning(self, "Rapor kaydedilemedi", str(error))

    def done(self, result):
        if not self.closed:
            self.pdf.close()
            self.closed = True
        super().done(result)
