"""Portable PDF and XLSX report exporters used by the Windows application."""

from pathlib import Path
from datetime import datetime
from xml.sax.saxutils import escape
from domain import VERSION
from reports import fmt
import building as b


def quantity_groups(rows):
    groups = {}
    for row in rows:
        key = (row["floor"], row["group"], row["code"], row["unit"])
        value = groups.setdefault(
            key, dict(floor=key[0], group=key[1], code=key[2], unit=key[3], name=row["kind"], approved=0.0, pending=0.0)
        )
        if row["net"] is not None:
            value["approved" if row["approved"] else "pending"] += row["net"]
    return list(groups.values())


def pdf_report(path, project):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak

    assets = Path(__file__).parent / "assets"
    pdfmetrics.registerFont(TTFont("TallyBody", str(assets / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("TallyBold", str(assets / "DejaVuSans-Bold.ttf")))
    rows = b.all_rows(project)
    s = b.summary(project, rows)
    state = b.state(project)
    width, height = landscape(A4)
    usable = width - 64
    style = ParagraphStyle("text", fontName="TallyBody", fontSize=8.2, leading=12, textColor=colors.HexColor("#34415A"))
    title = ParagraphStyle("title", parent=style, fontName="TallyBold", fontSize=17, leading=23, spaceAfter=12)
    heading = ParagraphStyle(
        "heading", parent=style, fontName="TallyBold", fontSize=12, leading=17, spaceBefore=8, spaceAfter=8
    )

    def p(text, st=style):
        return Paragraph(escape(str(text)).replace("\n", "<br/>"), st)

    story = []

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
        story.append(t)
        story.append(Spacer(1, 12))

    def header(canvas, doc):
        canvas.setFillColor(colors.HexColor("#EFEBF8"))
        canvas.roundRect(30, height - 61, width - 60, 38, 10, fill=1, stroke=0)
        canvas.drawImage(str(assets / "brand.png"), 39, height - 55, width=28, height=28, mask="auto")
        canvas.setFont("TallyBold", 11)
        canvas.setFillColor(colors.HexColor("#655089"))
        canvas.drawString(78, height - 46, "TallyBeam · " + VERSION)
        canvas.setFont("TallyBody", 8)
        canvas.drawRightString(width - 40, height - 45, "TASLAK" if s["issues"] else "KULLANICI ONAYLI KAPSAM")
        canvas.setFont("TallyBody", 7)
        canvas.setFillColor(colors.HexColor("#7A8293"))
        canvas.drawString(33, 20, datetime.now().strftime("%d.%m.%Y %H:%M") + " · " + VERSION)
        canvas.drawRightString(width - 33, 20, str(doc.page))

    story.extend(
        [
            p(project.name, title),
            p("BİNA METRAJI VE YAPIM MALİYETİ", heading),
            p(
                "Hazırlayan: "
                + (project.firm or "—")
                + "  |  Para birimi: "
                + project.currency
                + "  |  Sistem: "
                + " / ".join(state["systems"])
            ),
            Spacer(1, 12),
        ]
    )
    if project.notes:
        story.extend([p(project.notes), Spacer(1, 10)])
    if s["issues"]:
        story.append(
            p(
                f"TASLAK: {len(s['issues'])} kontrol bekliyor. Eksik/onaysız kalemler hesaplanan alt toplama dahil değildir. Bu değer tam bina maliyeti olarak kullanılmamalıdır."
            )
        )
        story.append(Spacer(1, 10))
    summary_rows = [
        ("Malzeme (fire dahil)", s["material"]),
        ("Malzemedeki fire payı (ayrıca eklenmez)", s["waste"]),
        ("İşçilik", s["labor"]),
        ("Ekipman", s["equipment"]),
        ("Hesaplanabilen doğrudan alt toplam", s["base"]),
        ("Genel gider", s["general"]),
        ("Şantiye gideri", s["site"]),
        ("Yüklenici kârı", s["profit"]),
        ("KDV", s["tax"]),
        ("ONAYLI KAPSAM TOPLAMI", s["total"]),
    ]
    tab(
        ["Maliyet bileşeni", "Tutar"],
        [
            (name, fmt(v) + " " + project.currency if v is not None else "Eksikler nedeniyle hesaplanmadı")
            for name, v in summary_rows
        ],
        [65, 35],
    )
    story.append(
        p(
            "Malzeme = net × (1 + fire) × malzeme fiyatı. İşçilik ve ekipman = net × ilgili birim fiyat. Genel gider doğrudan maliyete; kâr doğrudan + genel + şantiye tutarına; KDV kâr dahil tutara uygulanır. Fiyatlar kullanıcı kaynağına aittir; canlı piyasa bağlantısı yoktur."
        )
    )
    story.append(PageBreak())
    story.append(p("KAPSAM VE EKSİKLER", heading))
    scope = []
    for group in b.GROUPS:
        entry = state["scope"].get(group, {})
        status = {"complete": "Onaylı", "excluded": "Kapsam dışı"}.get(entry.get("status"), "Kontrol bekliyor")
        if entry.get("signature") and entry["signature"] != b.scope_signature(project, group):
            status = "Değişiklik sonrası yeniden kontrol"
        scope.append((group, status, entry.get("reason", "")))
    tab(["İş grubu", "Durum", "Açıklama"], scope, [35, 25, 40])
    if s["issues"]:
        tab(["Kontrol gereken bilgiler"], [(issue,) for issue in s["issues"]], [100])
    excluded = [e for e in state["elements"] if e.get("excluded")]
    if excluded:
        tab(
            ["Kapsam dışı kalem", "Gerekçe"],
            [(e["floor"] + " / " + e["name"], e.get("exclusion_reason", "")) for e in excluded],
            [40, 60],
        )
    if rows:
        story.append(PageBreak())
        story.append(p("KAT VE İMALAT BAZINDA NET METRAJ", heading))
        tab(
            ["Kat / bölge", "İş grubu", "İmalat / fiyat kodu", "Onaylı net", "Kontrol bekleyen", "Birim"],
            [
                (
                    q["floor"],
                    q["group"],
                    q["name"] + " / " + q["code"],
                    fmt(q["approved"], 3),
                    fmt(q["pending"], 3),
                    q["unit"],
                )
                for q in quantity_groups(rows)
            ]
            or [("Henüz metraj yok", "", "", "", "", "")],
            [15, 20, 30, 13, 15, 7],
        )
        story.append(PageBreak())
        story.append(p("MALZEME, İŞÇİLİK VE EKİPMAN", heading))
        tab(
            ["Kat / kalem", "Ürün / fiyat tarihi", "Net / sipariş", "Malzeme", "İşçilik", "Ekipman", "Toplam"],
            [
                (
                    r["floor"] + " / " + r["room"],
                    (r.get("rate") or {}).get("name", r["kind"])
                    + "\n"
                    + (r.get("rate") or {}).get("date", "Fiyat eksik"),
                    fmt(r["net"], 3) + " / " + fmt(r["order"], 3) + " " + r["unit"],
                    fmt(r["material_total"]),
                    fmt(r["labor_total"]),
                    fmt(r["equipment_total"]),
                    fmt(r["total"]),
                )
                for r in rows
            ]
            or [("",) * 7],
            [24, 24, 16, 12, 12, 12, 14],
        )
        story.append(PageBreak())
        story.append(p("KAT / MAHAL BAZINDA DOĞRUDAN MALİYET", heading))
        story.append(
            p(
                "Tutarlar yalnız onaylı ve fiyatı tamamlanmış kalemlerin alt toplamıdır. Bekleyenler ve proje genel giderleri bu gruplara dağıtılmamıştır."
            )
        )
        for by_room in (False, True):
            tab(
                [
                    "Kat / mahal" if by_room else "Kat",
                    "Malzeme",
                    "İşçilik",
                    "Ekipman",
                    "Onaylı kısım",
                    "Bekleyen kalem",
                ],
                [
                    (
                        g["floor"] + " / " + g["name"] if by_room else g["floor"],
                        fmt(g["material"]),
                        fmt(g["labor"]),
                        fmt(g["equipment"]),
                        fmt(g["total"]),
                        g["pending"],
                    )
                    for g in b.cost_group_rows(rows, by_room)
                ],
                [35, 13, 13, 13, 16, 10],
            )
        story.append(PageBreak())
        story.append(p("BİRİM FİYAT VE FİRE CETVELİ", heading))
        prices = []
        seen = set()
        for r in rows:
            key = (r["code"], r["unit"])
            if key in seen:
                continue
            seen.add(key)
            rate = r.get("rate") or {}
            prices.append(
                (
                    r["code"] + " / " + rate.get("name", r["kind"]),
                    r["unit"],
                    "%" + fmt(rate["waste"]) if "waste" in rate else "Eksik",
                    fmt(rate.get("price")),
                    fmt(rate.get("labor")),
                    fmt(rate.get("equipment")),
                    rate.get("date", "")
                    + "\n"
                    + rate.get("source", "")
                    + "\n"
                    + (
                        "Fiyat onaylı"
                        if not b.rate_issues(rate, r["unit"], project.currency)
                        else "Fiyat kontrolü gerekli"
                    ),
                )
            )
        story.append(
            p(
                "Birim fiyatlar "
                + project.currency
                + " cinsindedir. Farklı para birimi veya birimi olan fiyatlar maliyete alınmaz. Fire yalnız malzeme sipariş miktarını artırır."
            )
        )
        story.append(Spacer(1, 8))
        tab(
            ["Kod / ürün", "Birim", "Fire", "Malzeme BF", "İşçilik BF", "Ekipman BF", "Tarih / kaynak / durum"],
            prices or [("",) * 7],
            [26, 7, 7, 11, 11, 11, 27],
        )
        story.append(PageBreak())
        story.append(p("HESAP VE KAYNAK İZİ", heading))
        tab(
            ["Kat / imalat", "Hesabın ayrıntısı", "Kaynak / fiyat kaynağı / durum"],
            [
                (
                    r["floor"] + " / " + r["room"] + "\n" + r["kind"],
                    r["formula"],
                    r["source"]
                    + "\n"
                    + (r.get("rate") or {}).get("source", "")
                    + "\n"
                    + ("; ".join(r["issues"]) if r["issues"] else "Maliyete alındı"),
                )
                for r in rows
            ]
            or [("",) * 3],
            [23, 39, 38],
        )
    if state["history"]:
        story.append(PageBreak())
        story.append(p("SON İŞLEMLER", heading))
        tab(
            ["Tarih (UTC)", "İşlem", "Kalem"],
            [(x["time"], x["action"], x["subject"]) for x in state["history"][-100:]],
            [24, 30, 46],
        )
    from cad_reporting import append_pdf

    append_pdf(story, project, p, tab, heading, usable)
    doc = SimpleDocTemplate(
        str(path),
        pagesize=landscape(A4),
        leftMargin=32,
        rightMargin=32,
        topMargin=80,
        bottomMargin=38,
        title=project.name + " - Bina metrajı",
        author=project.firm,
    )
    doc.build(story, onFirstPage=header, onLaterPages=header)


def xlsx_report(path, project, project_path=None):
    # Existing portable Windows reporting dependency. No Excel install is needed.
    import xlsxwriter

    rows = b.all_rows(project)
    s = b.summary(project, rows)
    state = b.state(project)
    groups = quantity_groups(rows)
    book = xlsxwriter.Workbook(str(path), {"strings_to_formulas": False, "strings_to_urls": False})
    cover = book.add_worksheet("Bina Özeti")
    detail = book.add_worksheet("Metraj ve Maliyet")
    byfloor = book.add_worksheet("Kat ve İmalat")
    review = book.add_worksheet("Kapsam ve Kontrol")
    title = book.add_format({"font_size": 19, "bold": True, "font_color": "#655089"})
    head = book.add_format(
        {"bold": True, "bg_color": "#E9E2F6", "text_wrap": True, "valign": "vcenter", "font_color": "#44375E"}
    )
    num = book.add_format({"num_format": "#,##0.00"})
    qty = book.add_format({"num_format": "#,##0.000"})
    pct = book.add_format({"num_format": "0.0%"})
    wrap = book.add_format({"text_wrap": True, "valign": "top"})
    for ws in [cover, detail, byfloor, review]:
        ws.hide_gridlines(2)
        ws.freeze_panes(3, 0)
        ws.set_default_row(22)
    cover.set_column("A:A", 46)
    cover.set_column("B:B", 30)
    cover.set_column("D:H", 16)
    cover.write("A1", project.name, title)
    cover.write("A2", "TallyBeam · " + VERSION)
    cover.write("A3", "Rapor durumu", head)
    cover.write("B3", "TASLAK" if s["issues"] else "Onaylı kapsam")
    cover.write("A4", "Para birimi")
    cover.write("B4", project.currency)
    values = [
        ("Malzeme (fire dahil)", "material"),
        ("İşçilik", "labor"),
        ("Ekipman", "equipment"),
        ("Doğrudan alt toplam", "base"),
        ("Genel gider oranı", None),
        ("Genel gider tutarı", "general"),
        ("Şantiye tutarı", "site"),
        ("Kâr oranı", None),
        ("Kâr tutarı", "profit"),
        ("KDV oranı", None),
        ("KDV tutarı", "tax"),
        ("ONAYLI KAPSAM TOPLAMI", "total"),
    ]
    for i, (name, key) in enumerate(values, 5):
        cover.write(i, 0, name, head if i in (8, 16) else None)
    last = max(4, len(rows) + 3)
    cover.write_formula("B6", f"=SUM('Metraj ve Maliyet'!N4:N{last})", num, s["material"])
    cover.write_formula("B7", f"=SUM('Metraj ve Maliyet'!O4:O{last})", num, s["labor"])
    cover.write_formula("B8", f"=SUM('Metraj ve Maliyet'!P4:P{last})", num, s["equipment"])
    cover.write_formula("B9", "=SUM(B6:B8)", num, s["base"])
    c = state["cost"]
    cover.write_number("B10", c["general_percent"] / 100, pct)
    cover.write_formula("B11", "=ROUND(B9*B10,2)", num, s["general"])
    cover.write_number("B12", c["site_fixed"], num)
    cover.write_number("B13", c["profit_percent"] / 100, pct)
    cover.write_formula("B14", "=ROUND((B9+B11+B12)*B13,2)", num, s["profit"])
    cover.write_number("B15", c["vat_percent"] / 100, pct)
    cover.write_formula("B16", "=ROUND((B9+B11+B12+B14)*B15,2)", num, s["tax"])
    cover.write_formula(
        "B17",
        '=IF(B3="Onaylı kapsam",SUM(B9,B11,B12,B14,B16),"Eksikler tamamlanmalı")',
        num,
        s["total"] if s["total"] is not None else "Eksikler tamamlanmalı",
    )
    cover.merge_range(
        "A20:H22",
        "Bu dosya dışa aktarma anındaki kaynak ve onay durumunu gösterir. Miktar/fiyat değişikliklerini uygulamada yapıp raporu yeniden oluşturun. Taslak rapordaki alt toplam tam bina maliyeti değildir. Fire yalnız malzeme tutarında yer alır.",
        wrap,
    )
    detail.write("A1", "METRAJ VE MALİYET", title)
    headers = [
        "Kat",
        "İş grubu",
        "Sistem",
        "Kalem / mahal",
        "Fiyat kodu",
        "Birim",
        "Net metraj",
        "Metraj onayı",
        "Fire",
        "Sipariş",
        "Malzeme BF",
        "İşçilik BF",
        "Ekipman BF",
        "Malzeme",
        "İşçilik",
        "Ekipman",
        "Toplam",
        "Durum",
        "Kaynak",
        "Fiyat tarihi",
        "Hesap",
        "Kaynak kimliği",
    ]
    detail.write_row(2, 0, headers, head)
    detail.set_row(2, 38)
    detail.set_column("A:E", 25)
    detail.set_column("F:H", 15)
    detail.set_column("I:Q", 18)
    detail.set_column("R:U", 42, wrap)
    detail.freeze_panes(3, 4)
    detail.set_column("V:V", 36, None, {"hidden": True})
    for i, r in enumerate(rows, 3):
        detail.write(i, 21, r.get("room_id") or r.get("element_id") or r["room"])
        rr = i + 1
        rate = r.get("rate") or {}
        ready = not r["issues"]
        status = "Maliyete alındı" if ready else "; ".join(r["issues"])
        detail.write_row(
            i, 0, [r["floor"], r["group"], r["system"], r["room"] + " / " + r["kind"], r["code"], r["unit"]]
        )
        if r["net"] is not None:
            detail.write_number(i, 6, r["net"], qty)
        else:
            detail.write_string(i, 6, "Eksik")
        if project_path and r.get("element_id"):
            from trace_links import make_link, transport_link

            detail.write_url(
                i,
                3,
                transport_link(make_link(project_path, r["element_id"], "room" if r.get("room_id") else "element")),
                string=r["room"] + " / " + r["kind"],
            )
        detail.write(i, 7, "Onaylı" if r["approved"] else "Kontrol")
        detail.write_number(i, 8, rate.get("waste", 0) / 100, pct)
        for col, key in [(10, "price"), (11, "labor"), (12, "equipment")]:
            if rate.get(key) is None:
                detail.write_string(i, col, "Eksik")
            else:
                detail.write_number(i, col, rate[key], num)
        detail.write(i, 17, status, wrap)
        detail.write(i, 18, r["source"] + "\nFiyat: " + rate.get("source", ""), wrap)
        detail.write(i, 19, rate.get("date", ""))
        detail.write(i, 20, r["formula"], wrap)
        formulas = [
            (
                9,
                f'=IF(ISNUMBER(G{rr}),G{rr}*(1+I{rr}),"Eksik")',
                r["net"] * (1 + rate.get("waste", 0) / 100) if r["net"] is not None else "Eksik",
            ),
            (13, f'=IF(R{rr}="Maliyete alındı",ROUND(J{rr}*K{rr},2),"Eksik")', r["material_total"]),
            (14, f'=IF(R{rr}="Maliyete alındı",ROUND(G{rr}*L{rr},2),"Eksik")', r["labor_total"]),
            (15, f'=IF(R{rr}="Maliyete alındı",ROUND(G{rr}*M{rr},2),"Eksik")', r["equipment_total"]),
            (16, f'=IF(R{rr}="Maliyete alındı",SUM(N{rr}:P{rr}),"Eksik")', r["total"]),
        ]
        for col, formula, cached in formulas:
            detail.write_formula(i, col, formula, num, cached if cached is not None else "Eksik")
        detail.set_row(i, 58)
    detail.autofilter(2, 0, max(2, len(rows) + 2), 20)
    byfloor.write("A1", "KAT VE İMALAT BAZINDA METRAJ", title)
    byfloor.write_row(2, 0, ["Kat", "İş grubu", "Kod / imalat", "Birim", "Onaylı net", "Bekleyen net"], head)
    byfloor.set_column("A:C", 32)
    byfloor.set_column("D:F", 18)
    for i, g in enumerate(groups, 3):
        byfloor.write_row(i, 0, [g["floor"], g["group"], g["code"], g["unit"]])
        rr = i + 1
        for col, label_, key in [(4, "Onaylı", "approved"), (5, "Kontrol", "pending")]:
            formula = f"=SUMIFS('Metraj ve Maliyet'!$G$4:$G${last},'Metraj ve Maliyet'!$A$4:$A${last},A{rr},'Metraj ve Maliyet'!$B$4:$B${last},B{rr},'Metraj ve Maliyet'!$E$4:$E${last},C{rr},'Metraj ve Maliyet'!$F$4:$F${last},D{rr},'Metraj ve Maliyet'!$H$4:$H${last},\"{label_}\")"
            byfloor.write_formula(i, col, formula, qty, g[key])
    review.set_column("A:A", 40)
    review.set_column("B:B", 26)
    review.set_column("C:C", 80, wrap)
    review.write("A1", "KAPSAM VE KONTROL", title)
    review.write_row(2, 0, ["İş grubu", "Durum", "Açıklama"], head)
    for i, group in enumerate(b.GROUPS, 3):
        entry = state["scope"].get(group, {})
        review.write_row(i, 0, [group, entry.get("status", "review"), entry.get("reason", "")])
    review.write(10, 0, "Bekleyen kontroller", head)
    for i, problem in enumerate(s["issues"], 11):
        review.merge_range(i, 0, i, 2, problem, wrap)
        review.set_row(i, 32)
    grouped = book.add_worksheet("Kat Mahal Maliyeti")
    grouped.hide_gridlines(2)
    grouped.freeze_panes(3, 2)
    grouped.set_column("A:C", 27)
    grouped.set_column("D:G", 20)
    grouped.write("A1", "KAT / MAHAL DOĞRUDAN MALİYET", title)
    grouped.write("A2", "Yalnız onaylı kısım; genel gider, şantiye, kâr ve KDV bu satırlara dağıtılmaz.")
    grouped.write_row(2, 0, ["Düzey", "Kat", "Mahal / kalem", "Kaynak kimliği", "Onaylı kısım", "Bekleyen kalem"], head)
    i = 3
    for by_room in (False, True):
        for g in b.cost_group_rows(rows, by_room):
            grouped.write_row(
                i, 0, ["Mahal / kalem" if by_room else "Kat", g["floor"], g["name"] if by_room else "", g["identity"]]
            )
            rr = i + 1
            formula = f"=SUMIFS('Metraj ve Maliyet'!$Q$4:$Q${last},'Metraj ve Maliyet'!$A$4:$A${last},B{rr}"
            if by_room:
                formula += f",'Metraj ve Maliyet'!$V$4:$V${last},D{rr}"
            grouped.write_formula(i, 4, formula + ")", num, g["total"])
            grouped.write_number(i, 5, g["pending"])
            i += 1
    from cad_reporting import add_xlsx

    add_xlsx(book, project, title, head, qty, wrap, project_path)
    for worksheet in book.worksheets():
        worksheet.set_row(0, 30)
    book.close()
    if project_path:
        from trace_links import finalize_xlsx_links

        finalize_xlsx_links(path)
