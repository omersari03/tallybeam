"""Focused native review workspace. No new web view, network or modal startup work."""

from pathlib import Path
import math
from dataclasses import asdict
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QPen, QColor, QPolygonF
from PySide6.QtWidgets import (
    QVBoxLayout,
    QGridLayout,
    QLineEdit,
    QTextEdit,
    QDialog,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QCheckBox,
    QMessageBox,
    QComboBox,
)
from domain import measure, load_project, Opening, Assignment, parse_number
from ui_widgets import label, button, form_dialog, accepted, size_dialog, dialog_buttons
from reports import fmt
import cad_analysis as ca


class CadReviewMixin:
    def build_cad_review(self):
        from building_ui import table

        root, layout = self.page_layout(
            "Çizimi birlikte kontrol edelim",
            "Yazılı alan, gerçek sınır ve eksik bilgiler aynı satırda. Çift tıklayarak mahali planda açın.",
        )
        self.cad_summary = label("", "Hint", True)
        layout.addWidget(self.cad_summary)
        self.cad_filter = QComboBox()
        self.cad_filter.addItems(["Tüm mahaller", "Kontrol bekleyenler"])
        self.cad_filter.currentIndexChanged.connect(self.refresh_cad_review)
        layout.addWidget(self.cad_filter)
        self.cad_table = table(["Kat / mahal", "Geometri m²", "Alan notu", "Yükseklik", "Kontrol"], "CADReviewTable")
        self.cad_table.setColumnWidth(0, 190)
        self.cad_table.setColumnWidth(1, 115)
        self.cad_table.setColumnWidth(2, 130)
        self.cad_table.setColumnWidth(3, 130)
        layout.addWidget(self.cad_table, 1)
        self.cad_table.cellDoubleClicked.connect(lambda *_: self.guard(self.cad_show_room))
        actions = QGridLayout()
        entries = [
            ("Planda göster", self.cad_show_room),
            ("Notları / farkları kontrol et", self.cad_check),
            ("Yükseklik bölgeleri", self.height_profile),
            ("Kapı / pencere adayları", self.opening_candidates),
            ("Ortak duvarlar", self.shared_wall_candidates),
            ("Analiz kuralları", self.cad_rules),
            ("Etiketsiz bölgeler", self.review_regions),
        ]
        for i, (text, fn) in enumerate(entries):
            actions.addWidget(button(text, lambda fn=fn: self.guard(fn), i == 1), i // 3, i % 3)
        layout.addLayout(actions)
        layout.addWidget(
            label(
                "Algılama puanı bir doğruluk garantisi değildir. Yazılı alan geometri yerine kullanılmaz. Eksik açıklıklar uzman modda iki tıkla eklenebilir.",
                "Muted",
                True,
            )
        )

    def refresh_cad_review(self, *_):
        if not hasattr(self, "cad_table"):
            return
        from building_ui import set_rows

        rows = []
        pending = 0
        for r in self.project.rooms:
            pg = self.project.pages[r.page]
            issues = ca.note_issues(pg, r)
            checked = ca.notes_reviewed(pg, r)
            human_review = r.annotations.get("review_hash") == ca.review_signature(pg, r)
            status = (
                "Kullanıcı not onayı"
                if human_review
                else ("Otomatik not kontrolü: fark bulunmadı" if checked else "; ".join(issues) or "Görsel kontrol")
            )
            if not r.confirmed:
                status += " · Sınır onayı"
            if not checked or not r.confirmed:
                pending += 1
            elif self.cad_filter.currentIndex() == 1:
                continue
            declared = (
                " / ".join(
                    fmt(x["value"]) + (" " + x["unit"] if x["unit"] else " (birimsiz)")
                    for x in r.annotations.get("areas", [])
                )
                or "Yazılmamış"
            )
            heights = " / ".join(
                fmt(h["metres"] * 100) + " cm" + (" ?" if h["inferred_unit"] else "")
                for h in r.annotations.get("heights", [])
                if h["metres"]
            ) or ("Ortak: " + fmt(self.project.height * 100) + " cm" if self.project.height else "Eksik")
            rows.append(
                (r.id, [r.floor + " / " + r.name, fmt(measure(self.project, r)["area"], 3), declared, heights, status])
            )
        set_rows(self.cad_table, rows)
        unresolved = sum(len(pg.analysis.get("unresolved", [])) for pg in self.project.pages)
        openings = sum(
            sum(p.get("status") == "proposal" for p in pg.analysis.get("opening_proposals", []))
            for pg in self.project.pages
        )
        unlabeled = sum(len(pg.analysis.get("unlabeled_candidates", [])) for pg in self.project.pages)
        self.cad_summary.setText(
            f"{len(self.project.pages)} plan / kat  ·  {len(self.project.rooms)} mahal adayı  ·  {pending} mahal kontrolü  ·  {unresolved} sınırı çözülemeyen etiket  ·  {openings} açıklık adayı  ·  {unlabeled} etiketsiz kapalı bölge"
        )

    def cad_room(self):
        return next((r for r in self.project.rooms if r.id == self.current_id(self.cad_table)), None)

    def focus_room(self, identity):
        r = next((r for r in self.project.rooms if r.id == identity), None)
        if not r:
            raise ValueError("Rapordaki mahal bu proje sürümünde bulunamadı.")
        self.page.setCurrentIndex(r.page)
        self.room_search.clear()
        self.current = r.id
        self.refresh()
        self.select_room(r.id)
        self.navigate(2)
        bounds = QPolygonF([QPointF(*p) for p in r.polygon]).boundingRect()
        padding = max(bounds.width(), bounds.height()) * 0.18
        self.view.fitInView(bounds.adjusted(-padding, -padding, padding, padding), Qt.AspectRatioMode.KeepAspectRatio)
        from PySide6.QtCore import QTimer

        QTimer.singleShot(
            0,
            lambda: self.view.fitInView(
                bounds.adjusted(-padding, -padding, padding, padding), Qt.AspectRatioMode.KeepAspectRatio
            ),
        )

    def cad_show_room(self):
        r = self.cad_room()
        if r:
            self.focus_room(r.id)

    def cad_check(self):
        r = self.cad_room()
        if not r:
            return
        pg = self.project.pages[r.page]
        issues = ca.note_issues(pg, r)
        m = measure(self.project, r)
        notes = QTextEdit()
        notes.setReadOnly(True)
        notes.setPlainText(
            "\n\n".join(
                "Kaynak " + t.get("handle", "") + " / " + t.get("layer", "") + "\n" + t["text"]
                for t in r.annotations.get("texts", [])
            )
            or "Bu mahalde okunmuş yazı yok."
        )
        notes.setMinimumHeight(190)
        comment = QLineEdit(r.annotations.get("review_note", ""))
        comment.setPlaceholderText("Örn. Sınır incelendi; eski alan notu geçersiz.")
        approve = QCheckBox("Plan sınırını ve yazı / geometri farklarını kontrol ettim")
        learned = self.project.construction.get("cad_rules", {}).get(ca.normal(r.name), {})
        material = QCheckBox("Çizim / onaylanmış proje kuralı imalatlarını kütüphaneden ata")
        material.setToolTip("Mevcut atamalar korunur. Fiyat onayı ayrıca Birim fiyatlar sayfasındadır.")
        d = form_dialog(
            self,
            r.name + " · kaynak kontrolü",
            [
                ("Geometrik alan", label(fmt(m["area"], 3) + " m²")),
                ("Kontrol", label("\n".join(issues) or "Alan notu ile geometri tolerans içinde.", "Hint", True)),
                ("Kaynak yazıları", notes),
                ("Kontrol notu", comment),
                ("", approve),
                ("", material),
            ],
        )
        if not accepted(d):
            return
        if not approve.isChecked():
            return
        ca.approve_notes(pg, r, comment.text() or "Kullanıcı sınırı ve çizim notlarını kontrol etti.")
        r.confirmed = True
        if material.isChecked():
            available = self.lib.list()
            kinds = r.annotations.get("finishes", []) or learned.get("finishes", [])
            for kind in kinds:
                if any(a.kind == kind for a in r.finishes):
                    continue
                mat = next(
                    (
                        m
                        for m in available
                        if ca.normal(m.name) == ca.normal("Tavan boyası" if kind == "Tavan" else kind)
                    ),
                    None,
                )
                if mat:
                    r.finishes.append(Assignment(kind, asdict(mat)))
        if r.finishes:
            self.project.construction.setdefault("cad_rules", {})[ca.normal(r.name)] = {
                "finishes": [a.kind for a in r.finishes],
                "review_note": comment.text(),
            }
        self.changed()

    def height_profile(self):
        r = self.cad_room()
        if not r:
            return
        pg = self.project.pages[r.page]
        f = pg.factor
        if not f:
            raise ValueError("Önce çizim ölçeğini doğrulayın.")
        d = QDialog(self)
        d.setWindowTitle(r.name + " · duvar yükseklik bölgeleri")
        layout = QVBoxLayout(d)
        layout.addWidget(
            label(
                "Kenar numarasını seçince plan vurgulanır. Yatay duvarda başlangıç ve bitiş yüksekliği aynıdır; eğimli duvarda iki uç farklı olabilir. Bilmediğiniz değeri uydurmayın.",
                "Hint",
                True,
            )
        )
        pairs = [(a, b) for ring in [r.polygon] + r.holes for a, b in zip(ring, ring[1:] + ring[:1])]
        grid = QTableWidget(len(pairs), 4)
        grid.setHorizontalHeaderLabels(["Kenar", "Uzunluk m", "Başlangıç cm", "Bitiş cm"])
        grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        values = [h["metres"] * 100 for h in r.annotations.get("heights", []) if h.get("metres")]
        known = sorted(set(values))
        inputs = []
        for i, (a, b) in enumerate(pairs):
            for col, value in enumerate([str(i + 1), fmt(math.dist(a, b) * f)]):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                grid.setItem(i, col, item)
            row = []
            for col in (2, 3):
                combo = QComboBox()
                combo.setEditable(True)
                combo.addItem("")
                combo.addItems([fmt(v) for v in known])
                if len(r.wall_heights) == len(pairs):
                    combo.setCurrentText(str(r.wall_heights[i][col - 2] * 100))
                grid.setCellWidget(i, col, combo)
                row.append(combo)
            inputs.append(row)
        layout.addWidget(grid, 1)
        # An embedded plan avoids hiding the selected edge behind a modal dialog.
        from app import PlanView
        from PySide6.QtWidgets import QGraphicsScene

        view = PlanView()
        scene = QGraphicsScene(view)
        view.setScene(scene)
        view.setMinimumHeight(190)
        layout.addWidget(view, 1)

        def render(row=0, *_):
            scene.clear()
            for i, (a, b) in enumerate(pairs):
                pen = QPen(QColor("#D58A5F" if i == row else "#8B7DB2"), 3 if i == row else 1)
                pen.setCosmetic(True)
                scene.addLine(*a, *b, pen)
                text = scene.addSimpleText(str(i + 1))
                text.setPos((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
                text.setScale(max(pg.width, pg.height) / 4000)
            view.fitInView(scene.itemsBoundingRect(), Qt.AspectRatioMode.KeepAspectRatio)

        grid.currentCellChanged.connect(render)
        render()
        from PySide6.QtCore import QTimer

        QTimer.singleShot(0, render)
        layout.addWidget(dialog_buttons(d, "Bölgeleri kaydet"))
        size_dialog(d, 820, 720)
        if not accepted(d):
            return
        profile = [[parse_number(w.currentText()) / 100 for w in row] for row in inputs]
        if any(not 0.2 <= v <= 30 for pair in profile for v in pair):
            raise ValueError("Her kenarın iki ucuna gerçek yükseklikleri cm olarak girin.")
        r.wall_heights = profile
        r.confirmed = False
        self.changed()

    def opening_candidates(self):
        r = self.cad_room()
        pg = self.project.pages[r.page] if r else self.current_page()
        if not pg:
            return
        proposals = pg.analysis.get("opening_proposals", [])
        if not proposals:
            QMessageBox.information(
                self,
                "Açıklık adayları",
                "Bu planda yeni açıklık adayı yok. Eksikleri uzman modda işaretleyebilirsiniz.",
            )
            return
        from building_ui import choice
        from app import PlanView
        from PySide6.QtWidgets import QGraphicsScene

        d = QDialog(self)
        d.setWindowTitle(pg.name + " · açıklık adayları")
        layout = QVBoxLayout(d)
        layout.addWidget(
            label(
                "Çizgiler kapı, pencere veya başka bir detay olabilir. Planda seçili turuncu çizgiyi inceleyip türünü doğrulayın. Kabul edilen genişlik metraja girer; yükseklik ortak değerlerden tamamlanır.",
                "Hint",
                True,
            )
        )
        view = PlanView()
        scene = QGraphicsScene(view)
        view.setScene(scene)
        view.setMinimumHeight(230)
        layout.addWidget(view, 1)
        grid = QTableWidget(len(proposals), 5)
        grid.setHorizontalHeaderLabels(["Kaynak", "Genişlik m", "Tür", "Karar", "Mahal"])
        grid.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(grid, 1)
        combos = []
        names = {room.id: room.name for room in self.project.rooms}
        for i, p in enumerate(proposals):
            p["width"] = math.dist(*p["edge"]) * pg.factor
            for col, text in [
                (0, p["handle"]),
                (1, fmt(p["width"], 3)),
                (4, " / ".join(names.get(key, "") for key in p["rooms"])),
            ]:
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                grid.setItem(i, col, item)
            kind = choice(["Kapı", "Pencere"], p["kind"])
            decision = choice(
                ["Kontrol", "Kabul", "Ele"],
                {"proposal": "Kontrol", "accepted": "Kabul", "rejected": "Ele"}.get(p["status"], "Kontrol"),
            )
            grid.setCellWidget(i, 2, kind)
            grid.setCellWidget(i, 3, decision)
            combos.append((kind, decision))

        def render(row=0, *_):
            scene.clear()
            pen = QPen(QColor("#BAC2D3"))
            pen.setCosmetic(True)
            for a, b in pg.lines:
                scene.addLine(*a, *b, pen)
            if 0 <= row < len(proposals):
                p = proposals[row]
                a, b = p["edge"]
                pen = QPen(QColor("#E48A40"), 4)
                pen.setCosmetic(True)
                scene.addLine(*a, *b, pen).setZValue(5)
                radius = max(p["width"] / (pg.factor or 1) * 1.5, 1)
                x, y = p["point"]
                view.fitInView(
                    QRectF(x - radius, y - radius, radius * 2, radius * 2), Qt.AspectRatioMode.KeepAspectRatio
                )

        grid.currentCellChanged.connect(render)
        render()
        from PySide6.QtCore import QTimer

        QTimer.singleShot(0, render)
        layout.addWidget(dialog_buttons(d, "Kararları kaydet"))
        size_dialog(d, 960, 720)
        if not accepted(d):
            return
        for p, (kind, decision) in zip(proposals, combos):
            # Undo previous proposal acceptance without deleting manually marked openings.
            existing = next((o for o in pg.openings if o.id == p.get("opening_id")), None)
            state = {"Kontrol": "proposal", "Kabul": "accepted", "Ele": "rejected"}[decision.currentText()]
            p.update(kind=kind.currentText(), status=state)
            if state == "accepted":
                if existing:
                    existing.kind = p["kind"]
                else:
                    op = Opening(
                        kind=p["kind"],
                        point=p["point"],
                        width=p["width"],
                        measured_units=p["width"] / pg.factor,
                        block=p["handle"],
                        score=0.65,
                    )
                    pg.openings.append(op)
                    p["opening_id"] = op.id
                for room in self.project.rooms:
                    if room.id in p["rooms"] and p["opening_id"] not in room.opening_ids:
                        room.opening_ids.append(p["opening_id"])
            elif existing:
                pg.openings.remove(existing)
                for room in self.project.rooms:
                    if existing.id in room.opening_ids:
                        room.opening_ids.remove(existing.id)
            for room in self.project.rooms:
                if room.id in p["rooms"]:
                    room.openings_reviewed = False
        self.changed()

    def shared_wall_candidates(self):
        from building_ui import choice
        from wall_network import shared_walls, room_source_state
        import building as b

        r = self.cad_room()
        pg = self.project.pages[r.page] if r else self.current_page()
        if not pg or not pg.factor:
            return
        idx = self.project.pages.index(pg)
        rooms = [r for r in self.project.rooms if r.page == idx]
        walls = shared_walls(rooms, pg.factor)
        if not walls:
            QMessageBox.information(
                self,
                "Ortak duvarlar",
                "Eşleşen ortak yüz bulunamadı. Duvar imalatı kaynak geometrisinden kontrol edilerek eklenebilir.",
            )
            return
        picker = choice(
            [
                f'{i+1} · {w["names"][0]} / {w["names"][1]} · {fmt(w["length"])} m · '
                + (fmt(w["thickness"] * 100) + " cm" if w["thickness"] else "kalınlık bilinmiyor")
                for i, w in enumerate(walls)
            ]
        )
        d = form_dialog(
            self,
            "Ortak fiziksel duvar",
            [
                (
                    "",
                    label(
                        "İki mahalin kaplaması ayrı kalır. Seçilen ortak duvarın tek imalat kaydı açılır; kalınlık, yükseklik ve boşluklar kontrol edilmeden maliyete alınmaz. Bu liste tüm bina duvarlarının tamamı değildir.",
                        "Hint",
                        True,
                    ),
                ),
                ("Ortak yüz", picker),
            ],
        )
        if not accepted(d):
            return
        w = walls[picker.currentIndex()]
        handle = "shared:" + w["id"]
        if any(e.get("source", {}).get("handle") == handle for e in b.state(self.project)["elements"]):
            raise ValueError("Bu ortak duvar zaten yapı metrajında kayıtlı.")
        matches = [room for room in rooms if room.id in w["rooms"]]
        heights = {
            room.height or self.project.height for room in matches if not room.annotations.get("multiple_heights")
        }
        height = (
            next(iter(heights))
            if len(heights) == 1
            and len(matches) == 2
            and not any(room.annotations.get("multiple_heights") for room in matches)
            else None
        )
        element = b.create_element(
            "masonry",
            name="Ortak duvar: " + " / ".join(w["names"]),
            floor=pg.name,
            params={"length": w["length"], "height": height, "thickness": w["thickness"], "openings": None},
            source={
                "description": pg.name + " / " + w["method"],
                "geometry": w["geometry"],
                "handle": handle,
                "document_id": "mimari:" + str(idx),
                "arch_page": idx,
                "linked_rooms": room_source_state(self.project, w["rooms"]),
                "method": "Ortak yüz eşlemesi",
            },
        )
        self.navigate(3)
        self.element_editor(element, True)

    def cad_rules(self):
        from building_ui import number_input

        r = self.cad_room()
        pg = self.project.pages[r.page] if r else self.current_page()
        if not pg:
            return
        rules = pg.analysis.get("rules", {})
        precision = number_input(rules.get("precision_mm", 1))
        gap = number_input(rules.get("gap_mm", 3))
        exclude = QLineEdit(", ".join(rules.get("exclude_layers", [])))
        d = form_dialog(
            self,
            "Bu planın analiz kuralları",
            [
                (
                    "",
                    label(
                        "Kural değişikliği mevcut sınırları değiştirmez. Uygulamak için Mimari metraj sayfasında yeniden analiz edin; mevcut mahal düzenlemelerini yeniden analizden önce kaydedin.",
                        "Hint",
                        True,
                    ),
                ),
                ("Hassasiyet (mm)", precision),
                ("Küçük boşluk (mm)", gap),
                ("Hariç katmanlar (virgülle)", exclude),
            ],
        )
        if not accepted(d):
            return
        pr = parse_number(precision.text())
        ga = parse_number(gap.text())
        if not 0.01 <= pr <= 2 or not pr <= ga <= 20:
            raise ValueError("Hassasiyet 0,01–2 mm; boşluk hassasiyetten büyük ve en fazla 20 mm olmalı.")
        pg.analysis["rules"] = dict(
            precision_mm=pr, gap_mm=ga, exclude_layers=[x.strip() for x in exclude.text().split(",") if x.strip()]
        )
        self.changed()

    def review_regions(self):
        r = self.cad_room()
        pg = self.project.pages[r.page] if r else self.current_page()
        if not pg:
            return
        candidates = pg.analysis.get("unlabeled_candidates", [])
        if not candidates:
            QMessageBox.information(self, "Etiketsiz bölgeler", "Bu planda ek kapalı bölge adayı bulunmadı.")
            return
        text = (
            pg.name
            + "\n\n"
            + str(len(candidates))
            + " etiketsiz kapalı bölge var. Alanlar: "
            + ", ".join(fmt(c["area_m2"]) for c in candidates)
            + " m².\n\nPlanda turuncu kesikli sınırları incelediniz, eksik mahalleri eklediniz ve geri kalanların eşya / duvar / kapsam dışı alan olduğunu doğruladınız mı?"
        )
        if QMessageBox.question(self, "Bölge kapsamı", text) == QMessageBox.StandardButton.Yes:
            i = self.project.pages.index(pg)
            pg.analysis["regions_review_hash"] = ca.region_signature(pg, [r for r in self.project.rooms if r.page == i])
            self.changed()

    def cad_example(self):
        if not self.may_discard():
            return
        p = load_project(Path(__file__).parent / "examples" / "Ornek_Uc_Kat.metraj")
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
        self.navigate(7)

    def draw_plan(self, fit=False):
        super().draw_plan(False)
        pg = self.current_page()
        if not pg:
            return
        scene = self.view.scene()
        pen = QPen(QColor("#E49A56"), 3, Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        for a, b in pg.analysis.get("virtual_closures", []):
            scene.addLine(*a, *b, pen).setZValue(10)
        for candidate in pg.analysis.get("unlabeled_candidates", []):
            item = scene.addPolygon(QPolygonF([QPointF(*p) for p in candidate["points"]]), pen)
            item.setToolTip(candidate["reason"])
            item.setZValue(4)
        bounds = pg.analysis.get("view_bounds")
        if bounds:
            x0, y0, x1, y1 = bounds
            scene.setSceneRect(QRectF(x0, y0, x1 - x0, y1 - y0))
        if fit:
            from PySide6.QtCore import QTimer

            QTimer.singleShot(0, self.view.fit)
