from pathlib import Path
from datetime import datetime
from xml.sax.saxutils import escape
from domain import *


def fmt(n, dp=2):
    if n is None:
        return "Eksik"
    return f"{n:,.{dp}f}".replace(",", "@").replace(".", ",").replace("@", ".")


def pdf_report(path, p):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Table, TableStyle, Paragraph
    from reportlab.lib.styles import ParagraphStyle

    font = Path(__file__).parent / "assets" / "DejaVuSans.ttf"
    bold = font.with_name("DejaVuSans-Bold.ttf")
    pdfmetrics.registerFont(TTFont("Body", str(font)))
    pdfmetrics.registerFont(TTFont("Bold", str(bold)))
    c = Canvas(str(path), pagesize=A4)
    c.setTitle(p.name + " – Metraj ve Maliyet")
    c.setAuthor(p.firm)
    purple = colors.HexColor("#684D9D")
    pink = colors.HexColor("#B05584")
    gray = colors.HexColor("#647084")
    page_no = 0
    width, height = A4
    problem = issues(p)
    summary = totals(p)
    current_title = ""
    current_wide = False

    text_color = colors.HexColor("#283345")

    def para(s, size=9, color=text_color):
        return Paragraph(
            escape(str(s)).replace("\n", "<br/>"),
            ParagraphStyle("p", fontName="Body", fontSize=size, leading=size * 1.45, textColor=color),
        )

    def header(title, wide=False):
        nonlocal width, height, page_no, current_title, current_wide
        current_title, current_wide = title, wide
        width, height = landscape(A4) if wide else A4
        c.setPageSize((width, height))
        page_no += 1
        for i in range(100):
            c.setFillColor(
                colors.Color(
                    (238 + (231 - 238) * i / 100) / 255,
                    (232 + (247 - 232) * i / 100) / 255,
                    (251 + (242 - 251) * i / 100) / 255,
                )
            )
            c.rect(34 + i * (width - 68) / 100, height - 118, (width - 68) / 100 + 1, 80, fill=1, stroke=0)
        logo = Path(__file__).parent / "assets" / "brand.png"
        if logo.exists():
            c.drawImage(str(logo), 44, height - 104, width=51, height=51, mask="auto", preserveAspectRatio=True)
        c.setFillColor(colors.HexColor("#61507E"))
        c.setFont("Body", 9)
        c.drawString(110, height - 58, "TallyBeam   /   " + VERSION)
        c.setFont("Bold", 18)
        c.drawString(110, height - 91, title)
        c.setFont("Body", 8)
        c.setFillColor(gray)
        c.drawString(35, 26, ((p.firm[:65] or "—") + "  /  " + datetime.now().strftime("%d.%m.%Y")))
        c.drawRightString(width - 35, 26, str(page_no))
        if problem:
            c.setFillColor(colors.HexColor("#AD4E24"))
            c.drawRightString(width - 35, height - 137, "TASLAK — Kontrol / bilgi eksikleri var")
        return height - 158

    def table(data, widths, y, headerrow=True):
        rows = [[para(x, 8) for x in row] for row in data]
        t = Table(rows, colWidths=widths, repeatRows=1 if headerrow else 0, hAlign="LEFT")
        st = [
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#DDE1E8")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F6F4F9")]),
        ]
        if headerrow:
            st.append(("BACKGROUND", (0, 0), (-1, 0), purple))
            rows[0] = [para(x, 8, colors.white) for x in data[0]]
            t = Table(rows, colWidths=widths, repeatRows=1)
        if data[-1][0] == "GENEL TOPLAM":
            st.append(("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#EFE3EF")))
        t.setStyle(TableStyle(st))
        while True:
            w, h = t.wrapOn(c, width - 70, height)
            if h <= y - 55:
                t.drawOn(c, 35, y - h)
                return y - h
            pieces = t.split(width - 70, y - 55)
            if not pieces:
                raise ValueError("Rapor satırı bir sayfaya sığmıyor. Çok uzun metni kısaltın.")
            first = pieces[0]
            _, fh = first.wrapOn(c, width - 70, height)
            first.drawOn(c, 35, y - fh)
            c.showPage()
            y = header(current_title, current_wide)
            t = pieces[1]

    y = header("GENEL BİLGİLER")
    name = para(p.name, 17)
    w, h = name.wrap(width - 75, 60)
    name.drawOn(c, 38, y - h)
    y -= h + 20
    totalarea = sum((measure(p, r)["area"] or 0) * r.repeat for r in p.rooms)
    y = table(
        [
            ["Bilgi", "Değer"],
            ["Mahal sayısı", str(len(p.rooms))],
            ["Ölçülen net zemin alanı", fmt(totalarea) + " m²"],
            ["Toplam inşaat alanı", fmt(p.building_area) + " m²" if p.building_area is not None else "Belirtilmedi"],
            ["Doğrudan maliyet", fmt(summary["base"]) + " " + p.currency],
            ["Ek gider payı (%" + fmt(p.contingency) + ")", fmt(summary["extra"]) + " " + p.currency],
            ["KDV (%" + fmt(p.vat) + ")", fmt(summary["tax"]) + " " + p.currency],
            ["GENEL TOPLAM", fmt(summary["total"]) + " " + p.currency],
        ],
        [320, width - 390],
        y,
    )
    y -= 25
    for group in ["Kaba işler", "İnce işler", "Diğer giderler"]:
        value = sum(r["total"] or 0 for r in cost_rows(p) if r["group"] == group)
        c.setFont("Body", 10)
        c.setFillColor(gray)
        c.drawString(40, y, group)
        c.drawRightString(width - 40, y, fmt(value) + " " + p.currency)
        y -= 22
    notes = "Malzeme = net miktar × (1 + fire/100) × birim fiyat. İşçilik = net miktar × işçilik fiyatı. Ek gider doğrudan maliyete, KDV ek gider dahil tutara uygulanır. Yuvarlama her maliyet bileşeninde iki ondalıktır."
    if p.notes:
        notes += "\n" + p.notes
    par = para(notes, 9)
    _, h = par.wrap(width - 80, 160)
    par.drawOn(c, 40, max(45, y - h - 10))
    c.showPage()
    if problem:
        for start in range(0, len(problem), 20):
            y = header("KONTROL GEREKEN BİLGİLER")
            table([["Açıklama"]] + [[x] for x in problem[start : start + 20]], [width - 70], y)
            c.showPage()
    rows = cost_rows(p)
    for start in range(0, max(1, len(rows)), 13):
        y = header("METRAJ VE MALİYET DETAYI", True)
        data = [
            [
                "Kat / Mahal",
                "İmalat / Malzeme",
                "Net",
                "Birim",
                "Fire %",
                "Sipariş",
                "Birim fiyat",
                "İşçilik birim",
                "Malzeme",
                "İşçilik",
                "Toplam",
            ]
        ]
        for r in rows[start : start + 13]:
            data.append(
                [
                    r["floor"] + "\n" + r["room"],
                    r["kind"] + "\n" + r["material"],
                    fmt(r["net"]),
                    r["unit"],
                    fmt(r["waste"]),
                    fmt(r["order"]),
                    fmt(r["price"]),
                    fmt(r["labor_price"]),
                    fmt(r["material_total"]),
                    fmt(r["labor_total"]),
                    fmt(r["total"]),
                ]
            )
        widths = [100, 128, 47, 34, 38, 49, 58, 57, 60, 60, 71]
        scale = (width - 70) / sum(widths)
        table(data, [x * scale for x in widths], y)
        c.showPage()
    for start in range(0, len(p.rooms), 14):
        y = header("NET METRAJIN HESABI", True)
        data = [
            [
                "Mahal",
                "Zemin m²",
                "Çevre m",
                "Brüt duvar m²",
                "Boşluk m²",
                "Net duvar m²",
                "Seramik m²",
                "Boya m²",
                "Süpürgelik m",
            ]
        ]
        for r in p.rooms[start : start + 14]:
            m = measure(p, r)
            data.append(
                [r.name]
                + [
                    fmt(m[k] * r.repeat if m[k] is not None else None)
                    for k in ["area", "perimeter", "gross", "openings", "wall", "tile", "paint", "skirt"]
                ]
            )
        table(data, [150] + [(width - 220) / 8] * 8, y)
        c.showPage()
    for idx, pg in enumerate(p.pages):
        y = header("PLAN ÜZERİNDE GÖRSEL KONTROL")
        w = width - 80
        h = y - 80
        factor = min(w / max(pg.width, 1), h / max(pg.height, 1))
        ox = 40
        oy = y - pg.height * factor
        if pg.image and Path(pg.image).exists():
            c.drawImage(pg.image, ox, oy, width=pg.width * factor, height=pg.height * factor)
        else:
            c.setStrokeColor(colors.HexColor("#9EA4AF"))
            c.setLineWidth(0.3)
            for a, b in pg.lines:
                c.line(
                    ox + a[0] * factor,
                    oy + (pg.height - a[1]) * factor,
                    ox + b[0] * factor,
                    oy + (pg.height - b[1]) * factor,
                )
        for i, r in enumerate(x for x in p.rooms if x.page == idx):
            c.setStrokeColor(purple if r.confirmed else pink)
            c.setLineWidth(1.2)
            path = c.beginPath()
            for j, (x, z) in enumerate(r.polygon):
                (path.moveTo if j == 0 else path.lineTo)(ox + x * factor, oy + (pg.height - z) * factor)
            path.close()
            c.drawPath(path)
            cx = sum(pt[0] for pt in r.polygon) / len(r.polygon)
            cy = sum(pt[1] for pt in r.polygon) / len(r.polygon)
            c.setFillColor(purple)
            c.setFont("Body", 8)
            c.drawString(ox + cx * factor, oy + (pg.height - cy) * factor, r.name[:25])
        c.showPage()
    c.save()


def xlsx_report(path, p):
    import xlsxwriter

    rows = cost_rows(p)
    book = xlsxwriter.Workbook(path, {"strings_to_formulas": False, "strings_to_urls": False})
    summary = book.add_worksheet("Özet")
    sheet = book.add_worksheet("Metraj ve Maliyet")
    review = book.add_worksheet("Kontrol")
    for s in [summary, sheet, review]:
        s.hide_gridlines(2)
    header = book.add_format(
        {"bold": True, "bg_color": "#684D9D", "font_color": "white", "text_wrap": True, "valign": "vcenter"}
    )
    num = book.add_format({"num_format": "#,##0.00"})
    pct = book.add_format({"num_format": "0.0%"})
    title = book.add_format({"bold": True, "font_size": 17, "font_color": "#684D9D"})
    summary.write("A1", p.name, title)
    summary.set_column("A:A", 35)
    summary.set_column("B:B", 25)
    labels = ["Doğrudan maliyet", "Ek gider oranı", "Ek gider tutarı", "KDV oranı", "KDV tutarı", "Genel toplam"]
    for i, label in enumerate(labels, 3):
        summary.write(i, 0, label)
    t = totals(p)
    last = len(rows) + 2
    summary.write_formula("B4", f"=SUM('Metraj ve Maliyet'!N3:N{max(3,last)})", num, t["base"])
    summary.write_number("B5", p.contingency / 100, pct)
    summary.write_formula("B6", "=ROUND(B4*B5,2)", num, t["extra"])
    summary.write_number("B7", p.vat / 100, pct)
    summary.write_formula("B8", "=ROUND((B4+B6)*B7,2)", num, t["tax"])
    summary.write_formula("B9", "=B4+B6+B8", num, t["total"])
    summary.write("A12", "Para birimi")
    summary.write("B12", p.currency)
    summary.write("A14", "Rapor durumu")
    summary.write("B14", "TASLAK" if issues(p) else "Kontroller tamamlandı")
    headings = [
        "Proje",
        "Kat",
        "Mahal",
        "İmalat",
        "Malzeme",
        "Birim",
        "Net metraj",
        "Fire",
        "Sipariş",
        "Malzeme birim fiyat",
        "İşçilik birim fiyat",
        "Malzeme tutarı",
        "İşçilik tutarı",
        "Toplam",
    ]
    sheet.write_row(1, 0, headings, header)
    sheet.set_row(1, 40)
    sheet.set_column(0, 4, 23)
    sheet.set_column(5, 5, 9)
    sheet.set_column(6, 13, 18)
    sheet.freeze_panes(2, 3)
    for i, r in enumerate(rows, 2):
        sheet.write_row(i, 0, [r["project"], r["floor"], r["room"], r["kind"], r["material"], r["unit"]])
        rr = i + 1
        if r["net"] is None:
            sheet.write(i, 6, "Eksik")
        else:
            sheet.write_number(i, 6, r["net"], num)
        sheet.write_number(i, 7, r["waste"] / 100, pct)
        sheet.write_number(i, 9, r["price"], num)
        sheet.write_number(i, 10, r["labor_price"], num)
        for col, form, key in [
            (8, f'=IF(ISNUMBER(G{rr}),G{rr}*(1+H{rr}),"Eksik")', "order"),
            (11, f'=IF(ISNUMBER(I{rr}),ROUND(I{rr}*J{rr},2),"Eksik")', "material_total"),
            (12, f'=IF(ISNUMBER(G{rr}),ROUND(G{rr}*K{rr},2),"Eksik")', "labor_total"),
            (13, f'=IF(AND(ISNUMBER(L{rr}),ISNUMBER(M{rr})),L{rr}+M{rr},"Eksik")', "total"),
        ]:
            sheet.write_formula(i, col, form, num, r[key] if r[key] is not None else "Eksik")
    sheet.autofilter(1, 0, max(1, len(rows) + 1), 13)
    review.set_column("A:A", 95)
    review.write("A1", "Kontrol gereken bilgiler", header)
    for i, s in enumerate(issues(p), 1):
        review.write(i, 0, s)
    book.close()
