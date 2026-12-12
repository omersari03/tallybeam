from __future__ import annotations
import sys, traceback, copy, math, os, shutil
from pathlib import Path
from dataclasses import asdict
from PySide6.QtCore import Qt, Signal, Slot, QThread, QPointF, QRectF, QTimer, QUrl
from PySide6.QtGui import (
    QColor,
    QPen,
    QBrush,
    QPainter,
    QPainterPath,
    QPolygonF,
    QPixmap,
    QAction,
    QKeySequence,
    QIcon,
    QDesktopServices,
)
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QComboBox,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QGraphicsView,
    QGraphicsScene,
    QGraphicsItem,
    QFileDialog,
    QMessageBox,
    QDialog,
    QDialogButtonBox,
    QLineEdit,
    QSpinBox,
    QCheckBox,
    QTableWidget,
    QTableWidgetItem,
    QAbstractItemView,
    QHeaderView,
    QProgressDialog,
    QInputDialog,
    QFrame,
    QTabWidget,
    QStackedWidget,
    QSizePolicy,
)
from domain import *
from engine import import_plan, analyse, similar_symbols
from reports import pdf_report, xlsx_report, fmt

from ui_widgets import (
    APP_NAME,
    ASSETS,
    button,
    spin,
    accepted,
    form_dialog,
    label,
    panel,
    scroll_panel,
    MetricCard,
    configure_application,
    size_dialog,
)
from dialogs import MaterialDialog, CostItemsDialog, Preview, configure_table


class Job(QThread):
    progress = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self.fn(self.progress.emit)
        except Exception as error:
            (ROOT / "last_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            self.error = str(error)


class PlanView(QGraphicsView):
    selected = Signal(str)
    polygon_done = Signal(list)
    line_done = Signal(list)
    rect_done = Signal(list)
    cancelled = Signal()

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.mode = "select"
        self.points = []
        self.rubber = None
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_mode(self, mode):
        self.mode = mode
        self.points = []
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag if mode == "select" else QGraphicsView.DragMode.NoDrag)
        self.setCursor(Qt.CursorShape.ArrowCursor if mode == "select" else Qt.CursorShape.CrossCursor)
        if self.rubber:
            self.scene().removeItem(self.rubber)
            self.rubber = None

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.mode != "select":
            p = self.mapToScene(event.position().toPoint())
            self.points.append([p.x(), p.y()])
            if self.mode in ["calibrate", "door", "window", "symbol"] and len(self.points) == 2:
                pts = self.points[:]
                mode = self.mode
                self.set_mode("select")
                if mode == "symbol":
                    self.rect_done.emit(pts)
                else:
                    self.line_done.emit(pts)
            return
        if self.mode == "select":
            for item in self.items(event.position().toPoint()):
                if item.data(0):
                    self.selected.emit(str(item.data(0)))
                    break
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.points:
            p = self.mapToScene(event.position().toPoint())
            pts = self.points + [[p.x(), p.y()]]
            if self.rubber:
                self.scene().removeItem(self.rubber)
            pen = QPen(QColor("#B05584"), 2)
            pen.setCosmetic(True)
            self.rubber = self.scene().addPolygon(
                QPolygonF([QPointF(*x) for x in pts]), pen, QBrush(QColor(176, 85, 132, 35))
            )
        super().mouseMoveEvent(event)

    def finish(self):
        pts = self.points[:]
        if len(pts) > 1 and math.dist(pts[-1], pts[-2]) < 1e-8:
            pts.pop()
        if len(pts) >= 3:
            self.set_mode("select")
            self.polygon_done.emit(pts)

    def mouseDoubleClickEvent(self, event):
        if self.mode == "polygon":
            self.finish()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        if event.key() in [Qt.Key.Key_Return, Qt.Key.Key_Enter] and self.mode == "polygon":
            self.finish()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.set_mode("select")
            self.cancelled.emit()
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event):
        scale = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        if 1e-5 < abs(self.transform().m11() * scale) < 1e5:
            self.scale(scale, scale)

    def fit(self):
        if not self.scene().sceneRect().isEmpty():
            self.fitInView(self.scene().sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)


class Window(QMainWindow):
    def __init__(self, library=None):
        super().__init__()
        self.setWindowTitle(APP_NAME + " · " + VERSION)
        self.setWindowIcon(QIcon(str(ASSETS / "brand.ico")))
        self.setMinimumSize(820, 480)
        available = self.screen().availableGeometry()
        self.resize(min(1460, available.width() - 36), min(940, available.height() - 54))
        self.lib = library if library is not None else Library()
        self.project = self.default_project()
        self.path = None
        self.dirty = False
        self.current = None
        self.action_mode = ""
        self.replacing = None
        self.busy = False
        self.jobs = set()
        self.controls = {}
        self.menu_actions = {}
        self.visible = []
        self.build_ui()
        self.make_menu()
        self.refresh_materials()
        self.refresh()
        self.statusBar().showMessage("v" + VERSION + "  ·  Planlar ve hesaplar cihazında saklanır")

    def default_project(self):
        project = Project()
        for key, value in (self.lib.setting("defaults") or {}).items():
            if key in ["height", "door_height", "window_height", "window_sill", "vat", "contingency", "currency"]:
                setattr(project, key, value)
        return project

    def control(self, name, text, callback, primary=False, **kwargs):
        widget = button(text, lambda: self.guard(callback), primary, name=name, **kwargs)
        self.controls[name] = widget
        return widget

    def build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(16, 12, 16, 10)
        outer.setSpacing(10)
        brand = QFrame()
        brand.setObjectName("BrandBar")
        row = QHBoxLayout(brand)
        row.setContentsMargins(18, 12, 18, 12)
        logo = QLabel()
        logo.setObjectName("BrandLogo")
        logo.setPixmap(
            QPixmap(str(ASSETS / "brand.png")).scaled(
                54, 54, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        )
        logo.setFixedSize(56, 56)
        row.addWidget(logo)
        titles = QVBoxLayout()
        titles.setSpacing(3)
        titles.addWidget(label("TallyBeam", "BrandTitle"))
        titles.addWidget(label("Metraj ve maliyet  ·  Ölç, kontrol et, raporla", "Muted"))
        row.addLayout(titles)
        row.addStretch()
        self.mode = QComboBox()
        self.mode.setObjectName("WorkMode")
        self.mode.addItems(["Hızlı mod", "Uzman mod"])
        self.mode.setMinimumWidth(125)
        self.mode.setMinimumHeight(38)
        row.addWidget(self.mode)
        outer.addWidget(brand)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        actions.addWidget(self.control("Upload", "1   Proje yükle", self.upload), 1)
        actions.addWidget(self.control("Analyse", "2   Analiz et", self.analyse_page), 1)
        actions.addWidget(self.control("Report", "3   Rapor al", self.report, True), 1)
        outer.addLayout(actions)
        cards = QHBoxLayout()
        cards.setSpacing(10)
        self.cards = []
        for title, color in [
            ("Mahal", "#7962CB"),
            ("Net zemin", "#269B88"),
            ("Doğrudan maliyet", "#6085C2"),
            ("Genel toplam", "#C37688"),
        ]:
            card = MetricCard(title, color)
            cards.addWidget(card, 1)
            self.cards.append(card)
        outer.addLayout(cards)
        note_row = QHBoxLayout()
        note_row.setSpacing(12)
        self.notice = label("Planını yükle; ölçüleri çizimden okuyalım.", "Notice", True)
        self.notice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        note_row.addWidget(self.notice, 1)
        note_row.addWidget(self.control("CompleteMissing", "Eksikleri tamamla", self.complete_missing, variant="mint"))
        outer.addLayout(note_row)
        tools = QHBoxLayout()
        tools.setSpacing(8)
        self.page = QComboBox()
        self.page.setObjectName("PlanPage")
        self.page.setMinimumHeight(38)
        self.page.setMinimumWidth(110)
        self.page.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.page.setMinimumContentsLength(12)
        self.page.currentIndexChanged.connect(self.page_changed)
        tools.addWidget(self.page, 1)
        tools.addWidget(self.control("ToggleRooms", "Mahaller", self.toggle_rooms))
        tools.addWidget(self.control("Fit", "Sığdır", lambda: self.view.fit()))
        tools.addWidget(self.control("Scale", "Ölçek", self.scale_check))
        tools.addWidget(self.control("Materials", "Malzemeler / fiyatlar", self.materials))
        outer.addLayout(tools)
        self.splitter = QSplitter()
        self.splitter.setObjectName("WorkspaceSplitter")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(6)
        outer.addWidget(self.splitter, 1)
        navigation = panel()
        nav = QVBoxLayout(navigation)
        nav.setContentsMargins(12, 12, 12, 12)
        nav.setSpacing(9)
        self.rooms_caption = label("Mahaller", "SectionTitle")
        nav.addWidget(self.rooms_caption)
        self.room_search = QLineEdit()
        self.room_search.setObjectName("RoomSearch")
        self.room_search.setPlaceholderText("Mahal ara…")
        self.room_search.setClearButtonEnabled(True)
        self.room_search.textChanged.connect(lambda: self.refresh())
        nav.addWidget(self.room_search)
        self.rooms = QListWidget()
        self.rooms.setObjectName("Rooms")
        self.rooms.setMinimumHeight(145)
        self.rooms.setMaximumHeight(520)
        self.rooms.currentRowChanged.connect(self.room_changed)
        nav.addWidget(self.rooms, 1)
        nav.addWidget(self.control("ApproveAll", "Sınırları onayla", self.approve_all, variant="mint"))
        nav.addWidget(self.control("Settings", "Proje ayarları", self.settings))
        nav.addWidget(self.control("ExtraCosts", "Ek maliyet kalemleri", self.extra))
        self.navigation = scroll_panel(navigation, "NavigationScroll")
        self.navigation.setMinimumWidth(185)
        self.navigation.setMaximumWidth(265)
        self.splitter.addWidget(self.navigation)
        self.plan_stack = QStackedWidget()
        self.plan_stack.setMinimumWidth(150)
        empty = panel()
        empty_layout = QVBoxLayout(empty)
        empty_layout.addStretch()
        empty_logo = QLabel()
        empty_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_logo.setPixmap(
            QPixmap(str(ASSETS / "brand.png")).scaled(
                105, 105, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        )
        empty_layout.addWidget(empty_logo)
        welcome = label("Yeni projen burada başlıyor", "SectionTitle", True)
        welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(welcome)
        hint = label("PDF veya DXF yükle. Bulunan sınırları kontrol et, malzemeni seç.", "Muted", True)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(hint)
        empty_layout.addWidget(self.control("Example", "Örnek planı aç", self.example))
        empty_layout.addStretch()
        self.plan_stack.addWidget(empty)
        self.view = PlanView()
        self.view.setObjectName("PlanView")
        self.view.selected.connect(self.select_room)
        self.view.polygon_done.connect(self.add_polygon)
        self.view.line_done.connect(self.line_selected)
        self.view.rect_done.connect(self.symbol_rect)
        self.view.cancelled.connect(self.cancel_drawing)
        self.plan_stack.addWidget(self.view)
        self.splitter.addWidget(self.plan_stack)
        inspector = panel()
        right = QVBoxLayout(inspector)
        right.setContentsMargins(14, 13, 14, 10)
        right.setSpacing(7)
        self.roomtitle = label("Mahal seç", "RoomTitle", True)
        right.addWidget(self.roomtitle)
        self.room_state = label("Ölçü ve malzemeler burada görünür.", "Muted", True)
        right.addWidget(self.room_state)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("InspectorTabs")
        self.tabs.setDocumentMode(True)
        right.addWidget(self.tabs, 1)
        summary = QWidget()
        summary_layout = QVBoxLayout(summary)
        summary_layout.setContentsMargins(0, 5, 9, 9)
        summary_layout.setSpacing(10)
        grid = QGridLayout()
        grid.setSpacing(8)
        self.room_metrics = {}
        for index, (key, title, color) in enumerate(
            [
                ("area", "Zemin", "#7962CB"),
                ("ceiling", "Tavan", "#6085C2"),
                ("paint", "Duvar boyası", "#C37688"),
                ("skirt", "Süpürgelik", "#269B88"),
            ]
        ):
            metric = MetricCard(title, color, True)
            self.room_metrics[key] = metric
            grid.addWidget(metric, index // 2, index % 2)
        summary_layout.addLayout(grid)
        self.room_cost = MetricCard("Mahal maliyeti", "#7962CB", True)
        summary_layout.addWidget(self.room_cost)
        self.confirm = self.control("ApproveRoom", "Sınırı onayla", self.approve_room, True)
        summary_layout.addWidget(self.confirm)
        summary_layout.addWidget(self.control("Openings", "Kapı / pencereleri yönet", self.openings))
        summary_layout.addWidget(self.control("Calculation", "Hesabı göster", self.show_calculation))
        summary_layout.addWidget(self.control("RoomSettings", "Mahal bilgileri / istisnalar", self.room_settings))
        summary_layout.addStretch()
        self.summary_scroll = scroll_panel(summary, "SummaryScroll")
        self.tabs.addTab(self.summary_scroll, "Özet")
        finishes = QWidget()
        finish_layout = QVBoxLayout(finishes)
        finish_layout.setContentsMargins(0, 5, 9, 9)
        finish_layout.setSpacing(10)
        finish_layout.addWidget(label("İmalat", "Muted"))
        self.kind = QComboBox()
        self.kind.setObjectName("FinishKind")
        self.kind.addItems(list(KINDS))
        self.kind.setMinimumHeight(38)
        self.kind.currentIndexChanged.connect(lambda _index: self.refresh_materials(True))
        finish_layout.addWidget(self.kind)
        finish_layout.addWidget(label("Malzeme", "Muted"))
        self.material = QComboBox()
        self.material.setObjectName("MaterialChoice")
        self.material.setMinimumHeight(38)
        self.material.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.material.setMinimumContentsLength(15)
        self.material.currentIndexChanged.connect(self.material_details)
        finish_layout.addWidget(self.material)
        self.material_hint = label("Kütüphaneden malzeme seç.", "Hint", True)
        finish_layout.addWidget(self.material_hint)
        finish_layout.addWidget(self.control("Assign", "Mahale uygula", self.assign, True))
        finish_layout.addWidget(label("Atanmış imalatlar", "SectionTitle"))
        self.assigned = QListWidget()
        self.assigned.setObjectName("AssignedFinishes")
        self.assigned.setMinimumHeight(125)
        self.assigned.setMaximumHeight(230)
        self.assigned.currentRowChanged.connect(lambda: self.update_controls())
        finish_layout.addWidget(self.assigned)
        finish_layout.addWidget(self.control("EditAssignment", "Fiyat / fire düzenle", self.edit_assignment))
        finish_layout.addWidget(
            self.control("RemoveAssignment", "Seçili imalatı kaldır", self.remove_assignment, variant="danger")
        )
        finish_layout.addWidget(self.control("MaterialLibrary", "Malzeme kütüphanesi", self.materials))
        finish_layout.addStretch()
        self.material_scroll = scroll_panel(finishes, "MaterialScroll")
        self.tabs.addTab(self.material_scroll, "Malzeme")
        edit = QWidget()
        edit_layout = QVBoxLayout(edit)
        edit_layout.setContentsMargins(0, 5, 9, 9)
        edit_layout.setSpacing(9)
        self.expert_hint = label("Çizim araçları için Uzman modu aç.", "Hint", True)
        edit_layout.addWidget(self.expert_hint)
        edit_layout.addWidget(
            self.control("ExpertEnable", "Uzman modu aç", lambda: self.mode.setCurrentIndex(1), variant="mint")
        )
        self.expert = QWidget()
        expert_layout = QVBoxLayout(self.expert)
        expert_layout.setContentsMargins(0, 0, 0, 0)
        expert_layout.setSpacing(9)
        for name, text, fn in [
            ("DrawRoom", "Mahal sınırı çiz", self.draw_room),
            ("DrawBuilding", "Bina sınırı çiz", self.draw_building),
            ("RedrawRoom", "Seçili sınırı düzelt", self.redraw_room),
            ("Indent", "Girinti / Çıkıntı Ekle", self.indent),
            ("Door", "Kapı işaretle", lambda: self.mark_opening("door")),
            ("Window", "Pencere işaretle", lambda: self.mark_opening("window")),
            ("Symbols", "Aynı sembolleri bul", self.symbol_mode),
        ]:
            expert_layout.addWidget(self.control(name, text, fn))
        expert_layout.addWidget(self.control("CancelDrawing", "Çizimi iptal et", self.cancel_drawing))
        edit_layout.addWidget(self.expert)
        edit_layout.addWidget(self.control("DeleteRoom", "Seçili mahali kaldır", self.delete_room, variant="danger"))
        edit_layout.addStretch()
        self.edit_scroll = scroll_panel(edit, "EditScroll")
        self.tabs.addTab(self.edit_scroll, "Düzelt")
        inspector.setMinimumWidth(310)
        inspector.setMaximumWidth(430)
        self.splitter.addWidget(inspector)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([215, 825, 350])
        self.mode.currentIndexChanged.connect(self.mode_changed)
        self.tabs.currentChanged.connect(lambda: self.update_controls())
        self.expert.setEnabled(False)

    def toggle_rooms(self):
        self.navigation.setVisible(not self.navigation.isVisible())

    def mode_changed(self, index):
        self.expert.setEnabled(index == 1)
        self.controls["ExpertEnable"].setVisible(index == 0)
        self.expert_hint.setText(
            "Çizim araçları açık. Enter ile tamamla, Esc ile iptal et."
            if index
            else "Çizim araçları için Uzman modu aç."
        )
        if index:
            self.tabs.setCurrentIndex(2)
        else:
            self.cancel_drawing()
        self.update_controls()

    def update_controls(self):
        if not hasattr(self, "assigned"):
            return
        pg = self.current_page()
        room = self.get_room()
        has_plan = pg is not None
        for name in [
            "Report",
            "Fit",
            "Scale",
            "CompleteMissing",
            "DrawRoom",
            "DrawBuilding",
            "Door",
            "Window",
            "Symbols",
        ]:
            if name in self.controls:
                self.controls[name].setEnabled(has_plan and not self.busy)
        for name in ["ApproveRoom", "Openings", "Calculation", "RoomSettings", "Assign", "DeleteRoom", "RedrawRoom"]:
            self.controls[name].setEnabled(room is not None and not self.busy)
        assigned = room is not None and 0 <= self.assigned.currentRow() < len(room.finishes)
        self.controls["EditAssignment"].setEnabled(assigned and not self.busy)
        self.controls["RemoveAssignment"].setEnabled(assigned and not self.busy)
        self.controls["ApproveAll"].setEnabled(bool(self.visible) and not self.busy)
        building = has_plan and any(x["page"] == self.page.currentIndex() for x in self.project.building_polygons)
        self.controls["Indent"].setEnabled(bool(has_plan and pg.factor and (room or building)) and not self.busy)
        self.controls["Assign"].setEnabled(room is not None and self.material.count() > 0 and not self.busy)
        if "Excel" in self.menu_actions:
            self.menu_actions["Excel"].setEnabled(has_plan)

    def material_details(self, *_):
        if not hasattr(self, "material_hint"):
            return
        material = next((x for x in self.lib.list() if x.id == self.material.currentData()), None)
        if material:
            self.material_hint.setText(
                f"Malzeme: {fmt(material.price)} {self.project.currency}/{material.unit}\nİşçilik: {fmt(material.labor)} {self.project.currency}/{material.unit}  ·  Fire: %{fmt(material.waste)}"
            )
        else:
            self.material_hint.setText("Bu birimde malzeme bulunamadı. Kütüphaneden bir malzeme ekle.")

    def edit_assignment(self):
        room = self.get_room()
        index = self.assigned.currentRow()
        if room is None or not 0 <= index < len(room.finishes):
            return
        assignment = room.finishes[index]
        material = Material(**assignment.material)
        price = spin(material.price)
        labor = spin(material.labor)
        waste = spin(material.waste, 100)
        dialog = form_dialog(
            self,
            "Mahal için fiyat ve fire",
            [
                ("Malzeme", label(material.name, wrap=True)),
                ("Malzeme birim fiyatı", price),
                ("İşçilik birim fiyatı", labor),
                ("Fire %", waste),
            ],
        )
        if accepted(dialog):
            material.price = price.value()
            material.labor = labor.value()
            material.waste = waste.value()
            validate_material(material)
            assignment.material = asdict(material)
            self.changed()

    def cancel_drawing(self):
        self.action_mode = ""
        self.replacing = None
        self.view.set_mode("select")
        self.statusBar().showMessage("Çizim aracı kapatıldı. Plan üzerinde bir mahal seçebilirsin.", 4000)

    def make_menu(self):
        file = self.menuBar().addMenu("Dosya")
        for name, title, fn, key in [
            ("New", "Yeni proje", self.new, "Ctrl+N"),
            ("Open", "Kaydedilmiş proje aç", self.open, "Ctrl+O"),
            ("Save", "Kaydet", self.save, "Ctrl+S"),
            ("SaveAs", "Farklı kaydet", lambda: self.save(True), "Ctrl+Shift+S"),
            ("Excel", "Excel raporu", self.excel, None),
            ("Example", "Örnek plan yükle", self.example, None),
        ]:
            a = QAction(title, self)
            a.setObjectName(name)
            a.triggered.connect(lambda checked=False, callback=fn: self.guard(callback))
            self.menu_actions[name] = a
            if key:
                a.setShortcut(QKeySequence(key))
            file.addAction(a)
        helpmenu = self.menuBar().addMenu("Yardım")
        a = QAction("Bu sürümde neler var?", self)
        a.triggered.connect(self.about)
        helpmenu.addAction(a)
        for name, title, callback in [
            ("ManualOpen", "Kullanım kılavuzunu aç", self.open_manual),
            ("ManualDownload", "PDF kılavuzunu indir…", self.download_manual),
        ]:
            action = QAction(title, self)
            action.setObjectName(name)
            action.triggered.connect(lambda checked=False, fn=callback: self.guard(fn))
            if name == "ManualOpen":
                action.setShortcut(QKeySequence("F1"))
            helpmenu.insertAction(a, action)
            self.menu_actions[name] = action
        helpmenu.addAction(
            "Çalışma kayıtları",
            lambda: QMessageBox.information(
                self, "Çalışma kayıtları", str(ROOT) + "\n\nHata ayrıntıları last_error.txt dosyasına kaydedilir."
            ),
        )

    def manual_path(self):
        path = Path(__file__).parent / "docs" / "Kullanim_Kilavuzu.pdf"
        if not path.is_file():
            raise ValueError("Kullanım kılavuzu bulunamadı. Güncel kurulum paketini yeniden çalıştırın.")
        return path

    def open_manual(self):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.manual_path()))):
            raise ValueError("PDF görüntüleyici açılamadı. PDF kılavuzunu indir seçeneğiyle dosyayı kaydedin.")

    def download_manual(self):
        source = self.manual_path()
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Kullanım kılavuzunu kaydet",
            str(Path.home() / "Downloads" / "TallyBeam_Kullanim_Kilavuzu.pdf"),
            "PDF (*.pdf)",
        )
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".pdf":
            target = target.with_suffix(".pdf")
        if target.resolve() != source.resolve():
            shutil.copyfile(source, target)
        self.statusBar().showMessage("Kullanım kılavuzu kaydedildi: " + str(target), 10000)

    def about(self):
        QMessageBox.information(
            self,
            "Ön sürüm kapsamı",
            "Yerel Windows masaüstü uygulaması. PDF/DXF vektörleri, kapalı mahal adayları, raster kapalı alan analizi, poligon metrajı, malzeme kütüphanesi, PDF ve Excel raporu.\n\nDoğrudan DWG okuma ve eğitilmiş genel kapı/pencere/kolon AI modeli bu sürümde yoktur. DXF için açık blok adları ve ölçüleri kullanılır. Taranmış planlarda Windows OCR dil paketi gerekebilir. Algılama puanları istatistiksel doğruluk yüzdesi değildir.\n\nFarklı ölçekli detayları aynı sayfada topluca hesaplamayın; ayrı sayfa/plan olarak alın. Kurulum ve arayüz Windows üzerinde ayrıca doğrulanmalıdır.",
        )

    def guard(self, fn):
        try:
            return fn()
        except Exception as e:
            (ROOT / "last_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            QMessageBox.warning(self, "İşlem tamamlanamadı", str(e))
            return None

    def run_job(self, fn, done):
        if self.busy:
            return
        self.cancel_drawing()
        self.busy = True
        self._completion = done
        self.centralWidget().setEnabled(False)
        self.menuBar().setEnabled(False)
        self.progress = QProgressDialog("İşleniyor…", None, 0, 0, self)
        self.progress.setWindowTitle(APP_NAME)
        self.progress.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.progress.setMinimumDuration(0)
        self.progress.show()
        self.job = Job(fn)
        self.jobs.add(self.job)
        self.job.progress.connect(self.progress.setLabelText)
        self.job.finished.connect(self.job_finished)
        self.job.start()

    @Slot()
    def job_finished(self):
        job = self.job
        result = job.result
        error = job.error
        callback = self._completion
        self.jobs.discard(job)
        job.deleteLater()
        self.busy = False
        self.progress.close()
        self.progress.deleteLater()
        self.centralWidget().setEnabled(True)
        self.menuBar().setEnabled(True)
        self.update_controls()
        if error:
            QMessageBox.warning(self, "İşlem tamamlanamadı", error)
        else:
            self.guard(lambda: callback(result))

    def changed(self):
        if self.project.building_polygons:
            self.project.building_area = sum(
                area(x["polygon"]) * self.project.pages[x["page"]].factor ** 2 * x["repeat"]
                for x in self.project.building_polygons
                if self.project.pages[x["page"]].factor is not None
            )
        self.dirty = True
        self.refresh()

    def current_page(self):
        return (
            self.project.pages[self.page.currentIndex()]
            if 0 <= self.page.currentIndex() < len(self.project.pages)
            else None
        )

    def get_room(self):
        return next((r for r in self.project.rooms if r.id == self.current), None)

    def refresh(self, fit=False):
        pg = self.current_page()
        current = self.current
        self.rooms.blockSignals(True)
        self.rooms.clear()
        self.visible = []
        query = self.room_search.text().strip().casefold()
        for r in self.project.rooms:
            if r.page != self.page.currentIndex() or (query and query not in r.name.casefold()):
                continue
            m = measure(self.project, r)
            tag = "✓" if r.confirmed else "Kontrol"
            it = QListWidgetItem(f'{r.name}\n{fmt(m["area"])} m²   ·   {tag}')
            it.setData(Qt.ItemDataRole.UserRole, r.id)
            it.setToolTip(f"{r.method}\nKontrol skoru: {r.score:.0%}. Kalibre edilmiş doğruluk olasılığı değildir.")
            self.rooms.addItem(it)
            self.visible.append(r.id)
        if current not in self.visible:
            current = self.visible[0] if self.visible else None
        self.current = current
        if current is not None:
            self.rooms.setCurrentRow(self.visible.index(current))
        self.rooms.blockSignals(False)
        t = totals(self.project)
        totalarea = sum((measure(self.project, r)["area"] or 0) * r.repeat for r in self.project.rooms)
        vals = [
            ("Mahal", str(len(self.project.rooms))),
            ("Net zemin", fmt(totalarea) + " m²"),
            ("Doğrudan maliyet", fmt(t["base"]) + " " + self.project.currency),
            ("Genel toplam", fmt(t["total"]) + " " + self.project.currency),
        ]
        for c, (title, value) in zip(self.cards, vals):
            c.set_value(value)
        self.rooms_caption.setText(f"Mahaller · {len(self.visible)}")
        missing = issues(self.project)
        if not self.project.pages:
            self.notice.setText("Planınızı yükleyin. Ölçüleri çizimden okuyalım; siz sonucu kontrol edin.")
        else:
            scale = (
                "Ölçek bekleniyor"
                if pg and pg.factor is None
                else ("Ölçek onaylı" if pg and pg.scale_confirmed else "Ölçeği onaylayın")
            )
            self.notice.setText(
                f"{len(self.visible)} mahal · {len(pg.openings) if pg else 0} açıklık · {scale}\n"
                + (
                    f"{len(missing)} kontrol / eksik bilgi var."
                    if missing
                    else "Kontroller tamamlandı. Rapor alabilirsin."
                )
            )
        self.notice.setToolTip("\n".join(missing[:15]))
        self.draw_plan(fit)
        self.room_details()
        self.update_controls()

    def page_changed(self):
        self.cancel_drawing()
        self.current = None
        self.room_search.blockSignals(True)
        self.room_search.clear()
        self.room_search.blockSignals(False)
        self.refresh(True)

    def draw_plan(self, fit=False):
        scene = self.view.scene()
        scene.clear()
        self._room_shapes = {}
        self.view.rubber = None
        pg = self.current_page()
        self.plan_stack.setCurrentIndex(1 if pg else 0)
        if not pg:
            return
        if pg.image:
            pix = QPixmap(pg.image)
            it = scene.addPixmap(pix)
            if pix.width():
                it.setScale(pg.width / pix.width())
            it.setZValue(-10)
        else:
            pen = QPen(QColor("#A4ACB9"), 1)
            pen.setCosmetic(True)
            linework = QPainterPath()
            for a, b in pg.lines:
                linework.moveTo(*a)
                linework.lineTo(*b)
            scene.addPath(linework, pen).setZValue(-5)
        for r in self.project.rooms:
            if r.page != self.page.currentIndex():
                continue
            color = QColor("#684D9D" if r.confirmed else "#B05584")
            pen = QPen(color, 3 if r.id == self.current else 1.5)
            pen.setCosmetic(True)
            color.setAlpha(
                (70 if r.id == self.current else 30)
                if self.kind.currentText() not in ["Duvar boyası", "Duvar seramiği", "Süpürgelik"]
                else 0
            )
            path = QPainterPath()
            path.setFillRule(Qt.FillRule.OddEvenFill)
            for ring in [r.polygon] + r.holes:
                path.addPolygon(QPolygonF([QPointF(*point) for point in ring]))
                path.closeSubpath()
            item = scene.addPath(path, pen, QBrush(color))
            item.setData(0, r.id)
            item.setZValue(5)
            self._room_shapes[r.id] = item
            center = item.boundingRect().center()
            label = scene.addSimpleText(r.name)
            label.setPos(center)
            label.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            label.setBrush(QApplication.palette().color(QApplication.palette().ColorRole.Text))
            label.setData(0, r.id)
            label.setZValue(7)
        for shape in self.project.building_polygons:
            if shape["page"] == self.page.currentIndex():
                pen = QPen(QColor("#149FCB"), 3, Qt.PenStyle.DashLine)
                pen.setCosmetic(True)
                scene.addPolygon(QPolygonF([QPointF(*point) for point in shape["polygon"]]), pen).setZValue(8)
        radius = max(pg.width, pg.height) / 300
        for op in pg.openings:
            pen = QPen(QColor("#EA8E2E" if op.kind == "Kapı" else "#18A3AC"), 2)
            pen.setCosmetic(True)
            scene.addEllipse(op.point[0] - radius, op.point[1] - radius, radius * 2, radius * 2, pen)
        bounds = QRectF(0, 0, max(pg.width, 1), max(pg.height, 1))
        for room in self.project.rooms:
            if room.page == self.page.currentIndex():
                bounds = bounds.united(QPolygonF([QPointF(*pt) for pt in room.polygon]).boundingRect())
        for shape in self.project.building_polygons:
            if shape["page"] == self.page.currentIndex():
                bounds = bounds.united(QPolygonF([QPointF(*pt) for pt in shape["polygon"]]).boundingRect())
        scene.setSceneRect(
            bounds.adjusted(
                -bounds.width() * 0.03, -bounds.height() * 0.03, bounds.width() * 0.03, bounds.height() * 0.03
            )
        )
        if fit:
            QTimer.singleShot(0, self.view.fit)

    def room_changed(self, row):
        if 0 <= row < len(self.visible):
            self.current = self.visible[row]
            # Selection changes styling only; retain the expensive CAD scene and zoom.
            for room in self.project.rooms:
                item = getattr(self, "_room_shapes", {}).get(room.id)
                if item is None:
                    continue
                color = QColor("#684D9D" if room.confirmed else "#B05584")
                pen = QPen(color, 3 if room.id == self.current else 1.5)
                pen.setCosmetic(True)
                color.setAlpha(
                    (70 if room.id == self.current else 30)
                    if self.kind.currentText() not in ["Duvar boyası", "Duvar seramiği", "Süpürgelik"]
                    else 0
                )
                item.setPen(pen)
                item.setBrush(QBrush(color))
            self.room_details()
            self.update_controls()

    def select_room(self, id):
        if id in self.visible:
            self.rooms.setCurrentRow(self.visible.index(id))

    def room_details(self):
        r = self.get_room()
        selected = self.assigned.currentRow()
        self.assigned.blockSignals(True)
        self.assigned.clear()
        self.confirm.setEnabled(r is not None)
        if not r:
            self.roomtitle.setText("Mahal seç")
            self.room_state.setText("Plan üzerinde bir odaya tıkla.")
            for card in self.room_metrics.values():
                card.set_value("—")
            self.room_cost.set_value("—")
            self.assigned.blockSignals(False)
            return
        m = measure(self.project, r)
        self.roomtitle.setText(r.name)
        self.room_state.setText(
            ("Sınır onaylı" if r.confirmed else "Sınır kontrolü bekliyor")
            + (f" · {r.repeat} tekrar" if r.repeat > 1 else "")
        )
        for key, card in self.room_metrics.items():
            card.set_value(fmt(m[key]) + (" m" if key == "skirt" else " m²"))
        rows = [row for row in cost_rows(self.project) if row.get("room_id") == r.id]
        value = sum(row["total"] or 0 for row in rows)
        self.room_cost.set_value(fmt(value) + " " + self.project.currency if rows else "İmalat seçilmedi")
        self.room_cost.setToolTip("Mahal tutarı; KDV ve proje ek gideri hariç. Tekrar adedi hesaba dahildir.")
        self.confirm.setText("Sınır onaylandı" if r.confirmed else "Sınırı onayla")
        for a in r.finishes:
            self.assigned.addItem(a.kind + " · " + a.material["name"])
        if r.finishes:
            self.assigned.setCurrentRow(min(max(0, selected), len(r.finishes) - 1))
        self.assigned.blockSignals(False)

    def refresh_materials(self, reset=False):
        previous = self.material.currentData()
        self.material.blockSignals(True)
        self.material.clear()
        unit = KINDS[self.kind.currentText()][1]
        for m in self.lib.list():
            if m.unit == unit:
                self.material.addItem(f"{m.name} · {fmt(m.price)} {self.project.currency}/{unit}", m.id)
        target = {"Tavan": "Tavan boyası"}.get(self.kind.currentText(), self.kind.currentText())
        for i in range(self.material.count()):
            if self.material.itemText(i).startswith(target + " ·"):
                self.material.setCurrentIndex(i)
                break
        if not reset and previous is not None and self.material.findData(previous) >= 0:
            self.material.setCurrentIndex(self.material.findData(previous))
        self.material.blockSignals(False)
        self.material_details()
        self.draw_plan()
        self.update_controls()

    def complete_missing(self):
        p = self.project
        if not p.pages:
            return self.upload()
        missing_scale = next((i for i, pg in enumerate(p.pages) if pg.factor is None or not pg.scale_confirmed), None)
        if missing_scale is not None:
            self.page.setCurrentIndex(missing_scale)
            return self.scale_check()
        needed = {}
        wall_rooms = [r for r in p.rooms if any(a.kind in ["Duvar boyası", "Duvar seramiği"] for a in r.finishes)]
        if p.height is None and any(r.height is None for r in wall_rooms):
            needed["height"] = ("Standart duvar yüksekliği (cm)", 280)
        for r in wall_rooms:
            for op in p.pages[r.page].openings:
                if op.id not in r.opening_ids:
                    continue
                if op.height is None:
                    key = "door_height" if op.kind == "Kapı" else "window_height"
                    if getattr(p, key) is None:
                        needed[key] = (
                            "Standart " + op.kind.lower() + " yüksekliği (cm)",
                            210 if op.kind == "Kapı" else 150,
                        )
                if (
                    op.kind == "Pencere"
                    and op.sill is None
                    and p.window_sill is None
                    and r.tile_height is not None
                    and any(a.kind == "Duvar seramiği" for a in r.finishes)
                ):
                    needed["window_sill"] = ("Standart pencere parapeti (cm)", 90)
        if needed:
            inputs = {key: spin(value, 3000, 1) for key, (label, value) in needed.items()}
            note = QLabel(
                "Bu ortak değerler yalnız bilgisi eksik olan elemanlarda kullanılır. Önerilen değerleri projenize göre doğrulayın."
            )
            note.setWordWrap(True)
            d = form_dialog(
                self,
                f"Metraj için {len(needed)} eksik bilgi",
                [("", note)] + [(needed[key][0], widget) for key, widget in inputs.items()],
            )
            if not accepted(d):
                return
            for key, widget in inputs.items():
                setattr(p, key, widget.value() / 100 if widget.value() > 0 or key == "window_sill" else None)
            self.changed()
        unresolved = issues(p)
        QMessageBox.information(
            self,
            "Proje kontrolü",
            (
                "\n".join(unresolved[:12])
                + ("\n… Diğer kontroller raporda listelenir." if len(unresolved) > 12 else "")
                if unresolved
                else "Kontroller tamamlandı. Rapor alabilirsiniz."
            ),
        )

    def materials(self):
        MaterialDialog(self, self.lib).exec()
        self.refresh_materials()

    def upload(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Plan yükle",
            "",
            "Planlar (*.pdf *.dxf *.dwg *.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp *.gif);;Tüm dosyalar (*)",
        )
        if path:
            self.import_path(path)

    def import_path(self, path):
        base = len(self.project.pages)

        def work(progress):
            pages = import_plan(path, progress)
            rooms = []
            if not pages:
                raise ValueError("Bu dosyada okunabilir plan sayfası bulunamadı.")
            for i, pg in enumerate(pages):
                progress(pg.name + " analiz ediliyor…")
                rooms.extend(analyse(pg, base + i))
            return pages, rooms

        def done(result):
            pages, rooms = result
            self.project.pages.extend(pages)
            self.project.rooms.extend(rooms)
            self.page.blockSignals(True)
            for pg in pages:
                self.page.addItem(pg.name)
            self.page.blockSignals(False)
            self.page.setCurrentIndex(base)
            self.changed()
            self.view.fit()
            if pages[0].factor is not None:
                self.scale_check()
            else:
                self.notice.setText("Ölçek için yalnız bir referans ölçü gerekli. “Ölçeği doğrula” düğmesine basın.")

        self.run_job(work, done)

    def analyse_page(self):
        pg = self.current_page()
        if not pg:
            return self.upload()
        if pg.factor is None:
            return self.scale_check()
        idx = self.page.currentIndex()
        if any(r.page == idx for r in self.project.rooms):
            if (
                QMessageBox.question(
                    self,
                    "Tekrar analiz",
                    "Bu sayfadaki mevcut mahal düzeltmeleri ve malzeme atamaları yerine yeni analiz sonuçları gelecek. Devam edilsin mi?",
                )
                != QMessageBox.StandardButton.Yes
            ):
                return
        snapshot = copy.deepcopy(pg)

        def done(rooms):
            self.project.pages[idx] = snapshot
            self.project.rooms = [r for r in self.project.rooms if r.page != idx] + rooms
            self.current = None
            self.changed()

        self.run_job(lambda progress: analyse(snapshot, idx), done)

    def scale_check(self):
        pg = self.current_page()
        if not pg:
            return
        if pg.factor is not None:
            msg = QMessageBox(self)
            msg.setWindowTitle("Ölçek kontrolü")
            msg.setText(pg.scale_source + f"\n1 çizim birimi = {pg.factor:g} m\nBu ölçek doğru mu?")
            yes = msg.addButton("Doğru", QMessageBox.ButtonRole.AcceptRole)
            ref = msg.addButton("Referansla düzelt", QMessageBox.ButtonRole.ActionRole)
            msg.addButton("Vazgeç", QMessageBox.ButtonRole.RejectRole)
            msg.exec()
            if msg.clickedButton() == yes:
                pg.scale_confirmed = True
                self.changed()
                return
            if msg.clickedButton() != ref:
                return
        self.action_mode = "calibrate"
        self.view.set_mode("calibrate")
        self.notice.setText(
            "Gerçek uzunluğunu bildiğiniz bir duvarın iki ucuna tıklayın. Yalnızca bu ölçüyü soracağız."
        )

    def line_selected(self, pts):
        pg = self.current_page()
        if pg is None or len(pts) != 2:
            return
        length = math.dist(*pts)
        if length < 1e-8:
            return
        if self.action_mode == "calibrate":
            value, ok = QInputDialog.getDouble(
                self, "Tek referans ölçü", "Seçtiğiniz uzunluk kaç cm?", 400, 0.1, 1000000, 2
            )
            if ok:
                pg.factor = value / 100 / length
                pg.scale_source = "Kullanıcının tek referans ölçüsü"
                pg.scale_confirmed = True
                for opening in pg.openings:
                    if opening.measured_units is not None:
                        opening.width = opening.measured_units * pg.factor
                for r in self.project.rooms:
                    if r.page == self.page.currentIndex():
                        r.confirmed = False
                        associate_openings(self.project, r)
                self.changed()
                if not any(r.page == self.page.currentIndex() for r in self.project.rooms):
                    self.analyse_page()
        elif self.action_mode in ["door", "window"]:
            if not pg.factor:
                return self.scale_check()
            kind = "Kapı" if self.action_mode == "door" else "Pencere"
            op = Opening(
                kind=kind,
                point=[sum(p[0] for p in pts) / 2, sum(p[1] for p in pts) / 2],
                width=length * pg.factor,
                measured_units=length,
                confirmed=True,
                score=1.0,
            )
            pg.openings.append(op)
            for r in self.project.rooms:
                if r.page == self.page.currentIndex() and min(
                    segment_distance(op.point, a, b) for a, b in zip(r.polygon, r.polygon[1:] + r.polygon[:1])
                ) * pg.factor <= max(0.25, op.width * 0.6):
                    r.opening_ids.append(op.id)
                    r.openings_reviewed = False
            self.changed()

    def draw_room(self):
        if not self.current_page():
            return
        self.action_mode = "room"
        self.replacing = None
        self.view.set_mode("polygon")
        self.notice.setText(
            "Odanın iç sınırındaki köşelere tıklayın. Enter veya çift tıklamayla bitirin; Escape iptal eder."
        )

    def draw_building(self):
        if not self.current_page():
            return
        if not self.current_page().factor:
            return self.scale_check()
        self.action_mode = "building"
        self.replacing = None
        self.view.set_mode("polygon")
        self.notice.setText("Binanın dış sınırındaki köşelere tıklayın. Enter ile bitirin. Oda metrajına eklenmez.")

    def redraw_room(self):
        r = self.get_room()
        if r:
            self.draw_room()
            self.replacing = r.id

    def add_polygon(self, pts):
        if not self.current_page():
            return
        if not simple_polygon(pts):
            QMessageBox.warning(self, "Sınırı düzeltin", "Sınır kapalı olmalı ve kendi üzerine kesişmemeli.")
            return
        if self.action_mode == "building":
            pg = self.current_page()
            if not pg.factor:
                return self.scale_check()
            repeat, ok = QInputDialog.getInt(self, "Bina alanı", "Bu alanı kullanan aynı kat adedi:", 1, 1, 200)
            if ok:
                self.project.building_polygons = [
                    x for x in self.project.building_polygons if x["page"] != self.page.currentIndex()
                ] + [dict(page=self.page.currentIndex(), polygon=pts, repeat=repeat)]
                self.project.building_area = sum(
                    area(x["polygon"]) * self.project.pages[x["page"]].factor ** 2 * x["repeat"]
                    for x in self.project.building_polygons
                )
                self.changed()
            return
        if self.replacing:
            r = next(
                (
                    item
                    for item in self.project.rooms
                    if item.id == self.replacing and item.page == self.page.currentIndex()
                ),
                None,
            )
            if r is None:
                return self.cancel_drawing()
            r.polygon = pts
            r.holes = []
            r.confirmed = False
            r.openings_reviewed = False
            r.method = "Kullanıcı sınır düzeltmesi"
            self.replacing = None
        else:
            name, ok = QInputDialog.getText(self, "Mahal adı", "Odanın adı:")
            if not ok:
                return
            r = Room(
                name=name or "Yeni mahal",
                floor=self.current_page().name,
                page=self.page.currentIndex(),
                polygon=pts,
                score=1.0,
                method="Kullanıcının çizdiği poligon",
            )
            self.project.rooms.append(r)
        associate_openings(self.project, r)
        self.current = r.id
        self.changed()

    def indent(self):
        r = self.get_room()
        pg = self.current_page()
        if not pg or not pg.factor:
            return
        building = next((x for x in self.project.building_polygons if x["page"] == self.page.currentIndex()), None)
        if building:
            options = ["Seçili oda", "Bina sınırı"] if r else ["Bina sınırı"]
            target, ok = QInputDialog.getItem(self, "Girinti / çıkıntı", "Düzenlenecek sınır:", options, 0, False)
            if not ok:
                return
            if target == "Bina sınırı":
                r = None
        if r is None and building is None:
            return
        polygon = r.polygon if r else building["polygon"]
        edge = QComboBox()
        for i, (a, b) in enumerate(zip(polygon, polygon[1:] + polygon[:1])):
            edge.addItem(f"{i+1}. kenar · {fmt(math.dist(a,b)*pg.factor)} m")
        typ = QComboBox()
        typ.addItems(["Girinti (alan çıkar)", "Çıkıntı (alan ekle)"])
        offset = spin()
        width = spin(1)
        depth = spin(0.5)
        d = form_dialog(
            self,
            "Girinti / Çıkıntı Ekle",
            [
                ("Tür", typ),
                ("Kenar (çizim sırası)", edge),
                ("Kenar başlangıcından mesafe (m)", offset),
                ("Kenar boyunca genişlik (m)", width),
                ("Dik derinlik (m)", depth),
            ],
        )
        if accepted(d):

            def work():
                updated = rectangle_change(
                    polygon,
                    edge.currentIndex(),
                    offset.value() / pg.factor,
                    width.value() / pg.factor,
                    depth.value() / pg.factor,
                    typ.currentIndex() == 0,
                )
                if r:
                    r.polygon = updated
                    r.confirmed = False
                    associate_openings(self.project, r)
                else:
                    building["polygon"] = updated
                    self.project.building_area = sum(
                        area(x["polygon"]) * self.project.pages[x["page"]].factor ** 2 * x["repeat"]
                        for x in self.project.building_polygons
                    )
                self.project.audit.append({"action": "girinti_cikinti", "room": r.id if r else "bina"})
                self.changed()

            self.guard(work)

    def mark_opening(self, mode):
        if not self.current_page():
            return
        if not self.current_page().factor:
            return self.scale_check()
        self.action_mode = mode
        self.view.set_mode(mode)
        self.notice.setText(
            "Açıklığın iki kenarına tıklayın. Genişlik plandan ölçülecek; yükseklik proje varsayılanından alınacak."
        )

    def approve_room(self):
        r = self.get_room()
        if r:
            r.confirmed = True
            self.changed()

    def approve_all(self):
        if not self.visible:
            return
        if (
            QMessageBox.question(
                self, "Görsel kontrol", "Bu sayfadaki bütün renkli mahal sınırlarını planda kontrol ettiniz mi?"
            )
            == QMessageBox.StandardButton.Yes
        ):
            for r in self.project.rooms:
                if r.id in self.visible:
                    r.confirmed = True
            self.changed()

    def openings(self):
        r = self.get_room()
        pg = self.current_page()
        if not r:
            return
        data = [o for o in pg.openings if o.id in r.opening_ids]
        deleted_ids = set()
        d = QDialog(self)
        d.setWindowTitle(r.name + " — Kapı / pencere yönetimi")
        d.resize(650, 420)
        v = QVBoxLayout(d)
        label = QLabel(
            "Eksik kapı/pencereyi Düzelt sekmesinden planda iki tıkla işaretleyin. Yükseklik boşsa proje varsayılanı kullanılır. Silinen açıklık, kaydettiğinizde plandan ve bağlı bütün mahallerden kaldırılır."
        )
        label.setWordWrap(True)
        v.addWidget(label)
        t = QTableWidget(len(data), 4)
        t.setObjectName("OpeningTable")
        configure_table(t, ["Tür", "Genişlik (m)", "Yükseklik (m)", "Parapet (m)"])
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for i, o in enumerate(data):
            for j, x in enumerate(
                [o.kind, o.width, "" if o.height is None else o.height, "" if o.sill is None else o.sill]
            ):
                t.setItem(i, j, QTableWidgetItem(str(x)))
        v.addWidget(t)

        def remove():
            row = t.currentRow()
            if row >= 0:
                deleted_ids.add(data.pop(row).id)
                t.removeRow(row)

        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        if data:
            t.setCurrentCell(0, 0)
        v.addWidget(button("Seçili kapı / pencereyi sil", remove, name="OpeningDelete"))
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.button(QDialogButtonBox.StandardButton.Ok).setText("Değişiklikleri kaydet")
        box.accepted.connect(d.accept)
        box.rejected.connect(d.reject)
        v.addWidget(box)
        size_dialog(d, 680, 510)
        if accepted(d):

            def commit():
                staged = []
                for i, o in enumerate(data):
                    clone = copy.deepcopy(o)
                    vals = [t.item(i, j).text().strip() for j in range(4)]
                    clone.kind = vals[0]
                    clone.width = parse_number(vals[1])
                    clone.height = parse_number(vals[2]) if vals[2] else None
                    clone.sill = parse_number(vals[3]) if vals[3] else None
                    if (
                        clone.kind not in ["Kapı", "Pencere"]
                        or clone.width <= 0
                        or any(
                            x is not None and (not math.isfinite(x) or x < 0)
                            for x in [clone.width, clone.height, clone.sill]
                        )
                    ):
                        raise ValueError("Açıklık ölçülerini kontrol edin.")
                    if abs(clone.width - o.width) > 1e-9:
                        clone.measured_units = None
                    clone.confirmed = True
                    staged.append(clone)
                update_openings_for_room(self.project, r, staged, deleted_ids=deleted_ids)
                self.changed()

            self.guard(commit)

    def show_calculation(self):
        r = self.get_room()
        if not r:
            return
        m = measure(self.project, r)
        text = "\n".join(
            f"{label}: {fmt(m[key])} {unit}"
            for label, key, unit in [
                ("Zemin", "area", "m²"),
                ("Gerçek çevre", "perimeter", "m"),
                ("Brüt duvar", "gross", "m²"),
                ("Kapı/pencere düşümü", "openings", "m²"),
                ("Net duvar", "wall", "m²"),
                ("Duvar seramiği", "tile", "m²"),
                ("Boya", "paint", "m²"),
                ("Süpürgelik", "skirt", "m"),
            ]
        )
        QMessageBox.information(
            self, r.name + " — Hesap ayrıntısı", text + "\n\n" + r.method + "\n" + "\n".join(m["issues"])
        )

    def room_settings(self):
        r = self.get_room()
        if not r:
            return
        name = QLineEdit(r.name)
        floor = QLineEdit(r.floor)
        height = spin((r.height or 0) * 100, 3000)
        tile = spin((r.tile_height or 0) * 100, 3000)
        ceiling = spin(r.ceiling_override or 0)
        repeat = QSpinBox()
        repeat.setRange(1, 10000)
        repeat.setValue(r.repeat)
        wall = spin(r.extra_wall_deduct)
        skirt = spin(r.extra_skirt_deduct)
        note = QLabel(
            "0 bırakılan yükseklik proje değerini kullanır. Seramik yüksekliği 0 ise tam duvar alınır. Tavan 0 ise zemin alanını kullanır."
        )
        note.setWordWrap(True)
        d = form_dialog(
            self,
            "Yalnız farklı bilgileri düzenleyin",
            [
                ("", note),
                ("Mahal adı", name),
                ("Kat / tip", floor),
                ("Tekrar adedi", repeat),
                ("Özel duvar yüksekliği (cm)", height),
                ("Kısmi duvar seramiği yüksekliği (cm)", tile),
                ("Özel tavan alanı (m²)", ceiling),
                ("Ek boyasız / kaplamasız alan (m²)", wall),
                ("Ek süpürgelik düşümü (m)", skirt),
            ],
        )
        if accepted(d):
            r.name = name.text().strip() or r.name
            r.floor = floor.text().strip()
            r.height = height.value() / 100 or None
            r.tile_height = tile.value() / 100 or None
            r.ceiling_override = ceiling.value() or None
            r.repeat = repeat.value()
            r.extra_wall_deduct = wall.value()
            r.extra_skirt_deduct = skirt.value()
            self.changed()

    def assign(self):
        r = self.get_room()
        if not r:
            return
        kind = self.kind.currentText()
        mid = self.material.currentData()
        m = next((x for x in self.lib.list() if x.id == mid), None)
        if not m:
            return
        if kind in ["Duvar boyası", "Duvar seramiği"] and self.project.height is None and r.height is None:
            h, ok = QInputDialog.getDouble(self, "Tek eksik bilgi", "Standart duvar yüksekliği (cm):", 280, 1, 2000, 1)
            if not ok:
                return
            self.project.height = h / 100
        r.finishes = [
            a
            for a in r.finishes
            if a.kind != kind and not (kind in ["Parke", "Zemin seramiği"] and a.kind in ["Parke", "Zemin seramiği"])
        ] + [Assignment(kind, asdict(m))]
        self.changed()

    def remove_assignment(self):
        r = self.get_room()
        i = self.assigned.currentRow()
        if r and i >= 0:
            r.finishes.pop(i)
            self.changed()

    def delete_room(self):
        r = self.get_room()
        if (
            r
            and QMessageBox.question(self, "Mahali kaldır", r.name + " ve imalat atamaları kaldırılsın mı?")
            == QMessageBox.StandardButton.Yes
        ):
            self.project.rooms.remove(r)
            self.current = None
            self.changed()

    def settings(self):
        p = self.project
        name = QLineEdit(p.name)
        firm = QLineEdit(p.firm)
        h = spin((p.height or 0) * 100, 3000, 1)
        dh = spin((p.door_height or 0) * 100, 1000, 1)
        wh = spin((p.window_height or 0) * 100, 2000, 1)
        sill = spin((p.window_sill or 0) * 100, 1000, 1)
        vat = spin(p.vat, 100)
        cont = spin(p.contingency, 100)
        saved = QCheckBox("Bu varsayılanları sonraki projelerde kullan")
        area_input = spin(p.building_area or 0)
        currency = QComboBox()
        currency.addItems(["TL", "EUR", "USD"])
        currency.setCurrentText(p.currency)
        note = QLabel(
            "Yüksekliklerde 0 = bilinmiyor. Bilgi çizimde yoksa yalnız bir kez girin. Standart tavan zemine eşittir."
        )
        note.setWordWrap(True)
        sill.setRange(-1, 1000)
        sill.setSpecialValueText("Bilinmiyor")
        sill.setValue(-1 if p.window_sill is None else p.window_sill * 100)
        if p.building_polygons:
            area_input.setEnabled(False)
            area_input.setToolTip("Çizimdeki bina sınırından otomatik hesaplanır.")
        d = form_dialog(
            self,
            "Proje ve ortak varsayılanlar",
            [
                ("", note),
                ("Proje", name),
                ("Hazırlayan", firm),
                ("Duvar yüksekliği (cm)", h),
                ("Standart kapı yüksekliği (cm)", dh),
                ("Standart pencere yüksekliği (cm)", wh),
                ("Pencere parapeti (cm)", sill),
                ("Toplam inşaat alanı (m², isteğe bağlı)", area_input),
                ("Ek gider %", cont),
                ("KDV %", vat),
                ("Para birimi", currency),
                ("", saved),
            ],
        )
        if accepted(d):
            p.name = name.text().strip() or "Yeni proje"
            p.firm = firm.text()
            p.height = h.value() / 100 or None
            p.door_height = dh.value() / 100 or None
            p.window_height = wh.value() / 100 or None
            p.window_sill = sill.value() / 100 if sill.value() >= 0 else None
            p.vat = vat.value()
            p.contingency = cont.value()
            p.building_area = area_input.value() or None
            p.currency = currency.currentText()
            if saved.isChecked():
                self.lib.setting(
                    "defaults",
                    {
                        k: getattr(p, k)
                        for k in [
                            "height",
                            "door_height",
                            "window_height",
                            "window_sill",
                            "vat",
                            "contingency",
                            "currency",
                        ]
                    },
                )
            self.changed()
            self.refresh_materials()

    def extra(self):
        d = CostItemsDialog(self, self.project.extras)
        if accepted(d):
            self.project.extras = d.value
            self.changed()

    def symbol_mode(self):
        pg = self.current_page()
        if not pg:
            return
        if pg.source_kind == "DXF" and pg.symbols:
            signatures = sorted(set(s["signature"] for s in pg.symbols))
            sig, ok = QInputDialog.getItem(
                self, "Tekrarlanan CAD blokları", "Bir sembol tipi seçin:", signatures, 0, False
            )
            if not ok:
                return
            matches = [s for s in pg.symbols if s["signature"] == sig]
            types = ["Kapı", "Pencere", "Diğer"]
            known = self.lib.symbol(sig)
            kind, ok = QInputDialog.getItem(
                self,
                "Sembol türü",
                f"{len(matches)} aynı blok bulundu. Tipi nedir?",
                types,
                types.index(known) if known in types else 0,
                False,
            )
            if ok:
                self.lib.learn(sig, kind)
                radius = max(pg.width, pg.height) / 220
                pen = QPen(QColor("#D88165"), 2)
                pen.setCosmetic(True)
                for match in matches:
                    self.view.scene().addEllipse(
                        match["point"][0] - radius, match["point"][1] - radius, radius * 2, radius * 2, pen
                    ).setZValue(25)
                QMessageBox.information(
                    self,
                    "Eşleşme kaydedildi",
                    f"{len(matches)} adet {kind.lower()} planda işaretlendi. Bu eşleşme kaydedildi. Açıklık düşümü için ölçüsünü onaylamanız gerekir.",
                )
            return
        if not pg.image:
            return QMessageBox.information(
                self, "Sembol seçimi", "Bu çizimde aranabilir blok veya plan görseli bulunamadı."
            )
        self.action_mode = "symbol"
        self.view.set_mode("symbol")
        self.notice.setText("Aranacak sembolün etrafındaki kutunun karşılıklı iki köşesine tıklayın.")

    def symbol_rect(self, points):
        pg = self.current_page()
        a, b = points
        rect = [min(a[0], b[0]), min(a[1], b[1]), abs(a[0] - b[0]), abs(a[1] - b[1])]

        def done(matches):
            radius = max(pg.width, pg.height) / 250
            for m in matches:
                self.view.scene().addEllipse(
                    m["point"][0] - radius, m["point"][1] - radius, 2 * radius, 2 * radius, QPen(QColor("#E48E22"), 1)
                )
            QMessageBox.information(
                self,
                "Sembol adayları",
                f"{len(matches)} benzer sembol adayı turuncu işaretlendi. Bu sayım otomatik metraj düşümü değildir; adayları kontrol edin. Bu sürümde arama aynı yön ve ölçekteki semboller içindir.",
            )

        self.run_job(lambda _: similar_symbols(pg, rect), done)

    def report(self):
        if not self.project.pages:
            return
        path = ROOT / "preview.pdf"
        snapshot = copy.deepcopy(self.project)
        self.run_job(lambda _: pdf_report(path, snapshot), lambda _: Preview(self, str(path)).exec())

    def excel(self):
        if not self.project.pages:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Excel raporu", "Metraj_Maliyet.xlsx", "Excel (*.xlsx)")
        if path:
            if not path.lower().endswith(".xlsx"):
                path += ".xlsx"
            self.guard(lambda: xlsx_report(path, self.project))

    def save(self, saveas=False):
        if saveas or not self.path:
            path, _ = QFileDialog.getSaveFileName(
                self, "Projeyi kaydet", "Proje.metraj", "TallyBeam projesi (*.metraj)"
            )
            if not path:
                return False
            if not path.lower().endswith(".metraj"):
                path += ".metraj"
        else:
            path = self.path
        try:
            save_project(path, self.project)
            self.path = path
            self.dirty = False
            self.statusBar().showMessage("Proje kaydedildi: " + path)
            return True
        except Exception as e:
            QMessageBox.warning(self, "Kaydedilemedi", str(e))
            return False

    def may_discard(self):
        if not self.dirty:
            return True
        ans = QMessageBox.question(
            self,
            "Kaydedilmemiş değişiklikler",
            "Önce mevcut proje kaydedilsin mi?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
        )
        return self.save() if ans == QMessageBox.StandardButton.Save else ans == QMessageBox.StandardButton.Discard

    def new(self):
        if not self.may_discard():
            return
        self.cancel_drawing()
        self.project = self.default_project()
        self.path = None
        self.dirty = False
        self.current = None
        self.page.blockSignals(True)
        self.page.clear()
        self.page.blockSignals(False)
        self.room_search.clear()
        self.refresh_materials()
        self.refresh()

    def open(self):
        if not self.may_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Projeyi aç", "", "TallyBeam projesi (*.metraj)")
        if not path:
            return

        def work():
            p = load_project(path)
            self.cancel_drawing()
            self.project = p
            self.path = path
            self.current = None
            self.room_search.blockSignals(True)
            self.room_search.clear()
            self.room_search.blockSignals(False)
            self.page.blockSignals(True)
            self.page.clear()
            self.page.addItems([pg.name for pg in p.pages])
            self.page.blockSignals(False)
            self.page.setCurrentIndex(0)
            self.dirty = False
            self.refresh_materials()
            self.refresh(True)

        self.guard(work)

    def example(self):
        path = Path(__file__).parent / "examples" / "Ornek_L_Plan.dxf"
        if path.exists():
            self.import_path(str(path))

    def closeEvent(self, event):
        if self.busy:
            QMessageBox.information(self, "İşlem sürüyor", "Analiz veya rapor işleminin tamamlanmasını bekleyin.")
            event.ignore()
            return
        if self.may_discard():
            event.accept()
        else:
            event.ignore()


def main(trace=None):
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TallyBeam.Desktop")
        except (AttributeError, OSError):
            pass
    from building_ui import Window as BuildingWindow
    import threading

    # Abandoned preview/source copies from earlier sessions; never blocks startup.
    threading.Thread(target=lambda: clean_cache(), name="cache-cleanup", daemon=True).start()
    app = QApplication(sys.argv)
    configure_application(app)
    w = BuildingWindow()
    w.show()

    def exception(kind, value, tb):
        (ROOT / "last_error.txt").write_text("".join(traceback.format_exception(kind, value, tb)), encoding="utf-8")
        QMessageBox.critical(
            w, "İşlem tamamlanamadı", str(value) + "\nMevcut projeyi kaydedip işlemi tekrar deneyebilirsiniz."
        )

    sys.excepthook = exception
    if trace:

        def open_trace():
            p = load_project(trace["path"])
            w.project = p
            w.path = trace["path"]
            w.dirty = False
            w.current = None
            w.page.blockSignals(True)
            w.page.clear()
            w.page.addItems([pg.name for pg in p.pages])
            w.page.blockSignals(False)
            w.refresh_materials()
            w.refresh(True)
            if trace["kind"] == "room":
                w.focus_room(trace["id"])
            else:
                w.navigate(3)
                for i in range(w.elements_table.rowCount()):
                    if w.elements_table.item(i, 0).data(Qt.ItemDataRole.UserRole) == trace["id"]:
                        w.elements_table.selectRow(i)
                        w.show_element()
                        return
                raise ValueError("Rapordaki eleman bu proje sürümünde bulunamadı.")

        QTimer.singleShot(0, lambda: w.guard(open_trace))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
