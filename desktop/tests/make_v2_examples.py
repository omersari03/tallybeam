"""Deterministic demonstration data; amounts and prices are not a construction quote."""

from pathlib import Path
from datetime import date
import csv, sys

sys.path.insert(0, str(Path(__file__).parents[1]))
from domain import Project, save_project
import building as b
import building_io as bio
from building_reports import pdf_report

base = Path(__file__).parents[1] / "examples"
base.mkdir(exist_ok=True)


def write_csv(name, headers, rows):
    with (base / name).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(headers)
        writer.writerows(rows)


write_csv(
    "Donati_Cetveli.csv",
    ["kind", "name", "floor", "system", "diameter", "length", "count", "source"],
    [["rebar", "ÖRNEK P01", "Zemin", "Betonarme", 16, 6, 20, "Kesim boyu kanca/bindirme dahil örnek"]],
)
write_csv(
    "Celik_Profil_Cetveli.csv",
    ["kind", "name", "floor", "system", "length", "mass_per_m", "rate_code", "source"],
    [
        [
            "steel",
            "ÖRNEK ana kiriş",
            "1. Kat",
            "Çelik konstrüksiyon",
            12,
            20,
            "ORNEK_PROFIL",
            "Örnek kg/m; gerçek üretici cetvelini kullanın",
        ],
        ["light_steel", "ÖRNEK panel profili", "2. Kat", "Hafif çelik", 120, 2.7, "ORNEK_HAFIF_PROFIL", "Örnek değer"],
    ],
)
write_csv(
    "Genel_Metraj_Cetveli.csv",
    ["kind", "name", "floor", "group", "unit", "quantity", "rate_code", "source"],
    [
        [
            "quantity",
            "ÖRNEK nakliye",
            "Proje geneli",
            b.OTHER_GROUP,
            "iş",
            1,
            "ORNEK_NAKLIYE",
            "Gerçek cetvelinizle değiştirin",
        ]
    ],
)
write_csv(
    "Birim_Fiyat_Cetveli.csv",
    ["code", "name", "unit", "currency", "price", "labor", "equipment", "waste", "source", "date"],
    [
        [
            "ORNEK_PROFIL",
            "ÖRNEK ürün fiyatı",
            "kg",
            "TL",
            100,
            20,
            5,
            10,
            "YAZILIM TESTİ; piyasa fiyatı değildir",
            date.today().isoformat(),
        ]
    ],
)

p = Project(
    name="ÖRNEK V2 · Üç yapı sistemi",
    firm="TallyBeam",
    notes="YAZILIM TEST PROJESİ. Miktarlar, profil ağırlıkları, fiyatlar ve oranlar temsilidir. Bu dosya bir yapının statik projesi veya gerçek yapım teklifi değildir.",
)
s = b.state(p)
s["systems"] = list(b.SYSTEMS)
fixtures = [
    ("excavation", "Temel kazısı", "Temel", dict(area=120, depth=1.5)),
    ("lean", "Grobeton", "Temel", dict(area=120, thickness=0.1)),
    ("foundation", "Radye temel", "Temel", dict(area=120, thickness=0.5, perimeter=44)),
    ("waterproof", "Temel yalıtımı", "Temel", dict(area=150)),
    ("fill", "Sıkışmış dolgu", "Temel", dict(area=35, thickness=0.4)),
    ("column", "12 adet kolon", "Zemin", dict(area=0.12, perimeter=1.4, height=2.85, repeat=12)),
    ("beam", "Kirişler", "Zemin", dict(length=50, width=0.3, beam_depth=0.6, slab_thickness=0.15)),
    ("slab", "Zemin üstü döşeme", "Zemin", dict(area=115, thickness=0.15, form_deduction=15)),
    ("rebar", "P01 temel donatısı", "Temel", dict(diameter=16, length=6, count=120)),
    ("shear", "Perde", "Zemin", dict(length=8, height=2.85, thickness=0.2, openings=2)),
    (
        "stairs",
        "Düz kollu merdiven",
        "Zemin",
        dict(width=1.2, thickness=0.15, rise=0.17, tread=0.3, steps=16, landing_volume=0.36),
    ),
    ("steel", "Ana çelik profiller", "1. Kat", dict(length=90, mass_per_m=20)),
    ("plate", "Bağlantı levhaları", "1. Kat", dict(area=1.5, thickness=0.01, density=7850)),
    ("bolts", "Bağlantı takımları", "1. Kat", dict(count=120)),
    ("light_steel", "Panel profilleri", "2. Kat", dict(length=240, mass_per_m=2.7)),
    ("drywall", "Panel kaplama", "2. Kat", dict(area=100, faces=2)),
    ("masonry", "Gazbeton duvar", "Zemin", dict(length=35, height=2.8, thickness=0.15, openings=12)),
    ("plaster", "İç sıva", "Zemin", dict(area=86, faces=2)),
    ("screed", "Şap", "Zemin", dict(area=105, thickness=0.05)),
    ("insulation", "Zemin yalıtımı", "Zemin", dict(area=105)),
    ("joinery", "Dış doğrama", "Zemin", dict(area=18)),
    ("roof", "Çatı kaplaması", "Çatı", dict(area=140, slope=30)),
    ("gutter", "Oluk ve inişler", "Çatı", dict(length=48)),
    ("facade", "Cephe katmanları", "Cephe", dict(area=210)),
    ("cable", "Elektrik güzergâhı", "Zemin", dict(length=80, vertical=15, runs=3)),
    ("pipe", "Mekanik hat", "Zemin", dict(length=50, vertical=12)),
    ("fixture", "Tesisat cihazları", "Zemin", dict(count=20)),
]
headers = ["kind", "name", "floor", "system", "source"] + list(b.FIELDS) + ["repeat"]
source_rows = []
for kind, name, floor, params in fixtures:
    system = (
        b.SYSTEMS[1]
        if kind in ("steel", "plate", "bolts")
        else b.SYSTEMS[2] if kind in ("light_steel", "drywall") else b.SYSTEMS[0]
    )
    data = dict(kind=kind, name=name, floor=floor, system=system, source="Temsili yazılım örneği", **params)
    source_rows.append([data.get(key, "") for key in headers])
write_csv("V2_Demo_Bina_Cetveli.csv", headers, source_rows)
doc = bio.register_document(p, base / "V2_Demo_Bina_Cetveli.csv", "Metraj cetveli", "Örnek bina")
doc["warnings_reviewed"] = True
doc["status"] = "Örnek cetvel · 27 eleman"
s["documents"].append(doc)
elements = bio.import_schedule(base / "V2_Demo_Bina_Cetveli.csv", p, doc)
bio.append_elements(p, elements)
for e in elements:
    b.approve(p, e)
    for row in b.evaluate(p, e)["rows"]:
        rate = b.blank_rate(row["code"], "ÖRNEK " + row["kind"], row["unit"], p.currency)
        rate.update(
            price=100,
            labor=20,
            equipment=5,
            waste=10,
            source="YAZILIM TESTİ; piyasa fiyatı değildir",
            date=date.today().isoformat(),
            confirmed=True,
        )
        s["rates"][row["code"]] = rate
s["cost"].update(general_percent=5, site_fixed=1000, profit_percent=10, vat_percent=0, confirmed=True)
for group in b.GROUPS:
    b.set_scope(p, group, "complete", "Yalnız yazılım örneğinde tanımlanan kalemler")
save_project(base / "V2_Demo_Bina.metraj", p)
pdf_report(base / "V2_Ornek_Rapor.pdf", p)
# Explicit layer geometry fixture for CAD upload and visual review.
import ezdxf

drawing = ezdxf.new()
drawing.units = 6
m = drawing.modelspace()
for layer, points in [
    ("QTO_foundation", [(0, 0), (12, 0), (12, 10), (0, 10)]),
    ("QTO_slab", [(15, 0), (27, 0), (27, 10), (15, 10)]),
    ("QTO_slab", [(18, 2), (19, 2), (19, 4), (18, 4)]),
]:
    m.add_lwpolyline(points, close=True, dxfattribs={"layer": layer})
for x in (0, 4, 8, 12):
    for y in (15, 20):
        m.add_lwpolyline(
            [(x, y), (x + 0.3, y), (x + 0.3, y + 0.4), (x, y + 0.4)], close=True, dxfattribs={"layer": "QTO_column"}
        )
m.add_line((15, 15), (21, 15), dxfattribs={"layer": "QTO_steel"})
m.add_line((15, 17), (21, 17), dxfattribs={"layer": "QTO_light_steel"})
drawing.saveas(base / "V2_Ornek_Katmanlar.dxf")
print("Templates, embedded-source V2 project, PDF report and CAD fixture created.")
print("Formula templates:", len(b.SPECS), "Example elements:", len(elements), "Example total:", b.summary(p)["total"])
