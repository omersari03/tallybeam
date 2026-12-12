"""V2 native desktop shell. Separate pages; geometry review never hidden in totals."""

from __future__ import annotations
from pathlib import Path
import copy, math
from datetime import date
from PySide6.QtCore import Qt, QTimer, QPointF
from PySide6.QtGui import QPixmap, QPen, QColor, QPolygonF, QAction, QActionGroup, QKeySequence, QPalette
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QListWidget,
    QStackedWidget,
    QFrame,
    QComboBox,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QAbstractItemView,
    QHeaderView,
    QDialog,
    QFileDialog,
    QMessageBox,
    QCheckBox,
    QTextEdit,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
)
from app import Window as PlanWindow, PlanView
from cad_ui import CadReviewMixin
from domain import ROOT, parse_number
from themes import THEMES, apply_theme
from PySide6.QtWidgets import QApplication
from reports import fmt
from ui_widgets import (
    label,
    button,
    scroll_panel,
    form_dialog,
    accepted,
    size_dialog,
    dialog_buttons,
    MetricCard,
    ASSETS,
)
from dialogs import Preview
import building as b
import building_io as bio

PAGES = (
    "Genel bakış",
    "Projeler",
    "Mimari metraj",
    "Yapı metrajı",
    "Birim fiyatlar",
    "Maliyet",
    "Raporlar",
    "Analiz kontrolü",
)
DISCIPLINES = (
    "Mimari",
    "Statik / temel",
    "Çelik / hafif çelik",
    "Çatı / cephe",
    "Elektrik",
    "Mekanik",
    "Metraj cetveli",
)


def table(headings, name):
    t = QTableWidget(0, len(headings))
    t.setObjectName(name)
    t.setHorizontalHeaderLabels(headings)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setAlternatingRowColors(True)
    t.verticalHeader().hide()
    t.verticalHeader().setDefaultSectionSize(42)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    t.horizontalHeader().setStretchLastSection(True)
    t.horizontalHeader().setMinimumSectionSize(65)
    t.setMinimumHeight(160)
    return t


def set_rows(t, rows):
    previous = (
        t.item(t.currentRow(), 0).data(Qt.ItemDataRole.UserRole)
        if t.currentRow() >= 0 and t.item(t.currentRow(), 0)
        else None
    )
    t.blockSignals(True)
    t.setRowCount(len(rows))
    selected = -1
    for i, (identity, values) in enumerate(rows):
        for col, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            item.setToolTip(str(value))
            t.setItem(i, col, item)
        t.item(i, 0).setData(Qt.ItemDataRole.UserRole, identity)
        if identity == previous:
            selected = i
    if rows:
        t.selectRow(selected if selected >= 0 else 0)
    t.blockSignals(False)


def choice(items, current=None):
    w = QComboBox()
    w.addItems(list(items))
    w.setMinimumHeight(38)
    if current is not None:
        w.setCurrentText(str(current))
    return w


def number_input(value=None, placeholder="Bilinmiyor"):
    w = QLineEdit("" if value is None else str(value).replace(".", ","))
    w.setPlaceholderText(placeholder)
    return w


class SourceView(QDialog):
    def __init__(self, parent, document, element=None, calibration=False):
        super().__init__(parent)
        self.setWindowTitle("Çizimde metraj kontrolü")
        layout = QVBoxLayout(self)
        layout.addWidget(label(document["name"], "SectionTitle", True))
        layout.addWidget(
            label(
                (
                    "Referans için bildiğiniz bir uzunluğun iki ucuna tıklayın."
                    if calibration
                    else "Gri: kaynak çizim  ·  Mor: seçilen metraj. Tekerlekle yakınlaşabilirsiniz."
                ),
                "Muted",
                True,
            )
        )
        self.scene = QGraphicsScene(self)
        self.view = PlanView()
        self.view.setScene(self.scene)
        layout.addWidget(self.view, 1)
        self.reference_units = None
        cad = document.get("cad") or {}
        f = (element or {}).get("source", {}).get("factor") or cad.get("factor") or 1.0
        for item in cad.get("items", [])[:15000]:
            points = [QPointF(x * f, y * f) for x, y in item["points"]]
            pen = QPen(QColor("#BAC2D3"))
            pen.setCosmetic(True)
            if len(points) > 2 and item["mode"] == "area":
                self.scene.addPolygon(QPolygonF(points), pen)
            else:
                for a, c in zip(points, points[1:]):
                    self.scene.addLine(a.x(), a.y(), c.x(), c.y(), pen)
        if element:
            points = [QPointF(*p) for p in element.get("source", {}).get("geometry", [])]
            pen = QPen(QColor("#7962CB"), 3)
            pen.setCosmetic(True)
            if len(points) > 2 and b.SPECS[element["kind"]].geometry == "area":
                self.scene.addPolygon(QPolygonF(points), pen)
            elif len(points) > 1:
                for a, c in zip(points, points[1:]):
                    self.scene.addLine(a.x(), a.y(), c.x(), c.y(), pen)
            elif points:
                self.scene.addEllipse(points[0].x() - 0.1, points[0].y() - 0.1, 0.2, 0.2, pen)
        if calibration:
            self.view.set_mode("calibrate")

            def selected(points):
                self.reference_units = math.dist(points[0], points[1]) / f
                if self.reference_units > 0:
                    self.accept()

            self.view.line_done.connect(selected)
        row = QHBoxLayout()
        row.addWidget(button("Sığdır", self.fit))
        row.addWidget(button("Kapat", self.accept))
        layout.addLayout(row)
        size_dialog(self, 1100, 750)
        QTimer.singleShot(0, self.fit)

    def fit(self):
        bounds = self.scene.itemsBoundingRect()
        if not bounds.isEmpty():
            self.view.fitInView(bounds.adjusted(-0.3, -0.3, 0.3, 0.3), Qt.AspectRatioMode.KeepAspectRatio)


class Window(CadReviewMixin, PlanWindow):
    def __init__(self, library=None):
        self.v2_ready = False
        super().__init__(library)
        self.theme = apply_theme(QApplication.instance(), self.lib.setting("theme") or "light")
        self.sync_theme_actions()
        self.build_shell()
        self.v2_ready = True
        self.refresh_v2()
        self.navigate(0)
        self.setMinimumSize(820, 480)
        self.adjust_navigation()

    def about(self):
        QMessageBox.information(
            self,
            "TallyBeam hakkında",
            "Betonarme, çelik ve hafif çelik için proje / metraj / fiyat / maliyet / rapor ekranları.\n\nDXF katman eşlemesi, PDF donatı cetveli ve CSV aktarımı. DWG için kurulu ODA dönüştürücüsü gerekir. Genel amaçlı, bütün planları tanıyan bir AI veya statik tasarım programı değildir.\n\nMiktarlar kaynak ve kullanıcı onayıyla maliyete alınır. Güncel fiyatlar kendi teklif / cetvellerinizden alınmalıdır.",
        )

    def update_controls(self):
        super().update_controls()
        if self.v2_ready and "Excel" in self.menu_actions:
            self.menu_actions["Excel"].setEnabled(
                bool(self.project.pages or b.state(self.project)["elements"]) and not self.busy
            )
        if "CadSettings" in self.menu_actions:
            pg = self.current_page()
            self.menu_actions["CadSettings"].setEnabled(bool(pg and pg.analysis) and not self.busy)

    def make_menu(self):
        super().make_menu()
        self.settings_menu = self.menuBar().addMenu("Ayarlar")
        self.settings_menu.setObjectName("SettingsMenu")
        self.theme_menu = self.settings_menu.addMenu("Tema")
        self.theme_menu.setObjectName("ThemeMenu")
        self.theme_group = QActionGroup(self)
        self.theme_group.setExclusive(True)
        self.theme_actions = {}
        for key, theme in THEMES.items():
            action = QAction(theme["label"], self)
            action.setObjectName("Theme_" + key)
            action.setCheckable(True)
            action.triggered.connect(lambda checked=False, name=key: self.guard(lambda: self.set_theme(name)))
            self.theme_group.addAction(action)
            self.theme_menu.addAction(action)
            self.theme_actions[key] = action
            self.menu_actions["Theme_" + key] = action
        self.settings_menu.addSeparator()
        for name, title, method in [
            ("ProgramSettings", "Program ve proje ayarları…", "settings"),
            ("ProjectSettings", "Proje bilgileri ve yapı sistemleri…", "project_options"),
            ("CostSettings", "Maliyet hesap ayarları…", "cost_options"),
            ("CadSettings", "CAD analiz kuralları…", "cad_rules"),
            ("LibrarySettings", "Malzeme kütüphanesi…", "materials"),
        ]:
            action = QAction(title, self)
            action.setObjectName(name)
            action.triggered.connect(lambda checked=False, method=method: self.guard(getattr(self, method)))
            if name == "ProgramSettings":
                action.setShortcut(QKeySequence("Ctrl+,"))
            self.settings_menu.addAction(action)
            self.menu_actions[name] = action
        self.theme_menu.aboutToShow.connect(self.sync_theme_actions)

    def sync_theme_actions(self):
        current = getattr(self, "theme", "light")
        for key, action in self.theme_actions.items():
            action.setChecked(key == current)

    def set_theme(self, name):
        if name not in THEMES:
            raise ValueError("Bilinmeyen görünüm teması.")
        try:
            self.lib.setting("theme", name)
            self.theme = apply_theme(QApplication.instance(), name)
        finally:
            self.sync_theme_actions()
        # Recolour text without replacing the drawing, selection or zoom.
        for item in self.view.scene().items():
            if isinstance(item, QGraphicsSimpleTextItem):
                item.setBrush(QApplication.palette().color(QPalette.ColorRole.Text))
        self.statusBar().showMessage("Tema uygulandı: " + THEMES[name]["label"], 5000)

    def building_example(self):
        if not self.may_discard():
            return
        from domain import load_project

        p = load_project(Path(__file__).parent / "examples" / "V2_Demo_Bina.metraj")
        self.cancel_drawing()
        self.project = p
        self.path = None
        self.dirty = False
        self.current = None
        self.page.blockSignals(True)
        self.page.clear()
        self.page.addItems([pg.name for pg in p.pages])
        self.page.blockSignals(False)
        self.refresh(True)
        self.navigate(0)

    def default_project(self):
        project = super().default_project()
        s = b.state(project)
        s["rates"] = copy.deepcopy(self.lib.setting("building_rates") or {})
        return project

    def refresh(self, fit=False):
        super().refresh(fit)
        if self.v2_ready:
            self.refresh_v2()

    def room_details(self):
        super().room_details()
        if not self.v2_ready:
            return
        room = self.get_room()
        if not room:
            return
        rows = [r for r in b.all_rows(self.project) if r.get("room_id") == room.id]
        if any(r["total"] is None for r in rows):
            self.room_cost.set_value("Kontrol / fiyat bekliyor")
        elif rows:
            self.room_cost.set_value(fmt(sum(r["total"] for r in rows)) + " " + self.project.currency)
        self.room_cost.setToolTip("Onaylı mahal imalatlarının doğrudan maliyeti; proje giderleri Maliyet ekranındadır.")

    def settings(self):
        keys = {
            "height": "Duvar yüksekliği (cm)",
            "door_height": "Kapı yüksekliği (cm)",
            "window_height": "Pencere yüksekliği (cm)",
            "window_sill": "Pencere parapeti (cm)",
        }
        inputs = {
            k: number_input(getattr(self.project, k) * 100 if getattr(self.project, k) is not None else None)
            for k in keys
        }
        saved = QCheckBox("Bu varsayılanları sonraki projelerde kullan")
        theme = choice([v["label"] for v in THEMES.values()], THEMES[self.theme]["label"])
        theme.setObjectName("SettingsTheme")
        for key, widget in inputs.items():
            widget.setObjectName("Settings_" + key)
        dialog = form_dialog(
            self,
            "Program ve proje ayarları",
            [
                ("Görünüm teması", theme),
                (
                    "",
                    label(
                        "Tema tüm programda kullanılır ve sonraki açılışta hatırlanır. Aşağıdaki ölçüler açık projenin varsayılanlarıdır. Boş değer bilinmiyor demektir; mahal istisnalarını mahal içinde düzenleyin.",
                        "Hint",
                        True,
                    ),
                ),
            ]
            + [(keys[k], w) for k, w in inputs.items()]
            + [("", saved)],
        )
        if not accepted(dialog):
            return
        values = {k: b.finite(w.text(), keys[k]) / 100 if w.text().strip() else None for k, w in inputs.items()}
        if any(v == 0 for k, v in values.items() if k != "window_sill"):
            raise ValueError("Yükseklik sıfırdan büyük olmalı; bilinmiyorsa boş bırakın.")
        project_changed = any(getattr(self.project, key) != value for key, value in values.items())
        self.set_theme(list(THEMES)[theme.currentIndex()])
        for key, value in values.items():
            setattr(self.project, key, value)
        if saved.isChecked():
            defaults = self.lib.setting("defaults") or {}
            defaults.update(values)
            self.lib.setting("defaults", defaults)
        if project_changed:
            self.changed()

    def extra(self):
        self.navigate(3)
        element = b.create_element(
            "quantity", name="Ek gider", floor="Proje geneli", system=b.state(self.project)["systems"][0]
        )
        element["group"] = b.OTHER_GROUP
        element["unit"] = "iş"
        self.element_editor(element, True)

    def build_shell(self):
        self.v2_buttons = {}
        architecture = self.takeCentralWidget()
        brand = architecture.findChild(QFrame, "BrandBar")
        if brand:
            brand.hide()
        self.mode.setCurrentIndex(1)
        self.mode.hide()
        self.controls["ExpertEnable"].hide()
        self.navigation.hide()  # user can open the room list on the architecture page
        shell = QWidget()
        self.setCentralWidget(shell)
        outer = QVBoxLayout(shell)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(12)
        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(
            QPixmap(str(ASSETS / "brand.png")).scaled(
                42, 42, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        )
        head.addWidget(logo)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(label("TallyBeam", "BrandTitle"))
        self.project_caption = label("Yeni proje", "Muted")
        titles.addWidget(self.project_caption)
        head.addLayout(titles)
        head.addStretch()
        self.compact_nav = choice(PAGES)
        self.compact_nav.setMaximumWidth(210)
        self.compact_nav.currentIndexChanged.connect(self.navigate)
        head.addWidget(self.compact_nav)
        save_button = button("Kaydet", lambda: self.guard(self.save), name="V2Save")
        save_button.setFixedWidth(110)
        head.addWidget(save_button)
        outer.addLayout(head)
        body = QHBoxLayout()
        body.setSpacing(16)
        outer.addLayout(body, 1)
        self.v2_nav = QListWidget()
        self.v2_nav.setObjectName("V2Navigation")
        self.v2_nav.addItems(PAGES)
        self.v2_nav.setFixedWidth(173)
        self.v2_nav.currentRowChanged.connect(self.navigate)
        body.addWidget(self.v2_nav)
        self.v2_stack = QStackedWidget()
        self.v2_stack.setObjectName("V2Pages")
        body.addWidget(self.v2_stack, 1)
        self.build_overview()
        self.build_documents()
        self.v2_stack.addWidget(architecture)
        self.build_takeoff()
        self.build_prices()
        self.build_cost()
        self.build_reports()
        self.build_cad_review()
        for grid in (self.docs_table, self.elements_table, self.prices_table):
            grid.itemSelectionChanged.connect(self.update_v2_buttons)

    def action(self, text, callback, primary=False):
        control = button(text, callback, primary)
        self.v2_buttons[text] = control
        return control

    def update_v2_buttons(self):
        if not self.v2_ready:
            return
        doc = self.selected_document()
        element = self.selected_element()
        price = self.current_id(self.prices_table)
        requirements = {
            "Kaynağı görüntüle": bool(doc),
            "CAD eşlemesi": bool(doc and doc.get("cad")),
            "Kaynağı kaldır": bool(doc),
            "Düzenle": bool(element),
            "Ortak eksikleri tamamla": bool(element),
            "Metrajı onayla": bool(element and not element.get("excluded")),
            "Hesabı / kaynağı göster": bool(element),
            "Kalemi kaldır": bool(element),
            "Seçilen fiyatı düzenle": bool(price),
        }
        for name, enabled in requirements.items():
            if name in self.v2_buttons:
                self.v2_buttons[name].setEnabled(enabled)

    def page_layout(self, title, subtitle):
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(12)
        layout.addWidget(label(title, "RoomTitle", True))
        layout.addWidget(label(subtitle, "Muted", True))
        self.v2_stack.addWidget(root)
        return root, layout

    def build_overview(self):
        root, layout = self.page_layout(
            "Projenin tamamını birlikte görelim", "Projeleri yükle, bulunan miktarları kontrol et, fiyatları tamamla."
        )
        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 0, 7, 0)
        body.setSpacing(14)
        actions = QGridLayout()
        for i, (title, fn) in enumerate(
            [
                ("1  Projeleri yükle", self.add_documents),
                ("2  Metrajı kontrol et", lambda: self.navigate(3)),
                ("3  Rapor al", lambda: self.navigate(6)),
            ]
        ):
            actions.addWidget(button(title, lambda fn=fn: self.guard(fn), i == 2), 0, i)
        body.addLayout(actions)
        cards = QGridLayout()
        self.v2_cards = []
        for i, (title, color) in enumerate(
            [
                ("Kaynak proje", "#7962CB"),
                ("Metraj kalemi", "#299C8A"),
                ("Bekleyen kalem", "#CD9065"),
                ("Hesaplanan alt toplam", "#658DC8"),
            ]
        ):
            card = MetricCard(title, color)
            cards.addWidget(card, i // 2, i % 2)
            self.v2_cards.append(card)
        body.addLayout(cards)
        self.project_status = label("", "Hint", True)
        body.addWidget(self.project_status)
        body.addWidget(label("Yapı sistemleri ve kapsam", "SectionTitle"))
        body.addWidget(button("Proje / yapı sistemlerini düzenle", lambda: self.guard(self.project_options)))
        body.addWidget(button("Üç katlı DXF örneğini aç", lambda: self.guard(self.cad_example)))
        body.addWidget(button("Örnek binayı aç", lambda: self.guard(self.building_example)))
        self.scope_table = table(["İş grubu", "Kapsam durumu"], "ScopeTable")
        self.scope_table.setColumnWidth(0, 250)
        body.addWidget(self.scope_table)
        body.addWidget(button("Seçilen kapsamı kontrol et", lambda: self.guard(self.review_scope)))
        layout.addWidget(scroll_panel(content, "OverviewScroll"), 1)

    def build_documents(self):
        root, layout = self.page_layout(
            "Proje dosyaları",
            "Mimari, statik, çatı ve tesisat belgeleri aynı proje içinde, ayrı kaynaklar olarak tutulur.",
        )
        actions = QHBoxLayout()
        for name, fn in [
            ("Proje / cetvel yükle", self.add_documents),
            ("Kaynağı görüntüle", self.show_document),
            ("CAD eşlemesi", self.map_document),
            ("Kaynağı kaldır", self.remove_document),
        ]:
            actions.addWidget(self.action(name, lambda fn=fn: self.guard(fn)))
        layout.addLayout(actions)
        secondary = QHBoxLayout()
        secondary.addWidget(button("Kaynak kontrolünü tamamla", lambda: self.guard(self.review_document)))
        secondary.addWidget(button("Cetvel şablonu kaydet", lambda: self.guard(self.export_template)))
        layout.addLayout(secondary)
        self.docs_table = table(["Dosya", "Disiplin", "Kat / bölge", "Analiz durumu"], "DocumentsTable")
        self.docs_table.setColumnWidth(0, 230)
        self.docs_table.setColumnWidth(1, 140)
        layout.addWidget(self.docs_table, 1)
        layout.addWidget(
            label(
                "PDF/DXF önceliklidir. DWG, kurulu ODA dönüştürücüsüyle açılır. Statik PDF içindeki açık başlıklı donatı cetvelleri okunur; bütün taşıyıcı geometriler otomatik tanınmaz.",
                "Hint",
                True,
            )
        )

    def build_takeoff(self):
        root, layout = self.page_layout(
            "Yapı metrajı", "Bulunan geometriler adaydır. Eksik bilgileri tamamla, kaynağı kontrol et, metrajı onayla."
        )
        filterrow = QHBoxLayout()
        self.group_filter = choice(["Tüm iş grupları"] + list(b.GROUPS) + [b.OTHER_GROUP])
        self.group_filter.currentIndexChanged.connect(self.refresh_v2)
        filterrow.addWidget(self.group_filter)
        self.element_search = QLineEdit()
        self.element_search.setPlaceholderText("Kalem veya kat ara…")
        self.element_search.textChanged.connect(self.refresh_v2)
        filterrow.addWidget(self.element_search)
        layout.addLayout(filterrow)
        actions = QGridLayout()
        for i, (name, fn) in enumerate(
            [
                ("Kalem ekle", self.add_element),
                ("Düzenle", self.edit_selected),
                ("Ortak eksikleri tamamla", self.shared_values),
                ("Metrajı onayla", self.approve_selected),
                ("Hesabı / kaynağı göster", self.show_element),
                ("Kalemi kaldır", self.delete_element),
            ]
        ):
            actions.addWidget(self.action(name, lambda fn=fn: self.guard(fn), i == 3), i // 3, i % 3)
        layout.addLayout(actions)
        self.elements_table = table(["İmalat / eleman", "Kat", "Sistem", "Miktar", "Kontrol"], "ElementsTable")
        self.elements_table.setColumnWidth(0, 240)
        self.elements_table.setColumnWidth(3, 150)
        layout.addWidget(self.elements_table, 1)
        self.elements_table.cellDoubleClicked.connect(lambda *_: self.guard(self.show_element))
        layout.addWidget(
            label(
                "Kalınlık, yükseklik veya kg/m gibi ortak bilgiler kat ve imalat türü için bir kez girilir. Kaynak ya da ölçü değişirse önceki onay otomatik geçersiz olur.",
                "Hint",
                True,
            )
        )

    def build_prices(self):
        root, layout = self.page_layout(
            "Malzeme, işçilik ve ekipman",
            "Fiyatları kaynağı ve tarihiyle kaydet. Kayıtlı fiyatlar yeni projelerde yeniden kullanılabilir.",
        )
        actions = QGridLayout()
        for i, (name, fn) in enumerate(
            [
                ("Seçilen fiyatı düzenle", self.edit_price),
                ("CSV fiyat listesi al", self.load_prices),
                ("Kütüphaneye kaydet", self.save_price_library),
                ("Kütüphaneden fiyat getir", self.load_price_library),
            ]
        ):
            actions.addWidget(self.action(name, lambda fn=fn: self.guard(fn), i == 0), i // 2, i % 2)
        layout.addLayout(actions)
        self.prices_table = table(
            ["Kod / ürün", "Birim", "Malzeme", "İşçilik", "Ekipman", "Fire", "Tarih / durum"], "PricesTable"
        )
        self.prices_table.setColumnWidth(0, 240)
        layout.addWidget(self.prices_table, 1)
        self.prices_table.cellDoubleClicked.connect(lambda *_: self.guard(self.edit_price))
        layout.addWidget(
            label(
                "Boş fiyat bilinmiyor demektir. Bedelsiz veya kullanılmayan bileşen için 0 girip onayla. Otomatik piyasa fiyatı bağlantısı yoktur; kaynağını bildiğin güncel teklif/listeleri içe aktar.",
                "Hint",
                True,
            )
        )

    def build_cost(self):
        root, layout = self.page_layout(
            "Yapım maliyeti", "Malzeme + işçilik + ekipman. Fire yalnız malzemeye uygulanır."
        )
        layout.addWidget(button("Genel gider / şantiye / kâr / KDV", lambda: self.guard(self.cost_options), True))
        self.cost_level = choice(["Bina bileşenleri", "Kat bazında", "Mahal / kalem bazında"])
        self.cost_level.currentIndexChanged.connect(self.refresh_v2)
        layout.addWidget(self.cost_level)
        self.cost_table = table(["Maliyet bileşeni", "Tutar"], "CostTable")
        self.cost_table.setColumnWidth(0, 330)
        layout.addWidget(self.cost_table, 1)
        self.cost_note = label("", "Hint", True)
        layout.addWidget(self.cost_note)

    def build_reports(self):
        root, layout = self.page_layout(
            "Metraj ve maliyet raporları",
            "Kat, imalat ve bina toplamları; kaynak, fiyat tarihi ve bekleyen kontrollerle birlikte.",
        )
        actions = QGridLayout()
        for i, (name, fn) in enumerate(
            [
                ("PDF önizle", self.preview_building),
                ("PDF kaydet", lambda: self.export_building("pdf")),
                ("Excel kaydet", lambda: self.export_building("xlsx")),
            ]
        ):
            actions.addWidget(self.action(name, lambda fn=fn: self.guard(fn), i == 0), 0, i)
        layout.addLayout(actions)
        self.report_mode = choice(["Taslak + eksik bilgiler", "Yalnız tüm kontroller tamamlanınca"])
        layout.addWidget(self.report_mode)
        self.report_status = label("", "Hint", True)
        layout.addWidget(self.report_status)
        self.review_list = QListWidget()
        self.review_list.setObjectName("BuildingReviewList")
        layout.addWidget(self.review_list, 1)
        layout.addWidget(button("Kapsam kontrolüne git", lambda: self.navigate(0)))

    def navigate(self, index):
        if not hasattr(self, "v2_stack") or not 0 <= index < len(PAGES):
            return
        self.v2_stack.setCurrentIndex(index)
        for control in (self.v2_nav, self.compact_nav):
            control.blockSignals(True)
            if isinstance(control, QListWidget):
                control.setCurrentRow(index)
            else:
                control.setCurrentIndex(index)
            control.blockSignals(False)
        if self.v2_ready:
            self.refresh_v2()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "v2_nav"):
            self.adjust_navigation()

    def adjust_navigation(self):
        compact = self.width() < 1150
        self.v2_nav.setVisible(not compact)
        self.compact_nav.setVisible(compact)

    def refresh_v2(self, *_):
        if not self.v2_ready:
            return
        s = b.state(self.project)
        rows = b.all_rows(self.project)
        total = b.summary(self.project, rows)
        self.cards[2].caption.setText("Onaylı doğrudan alt toplam")
        self.cards[2].set_value(fmt(total["base"]) + " " + self.project.currency)
        self.cards[3].caption.setText("Onaylı kapsam toplamı")
        self.cards[3].set_value(
            fmt(total["total"]) + " " + self.project.currency if total["total"] is not None else "Kontrol bekliyor"
        )
        self.room_details()
        self.project_caption.setText(self.project.name + "  ·  " + " / ".join(s["systems"]))
        for card, value in zip(
            self.v2_cards,
            [
                len(s["documents"]),
                len(s["elements"]) + len(self.project.rooms),
                total["pending"],
                fmt(total["base"]) + " " + self.project.currency,
            ],
        ):
            card.set_value(str(value))
        self.project_status.setText(
            f"{len(total['issues'])} kontrol bekliyor. Eksikler varken tam bina toplamı gösterilmez."
            if total["issues"]
            else "Seçilen kapsamın kontrolleri tamamlandı. Rapor oluşturabilirsiniz."
        )
        scopes = []
        for group in b.GROUPS:
            entry = s["scope"].get(group, {})
            status = {"review": "Kontrol bekliyor", "complete": "Onaylı", "excluded": "Kapsam dışı"}.get(
                entry.get("status"), "Kontrol bekliyor"
            )
            if entry.get("signature") and entry["signature"] != b.scope_signature(self.project, group):
                status = "Değişti · yeniden kontrol"
            scopes.append((group, [group, status]))
        set_rows(self.scope_table, scopes)
        set_rows(
            self.docs_table, [(d["id"], [d["name"], d["discipline"], d["floor"], d["status"]]) for d in s["documents"]]
        )
        selected_group = self.group_filter.currentText()
        query = self.element_search.text().casefold()
        entries = []
        for e in s["elements"]:
            if selected_group in b.GROUPS + (b.OTHER_GROUP,) and e["group"] != selected_group:
                continue
            if query and query not in (e["name"] + " " + e["floor"]).casefold():
                continue
            try:
                result = b.evaluate(self.project, e)
                quantities = " / ".join(fmt(r["net"]) + " " + r["unit"] for r in result["rows"])
                status = (
                    "Eksik bilgi"
                    if result["issues"]
                    else "Onaylı" if b.is_approved(self.project, e) else "Kontrol bekliyor"
                )
            except (ValueError, KeyError) as error:
                quantities = "Hesaplanamadı"
                status = str(error)
            if e.get("excluded"):
                status = "Kapsam dışı"
            entries.append((e["id"], [e["name"], e["floor"], e["system"], quantities or "Bilinmiyor", status]))
        set_rows(self.elements_table, entries)
        self.required_rates = {r["code"]: (r["kind"], r["unit"]) for r in rows if r["code"]}
        prices = []
        for code, (name, unit) in self.required_rates.items():
            rate = s["rates"].get(code) or b.blank_rate(code, name, unit, self.project.currency)
            problems = b.rate_issues(rate, unit, self.project.currency)
            prices.append(
                (
                    code,
                    [
                        code + " / " + rate["name"],
                        unit,
                        fmt(rate["price"]),
                        fmt(rate["labor"]),
                        fmt(rate["equipment"]),
                        "%" + fmt(rate["waste"]),
                        rate["date"] + (" · Kontrol" if problems else " · Onaylı"),
                    ],
                )
            )
        set_rows(self.prices_table, prices)
        currency = " " + self.project.currency
        values = [
            ("Hesaplanan malzeme (fire dahil)", total["material"]),
            ("Fire farkı (malzemeye dahil)", total["waste"]),
            ("İşçilik", total["labor"]),
            ("Ekipman", total["equipment"]),
            ("Hesaplanan doğrudan alt toplam", total["base"]),
            ("Genel gider", total["general"]),
            ("Şantiye gideri", total["site"]),
            ("Yüklenici kârı", total["profit"]),
            ("KDV", total["tax"]),
            ("ONAYLI KAPSAM TOPLAMI", total["total"]),
        ]
        if self.cost_level.currentIndex():
            values = [
                (
                    (g["floor"] + " / " + g["name"] if self.cost_level.currentIndex() == 2 else g["floor"])
                    + (" · " + str(g["pending"]) + " kalem bekliyor" if g["pending"] else ""),
                    g["total"],
                )
                for g in b.cost_group_rows(rows, self.cost_level.currentIndex() == 2)
            ]
        set_rows(
            self.cost_table,
            [
                (name, [name, fmt(value) + currency if value is not None else "Eksikler tamamlanmalı"])
                for name, value in values
            ],
        )
        self.cost_note.setText(
            "Genel gider doğrudan maliyet üzerinden; kâr (doğrudan + genel + şantiye) üzerinden; KDV kâr dahil tutar üzerinden hesaplanır. "
            + str(total["pending"])
            + " kalem henüz maliyete alınmadı."
        )
        self.report_status.setText(
            "TASLAK · " + str(len(total["issues"])) + " kontrol"
            if total["issues"]
            else "Kullanıcının onayladığı kapsam için rapor hazır"
        )
        self.review_list.clear()
        self.review_list.addItems(total["issues"] or ["Kontrol gereken eksik bilgi kalmadı."])
        self.refresh_cad_review()
        self.update_v2_buttons()

    def current_id(self, t):
        return (
            t.item(t.currentRow(), 0).data(Qt.ItemDataRole.UserRole)
            if t.currentRow() >= 0 and t.item(t.currentRow(), 0)
            else None
        )

    def selected_element(self):
        return next(
            (e for e in b.state(self.project)["elements"] if e["id"] == self.current_id(self.elements_table)), None
        )

    def selected_document(self):
        return next(
            (d for d in b.state(self.project)["documents"] if d["id"] == self.current_id(self.docs_table)), None
        )

    def modified_v2(self):
        self.dirty = True
        self.refresh_v2()
        self.update_controls()

    def project_options(self):
        s = b.state(self.project)
        name = QLineEdit(self.project.name)
        firm = QLineEdit(self.project.firm)
        currency = choice(["TL", "EUR", "USD"], self.project.currency)
        systems = []
        for system in b.SYSTEMS:
            control = QCheckBox(system)
            control.setChecked(system in s["systems"])
            systems.append(control)
        d = form_dialog(
            self,
            "Proje ve yapı sistemleri",
            [("Proje", name), ("Hazırlayan", firm), ("Para birimi", currency)] + [("", w) for w in systems],
        )
        if not accepted(d):
            return
        chosen = [w.text() for w in systems if w.isChecked()]
        if not chosen:
            raise ValueError("En az bir yapı sistemi seçin.")
        if not name.text().strip():
            raise ValueError("Proje adı boş olamaz.")
        if any(e["system"] not in chosen for e in s["elements"]):
            raise ValueError("Mevcut kalemlerin yapı sistemini kaldırmadan önce ilgili kalemleri düzenleyin.")
        self.project.name = name.text().strip()
        self.project.firm = firm.text()
        self.project.currency = currency.currentText()
        s["systems"] = chosen
        self.modified_v2()

    def add_documents(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Projeleri / metraj cetvelini seç",
            "",
            "Projeler (*.pdf *.dxf *.dwg *.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp *.gif *.csv);;Tüm dosyalar (*)",
        )
        if not paths:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Dosyaların kat ve disiplin bilgisi")
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Dosya başına yalnız disiplin ve kat / bölgeyi kontrol et.", "Hint", True))
        grid = QTableWidget(len(paths), 3)
        grid.setHorizontalHeaderLabels(["Dosya", "Disiplin", "Kat / bölge"])
        grid.horizontalHeader().setStretchLastSection(True)
        grid.setColumnWidth(0, 220)
        grid.setColumnWidth(1, 160)
        for i, path in enumerate(paths):
            item = QTableWidgetItem(Path(path).name)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            grid.setItem(i, 0, item)
            combo = choice(DISCIPLINES, "Metraj cetveli" if Path(path).suffix.lower() == ".csv" else "Mimari")
            grid.setCellWidget(i, 1, combo)
            grid.setItem(i, 2, QTableWidgetItem(Path(path).stem))
        layout.addWidget(grid, 1)
        layout.addWidget(dialog_buttons(dialog, "Yükle ve analiz et"))
        size_dialog(dialog, 760, 440)
        if not accepted(dialog):
            return
        specs = [
            (path, grid.cellWidget(i, 1).currentText(), grid.item(i, 2).text().strip()) for i, path in enumerate(paths)
        ]
        if any(not floor for _, _, floor in specs):
            raise ValueError("Her dosya için kat / bölge adı gerekli.")
        snapshot = copy.deepcopy(self.project)
        base = len(snapshot.pages)

        def work(progress):
            from engine import import_plan, analyse, detect_format

            for path, discipline, floor in specs:
                progress(Path(path).name + " okunuyor…")
                document = bio.register_document(snapshot, path, discipline, floor)
                suffix = Path(path).suffix.lower()
                if suffix != ".csv":
                    suffix = "." + detect_format(path)
                if suffix in (".dxf", ".dwg"):
                    document["cad"] = bio.read_cad(path)
                    document["warnings"] = document["cad"]["warnings"]
                    if discipline != "Mimari" and document["cad"]["factor"]:
                        mappings = {layer: bio.suggested_kind(layer) for layer in document["cad"]["layers"]}
                        candidates, skipped = bio.cad_elements(document, mappings, b.state(snapshot)["systems"][0])
                        for e in candidates:
                            e["source"]["scale_pending"] = True
                        bio.append_elements(snapshot, candidates)
                        document["status"] = str(len(candidates)) + " aday · birim / katman kontrolü"
                    else:
                        document["status"] = (
                            "Katman / birim kontrolü gerekli" if discipline != "Mimari" else "Mimari analiz"
                        )
                if suffix == ".csv":
                    elements = bio.import_schedule(path, snapshot, document)
                    bio.append_elements(snapshot, elements)
                    document["status"] = str(len(elements)) + " cetvel kalemi · kontrol gerekli"
                elif discipline == "Mimari":
                    pages = import_plan(path, progress)
                    offset = len(snapshot.pages)
                    for i, pg in enumerate(pages):
                        if not pg.analysis.get("floor_detected"):
                            pg.name = floor + (" / " + str(i + 1) if len(pages) > 1 else "")
                        detected = analyse(pg, offset + i)
                        for room in detected:
                            room.floor = pg.name
                        snapshot.rooms.extend(detected)
                    snapshot.pages.extend(pages)
                    document["status"] = str(len(pages)) + " sayfa · mimari kontrol"
                elif suffix == ".pdf" and discipline == "Statik / temel":
                    elements, warnings = bio.pdf_rebar_schedule(path, snapshot, document)
                    bio.append_elements(snapshot, elements)
                    document["warnings"].extend(warnings)
                    document["status"] = (
                        str(len(elements)) + " donatı cetveli adayı"
                        if elements
                        else "Belge kaydedildi · okunabilir poz cetveli yok"
                    )
                elif suffix not in (".dxf", ".dwg"):
                    document["status"] = "Belge kaydedildi · otomatik yapı metrajı yok"
                b.state(snapshot)["documents"].append(document)
            return snapshot

        def done(project):
            self.project = project
            self.page.blockSignals(True)
            self.page.clear()
            self.page.addItems([pg.name for pg in project.pages])
            self.page.blockSignals(False)
            if project.pages:
                self.page.setCurrentIndex(min(base, len(project.pages) - 1))
            self.dirty = True
            self.refresh(True)
            self.navigate(7 if any(pg.analysis for pg in project.pages) else 1)

        self.run_job(work, done)

    def map_document(self):
        doc = self.selected_document()
        if not doc or not doc.get("cad"):
            raise ValueError("CAD dosyası seçin. PDF için mimari ekranı veya doğrulanmış metraj cetvelini kullanın.")
        cad = doc["cad"]
        dialog = QDialog(self)
        dialog.setWindowTitle("Katmanları imalatla eşleştir")
        layout = QVBoxLayout(dialog)
        note = label(
            "Çizim birimini doğrula. Bir katmanı bir kez eşleştir; bütün uygun geometrilere uygulanır. Önceki adaylar yeniden oluşturulacağı için onayları sıfırlanır.",
            "Hint",
            True,
        )
        layout.addWidget(note)
        units = choice(["Milimetre", "Santimetre", "Metre", "Referansla belirle"])
        factors = [0.001, 0.01, 1.0, None]
        if cad.get("factor") in factors:
            units.setCurrentIndex(factors.index(cad["factor"]))
        else:
            units.setCurrentIndex(3)
        ref_raw = number_input()
        ref_raw.setReadOnly(True)
        ref_actual = number_input(None, "Gerçek mesafe (m)")

        def pick_reference():
            picker = SourceView(self, doc, calibration=True)
            if accepted(picker) and picker.reference_units:
                ref_raw.setText(str(picker.reference_units))
                units.setCurrentIndex(3)
                pick_button.setText("Referans çizgisi seçildi")

        pick_button = button("Referans çizgisini seç", pick_reference)
        unitrow = QHBoxLayout()
        unitrow.addWidget(units)
        unitrow.addWidget(pick_button)
        unitrow.addWidget(ref_actual)
        layout.addLayout(unitrow)
        system = choice(b.state(self.project)["systems"])
        layout.addWidget(system)
        grid = QTableWidget(len(cad["layers"]), 3)
        grid.setHorizontalHeaderLabels(["Katman", "Öğe", "İmalat"])
        grid.horizontalHeader().setStretchLastSection(True)
        grid.setColumnWidth(0, 230)
        existing = {
            e.get("source", {}).get("layer"): e["kind"]
            for e in b.state(self.project)["elements"]
            if e.get("source", {}).get("document_id") == doc["id"]
        }
        keys = [""] + list(b.SPECS)
        for row, (layer, count) in enumerate(cad["layers"].items()):
            grid.setItem(row, 0, QTableWidgetItem(layer))
            grid.setItem(row, 1, QTableWidgetItem(str(count)))
            selection = choice(["Metraja alma"] + [v.name for v in b.SPECS.values()])
            suggestion = existing.get(layer) or bio.suggested_kind(layer)
            if suggestion in keys:
                selection.setCurrentIndex(keys.index(suggestion))
            grid.setCellWidget(row, 2, selection)
        grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(grid, 1)
        layout.addWidget(dialog_buttons(dialog, "Birim / eşlemeyi onayla"))
        size_dialog(dialog, 900, 650)
        if not accepted(dialog):
            return
        factor = factors[units.currentIndex()]
        if factor is None:
            raw = parse_number(ref_raw.text())
            actual = parse_number(ref_actual.text())
            if raw <= 0 or actual <= 0:
                raise ValueError("Referans mesafeleri sıfırdan büyük olmalı.")
            factor = actual / raw
        mappings = {layer: keys[grid.cellWidget(i, 2).currentIndex()] for i, layer in enumerate(cad["layers"])}
        elements, skipped = bio.cad_elements(doc, mappings, system.currentText(), factor)
        snapshot = copy.deepcopy(self.project)
        s = b.state(snapshot)
        s["elements"] = [e for e in s["elements"] if e.get("source", {}).get("document_id") != doc["id"]]
        bio.append_elements(snapshot, elements)
        target = next(d for d in s["documents"] if d["id"] == doc["id"])
        target["cad"]["factor"] = factor
        target["warnings"] = [w for w in target["warnings"] if not w.startswith(("Çizim birimi", "Eşleme kontrolü:"))]
        target["warnings_reviewed"] = False
        target["status"] = f"{len(elements)} aday · {skipped} eşleşmeyen / yinelenen öğe"
        unmapped = sum(not mappings.get(layer) for layer in cad["layers"])
        if skipped or unmapped:
            target["warnings"].append(
                f"Eşleme kontrolü: {unmapped} katman metraj dışında; {skipped} öğe eşleşmedi veya yineleniyordu. Kaynağı kontrol edin."
            )
        self.project = snapshot
        self.modified_v2()
        self.navigate(3)

    def show_document(self):
        doc = self.selected_document()
        if not doc:
            raise ValueError("Bir kaynak dosyası seçin.")
        path = Path(doc["stored_path"])
        if doc.get("cad"):
            SourceView(self, doc).exec()
        elif path.suffix.lower() == ".pdf":
            Preview(self, path).exec()
        elif path.suffix.lower() == ".csv":
            view = QTextEdit()
            view.setReadOnly(True)
            view.setPlainText(path.read_text("utf-8-sig")[:60000])
            form_dialog(self, "Kaynak cetvel", [("", view)]).exec()
        else:
            view = QLabel()
            view.setPixmap(QPixmap(str(path)).scaled(680, 500, Qt.AspectRatioMode.KeepAspectRatio))
            form_dialog(self, "Kaynak görsel", [("", view)]).exec()

    def review_document(self):
        doc = self.selected_document()
        if not doc:
            return
        text = (
            doc["name"]
            + "\n"
            + doc["status"]
            + "\n"
            + "\n".join(doc.get("warnings", [])[:20])
            + "\n\nOkunamayan bilgileri uygun cetvel / kalemlerle tamamlayıp kontrol ettiniz mi?"
        )
        if QMessageBox.question(self, "Kaynak kontrolü", text) == QMessageBox.StandardButton.Yes:
            doc["warnings_reviewed"] = True
            b.record(self.project, "Kaynak kontrolü", doc["name"])
            self.modified_v2()

    def export_template(self):
        names = [
            "Donati_Cetveli.csv",
            "Celik_Profil_Cetveli.csv",
            "Genel_Metraj_Cetveli.csv",
            "Birim_Fiyat_Cetveli.csv",
        ]
        selection = choice(names)
        dialog = form_dialog(self, "Cetvel şablonu", [("Şablon", selection)])
        if not accepted(dialog):
            return
        source = Path(__file__).parent / "examples" / selection.currentText()
        destination, _ = QFileDialog.getSaveFileName(self, "Şablonu kaydet", source.name, "CSV (*.csv)")
        if destination:
            if not destination.lower().endswith(".csv"):
                destination += ".csv"
            Path(destination).write_bytes(source.read_bytes())
            QMessageBox.information(
                self,
                "Şablon kaydedildi",
                "Excel ile açıp kaynak cetvelinizi bu sütunlarla CSV olarak kaydedebilirsiniz. Örnek satırlar temsilidir.",
            )

    def remove_document(self):
        doc = self.selected_document()
        if not doc:
            return
        if any(e.get("source", {}).get("document_id") == doc["id"] for e in b.state(self.project)["elements"]):
            raise ValueError("Kaynağa bağlı metrajlar var. Önce ilgili kalemleri kaldırın.")
        if doc["discipline"] == "Mimari" and self.project.pages:
            raise ValueError("Mimari plan referansları korunuyor. Belgeyi kaldırmak için yeni proje oluşturun.")
        if (
            QMessageBox.question(self, "Kaynağı kaldır", "Bu belgeyi projeden kaldırmak istiyor musunuz?")
            != QMessageBox.StandardButton.Yes
        ):
            return
        b.state(self.project)["documents"].remove(doc)
        self.modified_v2()

    def add_element(self):
        kinds = list(b.SPECS)
        select = choice([b.SPECS[k].name for k in kinds])
        d = form_dialog(self, "İmalat türü", [("Tür", select)])
        if accepted(d):
            self.element_editor(
                b.create_element(kinds[select.currentIndex()], floor="", system=b.state(self.project)["systems"][0]),
                True,
            )

    def edit_selected(self):
        e = self.selected_element()
        if e:
            self.element_editor(e, False)

    def element_editor(self, element, new):
        e = copy.deepcopy(element)
        spec = b.SPECS[e["kind"]]
        effective = b.parameters(self.project, e)
        name = QLineEdit(e["name"])
        floor = QLineEdit(e["floor"])
        system = choice(b.state(self.project)["systems"], e["system"])
        source = QLineEdit(e.get("source", {}).get("description", ""))
        fields = [
            ("", label(spec.note, "Hint", True)),
            ("Kalem", name),
            ("Kat / bölge", floor),
            ("Yapı sistemi", system),
            ("Kaynak / poz bilgisi", source),
        ]
        inputs = {}
        for key in spec.fields:
            title, unit = b.FIELDS[key]
            w = number_input(
                e["params"].get(key),
                ("Ortak değer: " + str(effective[key])) if effective.get(key) is not None else "Bilinmiyor",
            )
            inputs[key] = w
            fields.append((title + (" (" + unit + ")" if unit else ""), w))
        if e["kind"] in ("beam", "column", "shear"):
            w = number_input(e["params"].get("form_deduction", 0))
            inputs["form_deduction"] = w
            fields.append(("Kalıptan ek düşüm (m²)", w))
        repeat = number_input(e["params"].get("repeat", 1))
        fields.append(("Aynı eleman tekrar adedi", repeat))
        rate_inputs = {}
        for code, title, unit in spec.outputs:
            w = QLineEdit(e.get("rate_codes", {}).get(code, code))
            rate_inputs[code] = w
            fields.append((title + " fiyat kodu", w))
        unit = choice(b.UNITS, e.get("unit", "m²"))
        group = choice(b.GROUPS + (b.OTHER_GROUP,), e["group"])
        if e["kind"] == "quantity":
            fields.extend([("Birim", unit), ("İş grubu", group)])
        excluded = QCheckBox("Bu kalemi kapsam dışında bırak")
        excluded.setChecked(e.get("excluded", False))
        reason = QLineEdit(e.get("exclusion_reason", ""))
        fields.extend([("", excluded), ("Kapsam dışı bırakma nedeni", reason)])
        dialog = form_dialog(self, spec.name, fields)
        if not accepted(dialog):
            return
        e["name"] = name.text().strip()
        e["floor"] = floor.text().strip()
        e["system"] = system.currentText()
        e["source"]["description"] = source.text().strip()
        if not e["name"]:
            raise ValueError("Kalem adı boş olamaz.")
        for key, w in inputs.items():
            e["params"][key] = parse_number(w.text()) if w.text().strip() else None
        e["params"]["repeat"] = parse_number(repeat.text())
        e["rate_codes"] = {code: w.text().strip() or code for code, w in rate_inputs.items()}
        if e["kind"] == "quantity":
            e["unit"] = unit.currentText()
            e["group"] = group.currentText()
        e["excluded"] = excluded.isChecked()
        e["exclusion_reason"] = reason.text().strip()
        if e["excluded"] and not e["exclusion_reason"]:
            raise ValueError("Kapsam dışı bırakma nedenini belirtin.")
        b.evaluate(self.project, e)
        if new:
            b.state(self.project)["elements"].append(e)
        else:
            element.clear()
            element.update(e)
        b.record(self.project, "Kalem düzenlendi", e["name"])
        self.modified_v2()

    def shared_values(self):
        e = self.selected_element()
        if not e:
            raise ValueError("Ortak değer uygulanacak tür ve kattan bir kalem seçin.")
        matching = [x for x in b.state(self.project)["elements"] if x["kind"] == e["kind"] and x["floor"] == e["floor"]]
        missing = []
        for key in b.SPECS[e["kind"]].fields:
            if any(b.parameters(self.project, x).get(key) is None for x in matching):
                missing.append(key)
        if not missing:
            return QMessageBox.information(
                self,
                "Ortak bilgiler",
                "Bu tür ve kattaki zorunlu ölçüler tamamlanmış. Bir istisnayı Düzenle ile değiştirebilirsiniz.",
            )
        inputs = {key: number_input() for key in missing}
        d = form_dialog(
            self,
            str(len(missing)) + " ortak eksik bilgi",
            [
                (
                    "",
                    label(
                        e["floor"]
                        + " / "
                        + b.SPECS[e["kind"]].name
                        + " · "
                        + str(len(matching))
                        + " kaleme uygulanır.",
                        "Hint",
                        True,
                    ),
                )
            ]
            + [(b.FIELDS[k][0] + " (" + b.FIELDS[k][1] + ")", w) for k, w in inputs.items()],
        )
        if not accepted(d):
            return
        updated = {k: parse_number(w.text()) for k, w in inputs.items() if w.text().strip()}
        candidate = copy.deepcopy(self.project)
        b.state(candidate)["defaults"].setdefault(e["floor"] + "|" + e["kind"], {}).update(updated)
        for x in b.state(candidate)["elements"]:
            if x["kind"] == e["kind"] and x["floor"] == e["floor"]:
                b.evaluate(candidate, x)
        self.project = candidate
        b.record(self.project, "Ortak bilgiler düzenlendi", e["floor"] + " / " + e["kind"])
        self.modified_v2()

    def approve_selected(self):
        e = self.selected_element()
        if not e:
            return
        result = b.evaluate(self.project, e)
        if result["issues"]:
            raise ValueError("\n".join(result["issues"]))
        text = (
            e["name"]
            + "\n"
            + result["formula"]
            + "\n\nKaynak: "
            + e.get("source", {}).get("description", "")
            + "\n\nKaynak ve düşümleri kontrol ettiniz mi?"
        )
        if QMessageBox.question(self, "Metrajı onayla", text) != QMessageBox.StandardButton.Yes:
            return
        b.approve(self.project, e)
        self.modified_v2()

    def show_element(self):
        e = self.selected_element()
        if not e:
            return
        result = b.evaluate(self.project, e)
        doc = next(
            (d for d in b.state(self.project)["documents"] if d["id"] == e.get("source", {}).get("document_id")), None
        )
        if doc and doc.get("cad"):
            SourceView(self, doc, e).exec()
        elif isinstance(e.get("source", {}).get("arch_page"), int) and 0 <= e["source"]["arch_page"] < len(
            self.project.pages
        ):
            pg = self.project.pages[e["source"]["arch_page"]]
            source = {
                "name": pg.name,
                "cad": {"factor": pg.factor, "items": [{"mode": "length", "points": ln} for ln in pg.lines]},
            }
            SourceView(self, source, e).exec()
        detail = QTextEdit()
        detail.setReadOnly(True)
        detail.setPlainText(
            e["name"]
            + "\n\n"
            + result["formula"]
            + "\n\n"
            + e.get("source", {}).get("description", "")
            + "\n\n"
            + "\n".join(result["issues"])
        )
        form_dialog(self, "Hesap ve kaynak", [("", detail)]).exec()

    def delete_element(self):
        e = self.selected_element()
        if (
            e
            and QMessageBox.question(self, "Kalemi kaldır", e["name"] + " projeden kaldırılsın mı?")
            == QMessageBox.StandardButton.Yes
        ):
            b.state(self.project)["elements"].remove(e)
            b.record(self.project, "Kalem kaldırıldı", e["name"])
            self.modified_v2()

    def review_scope(self):
        group = self.current_id(self.scope_table)
        if not group:
            return
        s = b.state(self.project)
        entry = s["scope"].get(group, {})
        status = choice(["Kontrol bekliyor", "İmalat listesi tamamlandı", "Kapsam dışı"])
        keys = ["review", "complete", "excluded"]
        status.setCurrentIndex(keys.index(entry.get("status", "review")))
        reason = QLineEdit(entry.get("reason", ""))
        dialog = form_dialog(
            self,
            group + " kapsamı",
            [
                (
                    "",
                    label(
                        "Çizimde bulunamayan veya henüz eklenmeyen imalatları da kontrol edin. Kalemlerin tamamlanması otomatik olarak bina kapsamının tamamlandığı anlamına gelmez.",
                        "Hint",
                        True,
                    ),
                ),
                ("Durum", status),
                ("Açıklama / dışlama nedeni", reason),
            ],
        )
        if accepted(dialog):
            b.set_scope(self.project, group, keys[status.currentIndex()], reason.text())
            self.modified_v2()

    def edit_price(self):
        code = self.current_id(self.prices_table)
        if not code:
            return
        label_, unit = self.required_rates[code]
        r = copy.deepcopy(
            b.state(self.project)["rates"].get(code) or b.blank_rate(code, label_, unit, self.project.currency)
        )
        name = QLineEdit(r["name"])
        price = number_input(r["price"])
        labor = number_input(r["labor"])
        equipment = number_input(r["equipment"])
        waste = number_input(r["waste"])
        source = QLineEdit(r["source"])
        dated = QLineEdit(r["date"] or date.today().isoformat())
        confirm = QCheckBox("Birim, para birimi, fiyat kaynağı ve tarihi kontrol ettim")
        confirm.setChecked(False)
        d = form_dialog(
            self,
            "Birim fiyatı düzenle",
            [
                ("", label(code + " · " + unit + " · " + self.project.currency, "Hint", True)),
                ("Ürün / imalat", name),
                ("Malzeme / birim", price),
                ("İşçilik / birim", labor),
                ("Ekipman / birim", equipment),
                ("Fire (%)", waste),
                ("Kaynak / teklif", source),
                ("Fiyat tarihi (YYYY-AA-GG)", dated),
                ("", confirm),
            ],
        )
        if not accepted(d):
            return
        r.update(
            name=name.text().strip(),
            unit=unit,
            currency=self.project.currency,
            source=source.text().strip(),
            date=dated.text().strip(),
            confirmed=confirm.isChecked(),
        )
        for key, w in [("price", price), ("labor", labor), ("equipment", equipment), ("waste", waste)]:
            r[key] = parse_number(w.text()) if w.text().strip() else None
        if r["waste"] is None:
            r["waste"] = 0.0
        problems = b.rate_issues(r, unit, self.project.currency)
        if r["confirmed"] and problems:
            raise ValueError("\n".join(problems))
        b.state(self.project)["rates"][code] = r
        b.record(self.project, "Fiyat düzenlendi", code)
        self.modified_v2()

    def load_prices(self):
        path, _ = QFileDialog.getOpenFileName(self, "CSV birim fiyat listesi", "", "CSV (*.csv)")
        if not path:
            return
        rates = bio.import_rates(path, self.project.currency)
        if (
            QMessageBox.question(
                self,
                "Fiyat listesi",
                str(len(rates))
                + " fiyat aktarılacak. Aynı kodların proje fiyatları değişecek; içe aktarılan fiyatlar onay bekleyecek. Devam?",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        b.state(self.project)["rates"].update(rates)
        self.modified_v2()

    def save_price_library(self):
        rates = {k: v for k, v in b.state(self.project)["rates"].items() if not k.startswith("arch:")}
        library = copy.deepcopy(self.lib.setting("building_rates") or {})
        library.update(rates)
        self.lib.setting("building_rates", library)
        QMessageBox.information(
            self,
            "Fiyat kütüphanesi",
            "Fiyatlar sonraki projeler için kaydedildi. Diğer kayıtlı projelerin fiyatları değiştirilmedi.",
        )

    def load_price_library(self):
        rates = self.lib.setting("building_rates") or {}
        if not rates:
            return QMessageBox.information(self, "Fiyat kütüphanesi", "Henüz kayıtlı yapı fiyatı yok.")
        if (
            QMessageBox.question(
                self, "Fiyatları getir", "Aynı kodların bu projedeki fiyatları kütüphane değerleriyle güncellensin mi?"
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        b.state(self.project)["rates"].update(copy.deepcopy(rates))
        self.modified_v2()

    def cost_options(self):
        c = b.state(self.project)["cost"]
        labels = {
            "general_percent": "Genel gider (%)",
            "site_fixed": "Şantiye gideri (" + self.project.currency + ")",
            "profit_percent": "Yüklenici kârı (%)",
            "vat_percent": "KDV (%)",
        }
        inputs = {k: number_input(c.get(k)) for k in labels}
        confirm = QCheckBox("Bu proje için oranları ve şantiye tutarını onaylıyorum")
        dialog = form_dialog(
            self,
            "Proje maliyet ayarları",
            [(labels[k], w) for k, w in inputs.items()]
            + [
                (
                    "",
                    label(
                        "KDV ve kâr oranı program tarafından belirlenmez. Uygulanmayan kalemlere 0 yazın.", "Hint", True
                    ),
                ),
                ("", confirm),
            ],
        )
        if not accepted(dialog):
            return
        candidate = {k: b.finite(w.text(), labels[k]) for k, w in inputs.items()}
        if any(candidate[k] > 100 for k in candidate if k.endswith("percent")):
            raise ValueError("Oranlar %0–100 arasında olmalı.")
        candidate["confirmed"] = confirm.isChecked()
        b.state(self.project)["cost"] = candidate
        self.modified_v2()

    def upload(self):
        self.navigate(1)
        self.add_documents()

    def report(self):
        self.navigate(6)

    def excel(self):
        self.navigate(6)
        self.guard(lambda: self.export_building("xlsx"))

    def report_allowed(self):
        pending = b.checklist(self.project)
        if self.report_mode.currentIndex() == 1 and pending:
            raise ValueError(
                "Onaylı rapor için eksikleri tamamlayın. Taslak rapor seçeneğiyle bütün eksikleri birlikte alabilirsiniz."
            )
        return True

    def preview_building(self):
        self.report_allowed()
        from building_reports import pdf_report

        snapshot = copy.deepcopy(self.project)
        path = ROOT / "building-preview.pdf"
        self.run_job(lambda _: pdf_report(path, snapshot), lambda _: Preview(self, path).exec())

    def export_building(self, kind):
        self.report_allowed()
        from building_reports import pdf_report, xlsx_report

        path, _ = QFileDialog.getSaveFileName(
            self, "Bina raporunu kaydet", "TallyBeam_Bina." + kind, kind.upper() + " (*." + kind + ")"
        )
        if not path:
            return
        if not path.lower().endswith("." + kind):
            path += "." + kind
        if kind == "xlsx" and not self.save():
            return
        snapshot = copy.deepcopy(self.project)
        project_path = self.path
        writer = (lambda target, project: xlsx_report(target, project, project_path)) if kind == "xlsx" else pdf_report
        self.run_job(
            lambda _: writer(path, snapshot), lambda _: QMessageBox.information(self, "Rapor kaydedildi", str(path))
        )
