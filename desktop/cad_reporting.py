"""Source/geometry comparison included even before material assignments exist."""

from domain import measure, area
from cad_analysis import note_issues, notes_reviewed
from reports import fmt


def review_rows(project):
    for room in project.rooms:
        pg = project.pages[room.page]
        m = measure(project, room)
        notes = room.annotations
        declared = (
            " / ".join(
                fmt(x["value"]) + (" " + x["unit"] if x["unit"] else " (birim yok)") for x in notes.get("areas", [])
            )
            or "Yazılmamış"
        )
        heights = " / ".join(
            fmt(h["metres"] * 100) + " cm" + (" (birim yorumu)" if h["inferred_unit"] else "")
            for h in notes.get("heights", [])
            if h["metres"]
        ) or (fmt(project.height * 100) + " cm (ortak)" if project.height else "Bilinmiyor")
        issues = note_issues(pg, room)
        yield dict(
            room=room,
            page=pg,
            measurement=m,
            declared=declared,
            heights=heights,
            issues=issues,
            status="Kullanıcı kontrolü" if notes_reviewed(pg, room) and room.confirmed else "Kontrol bekliyor",
            source=" / ".join(notes.get("source_handles", [])),
        )


def add_xlsx(book, project, title, head, qty, wrap, project_path=None):
    import json
    from trace_links import make_link, transport_link

    ws = book.add_worksheet("Mahal Analizi")
    ws.hide_gridlines(2)
    ws.freeze_panes(3, 2)
    ws.write("A1", "MAHAL / KAYNAK KARŞILAŞTIRMASI", title)
    ws.set_row(0, 30)
    ws.write(
        "A2",
        "Geometrik adaylar kesin metraj değildir. Birimsiz alan notları m² kabul edilmez. Bağlantı kaydedilmiş proje sürümünü açar.",
    )
    headers = [
        "Kat",
        "Mahal / plan bağlantısı",
        "Geometri m²",
        "Çevre m",
        "Alan notu",
        "Yükseklik notu",
        "Net duvar m²",
        "Süpürgelik m",
        "Kontrol",
        "Açıklama",
        "Kaynak CAD kimlikleri",
        "Kaynak geometri",
    ]
    ws.write_row(2, 0, headers, head)
    ws.set_row(2, 42)
    ws.set_column("A:B", 22)
    ws.set_column("C:D", 17)
    ws.set_column("E:F", 30, wrap)
    ws.set_column("G:I", 19)
    ws.set_column("J:L", 58, wrap)
    for i, row in enumerate(review_rows(project), 3):
        r = row["room"]
        m = row["measurement"]
        ws.write(i, 0, r.floor)
        if project_path:
            ws.write_url(i, 1, transport_link(make_link(project_path, r.id)), string=r.name)
        else:
            ws.write(i, 1, r.name)
        for col, key in [(2, "area"), (3, "perimeter"), (6, "wall"), (7, "skirt")]:
            if m[key] is None:
                ws.write(i, col, "Eksik")
            else:
                ws.write_number(i, col, m[key], qty)
        ws.write(i, 4, row["declared"])
        ws.write(i, 5, row["heights"])
        ws.write(i, 8, row["status"])
        ws.write(i, 9, "; ".join(row["issues"]) or "Alan notu ve geometri tolerans içinde")
        ws.write(i, 10, row["source"])
        ws.write(
            i,
            11,
            json.dumps(
                {"room_id": r.id, "factor_m": row["page"].factor, "polygon": r.polygon, "holes": r.holes},
                ensure_ascii=False,
            ),
        )
        ws.set_row(i, 68)
    if project.rooms:
        ws.autofilter(2, 0, len(project.rooms) + 2, len(headers) - 1)


def append_pdf(story, project, p, tab, heading, usable):
    from reportlab.platypus import PageBreak, Spacer, Flowable
    from reportlab.lib import colors

    if not project.rooms:
        return
    story.extend([PageBreak(), p("ÇİZİM NOTLARI VE GEOMETRİ KONTROLÜ", heading)])
    tab(
        ["Kat / mahal", "Geometri / çevre", "Yazılı alan", "Yükseklik", "Kontrol / açıklama"],
        [
            (
                r["room"].floor + " / " + r["room"].name,
                fmt(r["measurement"]["area"], 3) + " m²\n" + fmt(r["measurement"]["perimeter"], 3) + " m",
                r["declared"],
                r["heights"],
                r["status"] + "\n" + "; ".join(r["issues"]),
            )
            for r in review_rows(project)
        ],
        [20, 14, 14, 18, 34],
    )

    class PlanDrawing(Flowable):
        def __init__(self, pg, rooms):
            super().__init__()
            self.pg = pg
            self.rooms = rooms
            self.width = usable
            self.height = 345

        def draw(self):
            pg = self.pg
            pts = [p for r in self.rooms for p in r.polygon]
            if not pts:
                return
            x0 = min(p[0] for p in pts)
            x1 = max(p[0] for p in pts)
            y0 = min(p[1] for p in pts)
            y1 = max(p[1] for p in pts)
            margin = max(x1 - x0, y1 - y0) * 0.04
            x0 -= margin
            y0 -= margin
            x1 += margin
            y1 += margin
            scale = min(self.width / max(x1 - x0, 1e-9), self.height / max(y1 - y0, 1e-9))
            ox = (self.width - (x1 - x0) * scale) / 2

            def coord(p):
                return ox + (p[0] - x0) * scale, self.height - (p[1] - y0) * scale

            c = self.canv
            c.setStrokeColor(colors.HexColor("#C0C6D2"))
            c.setLineWidth(0.3)
            for a, b in pg.lines:
                if x0 <= a[0] <= x1 and y0 <= a[1] <= y1 and x0 <= b[0] <= x1 and y0 <= b[1] <= y1:
                    c.line(*coord(a), *coord(b))
            for i, r in enumerate(self.rooms):
                c.setStrokeColor(colors.HexColor("#8D79B1"))
                c.setFillColor(colors.HexColor("#EEEAF7"))
                c.setLineWidth(0.8)
                path = c.beginPath()
                for ring in [r.polygon] + r.holes:
                    path.moveTo(*coord(ring[0]))
                    for point in ring[1:]:
                        path.lineTo(*coord(point))
                    path.close()
                c.setFillAlpha(0.35)
                c.drawPath(path, stroke=1, fill=1, fillMode=0)
                c.setFillAlpha(1)
                # Source text insertion points can lie on a wall or outside the
                # room. Keep report labels within the room's display bounds.
                from shapely.geometry import Polygon
                from reportlab.pdfbase.pdfmetrics import stringWidth

                poly = Polygon(r.polygon, r.holes)
                point = poly.representative_point()
                x, y = coord((point.x, point.y))
                corners = [coord(p) for p in r.polygon]
                left = min(p[0] for p in corners) + 3
                right = max(p[0] for p in corners) - 3
                bottom = min(p[1] for p in corners) + 3
                top = max(p[1] for p in corners) - 3
                label = str(i + 1) + " " + r.name
                font_size = min(8, max(5.5, (right - left) * 8 / max(stringWidth(label, "TallyBold", 8), 1)))
                label_width = stringWidth(label, "TallyBold", font_size)
                x = max(left + label_width / 2, min(x, right - label_width / 2))
                y = max(bottom + 10, min(y + 3, top - font_size))
                c.setFillColor(colors.HexColor("#463561"))
                c.setFont("TallyBold", font_size)
                c.drawCentredString(x, y, label)
                c.setFont("TallyBody", 7)
                c.drawCentredString(
                    x, y - 10, fmt((area(r.polygon) - sum(area(h) for h in r.holes)) * pg.factor**2, 2) + " m²"
                )
            c.setStrokeColor(colors.HexColor("#DE8C47"))
            c.setLineWidth(1)
            c.setDash(3, 2)
            for candidate in pg.analysis.get("unlabeled_candidates", []):
                ring = candidate["points"]
                path = c.beginPath()
                path.moveTo(*coord(ring[0]))
                for point in ring[1:]:
                    path.lineTo(*coord(point))
                path.close()
                c.drawPath(path, stroke=1, fill=0)
            c.setDash()
            c.setLineWidth(2)
            for a, b in pg.analysis.get("virtual_closures", []):
                if x0 <= a[0] <= x1 and y0 <= a[1] <= y1:
                    c.line(*coord(a), *coord(b))

    for i, pg in enumerate(project.pages):
        rooms = [r for r in project.rooms if r.page == i]
        if not rooms or not pg.factor:
            continue
        story.extend(
            [
                PageBreak(),
                p(pg.name + " / ALGILANAN SINIRLAR", heading),
                p(
                    "Mor: geometrik mahal adayı. Turuncu: etiketsiz bölge / küçük boşluk bağlantısı. Pencere/kapı ve oda kapsamı görsel olarak kontrol edilmelidir."
                ),
                Spacer(1, 8),
                PlanDrawing(pg, rooms),
            ]
        )
        unresolved = pg.analysis.get("unresolved", [])
        if unresolved:
            story.append(p("Sınırı eksik: " + ", ".join(t["name"] for t in unresolved)))


def analysis_pdf(path, project):
    from pathlib import Path
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from domain import VERSION

    assets = Path(__file__).parent / "assets"
    width, height = landscape(A4)
    usable = width - 64
    for name, file in [("TallyBody", "DejaVuSans.ttf"), ("TallyBold", "DejaVuSans-Bold.ttf")]:
        pdfmetrics.registerFont(TTFont(name, str(assets / file)))
    style = ParagraphStyle("body", fontName="TallyBody", fontSize=8.5, leading=12, textColor=colors.HexColor("#39415B"))
    heading = ParagraphStyle("heading", parent=style, fontName="TallyBold", fontSize=16, leading=22, spaceAfter=12)

    def p(value, st=style):
        return Paragraph(escape(str(value)).replace("\n", "<br/>"), st)

    story = [
        p(project.name, heading),
        p("CAD ANALİZ DOĞRULAMASI", heading),
        p(f"{len(project.pages)} kat / plan ve {len(project.rooms)} geometrik mahal adayı."),
        Spacer(1, 14),
        p(
            "Bu rapor kaynak DXF çizgisinden üretilen sınırları ve notlarla karşılaştırmayı gösterir. Sınırlar, kapı/pencere düşümleri ve yükseklik bölgeleri henüz kullanıcı tarafından onaylanmamıştır. Aday sayısı algılama doğruluk yüzdesi veya kesin keşif miktarı değildir."
        ),
        Spacer(1, 12),
        p(
            "Birim bilgisi olmayan alan notları aynen korunur; m² varsayımı yapılmaz. Farklı duvar yükseklikleri tek değere indirgenmez. Malzeme seçimi ve fiyat onayı yapılmadığı için bu raporda yapım maliyeti yoktur."
        ),
        Spacer(1, 16),
    ]

    def tab(headers, data, widths):
        t = Table(
            [[p(v) for v in headers]] + [[p(v) for v in row] for row in data],
            colWidths=[usable * w / sum(widths) for w in widths],
            repeatRows=1,
            hAlign="LEFT",
        )
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E9E2F6")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F6F8FC")]),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#E3E6EF")),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ]
            )
        )
        story.extend([t, Spacer(1, 10)])

    tab(
        ["Kat", "Mahal adayı", "Açıklık adayı", "Etiketsiz bölge", "Durum"],
        [
            (
                pg.name,
                sum(r.page == i for r in project.rooms),
                len(pg.analysis.get("opening_proposals", [])),
                len(pg.analysis.get("unlabeled_candidates", [])),
                "Görsel kontrol gerekli",
            )
            for i, pg in enumerate(project.pages)
        ],
        [20, 17, 17, 17, 29],
    )
    story.append(p("Kaynak dosyaları proje kaydında korunur."))
    append_pdf(story, project, p, tab, heading, usable)

    def header(c, d):
        c.saveState()
        c.setFillColor(colors.HexColor("#EFEBF8"))
        c.roundRect(30, height - 61, width - 60, 38, 10, fill=1, stroke=0)
        c.drawImage(str(assets / "brand.png"), 39, height - 55, 28, 28, mask="auto")
        c.setFillColor(colors.HexColor("#655089"))
        c.setFont("TallyBold", 11)
        c.drawString(78, height - 46, "TallyBeam")
        c.setFont("TallyBody", 8)
        c.drawRightString(width - 40, height - 45, "ADAY SINIRLAR / KONTROL BEKLİYOR")
        c.setFont("TallyBody", 7)
        c.drawString(33, 20, VERSION + " · Kaynak ve geometri karşılaştırması")
        c.drawRightString(width - 33, 20, str(d.page))
        c.restoreState()

    SimpleDocTemplate(
        str(path),
        pagesize=landscape(A4),
        leftMargin=32,
        rightMargin=32,
        topMargin=80,
        bottomMargin=38,
        title=project.name + " - CAD analizi",
        author=project.firm,
    ).build(story, onFirstPage=header, onLaterPages=header)
