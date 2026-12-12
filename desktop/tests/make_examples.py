from pathlib import Path
import ezdxf
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

ROOT = Path(__file__).parents[1]
out = ROOT / "examples"
out.mkdir(exist_ok=True)
rooms = [
    ("SALON", [(0, 0), (7, 0), (7, 3), (4, 3), (4, 5), (0, 5)], (1, 1)),
    ("MUTFAK", [(7, 0), (11, 0), (11, 3), (7, 3)], (8, 1)),
    ("BANYO", [(7, 3), (11, 3), (11, 5), (7, 5)], (8, 4)),
    ("YATAK ODASI", [(0, 5), (4, 5), (4, 9), (0, 9)], (1, 6)),
    ("HOL", [(4, 3), (7, 3), (7, 9), (4, 9)], (4.5, 6)),
    ("ODA", [(7, 5), (11, 5), (11, 9), (7, 9)], (8, 6)),
]
doc = ezdxf.new("R2010")
doc.header["$INSUNITS"] = 6
ms = doc.modelspace()
doc.layers.add("MAHAL")
for name, pts, txt in rooms:
    ms.add_lwpolyline(pts, close=True, dxfattribs={"layer": "MAHAL"})
    ms.add_text(name, dxfattribs={"insert": txt, "height": 0.22})
block = doc.blocks.new("DOOR_90x210")
block.add_line((0, 0), (0.9, 0))
ms.add_blockref("DOOR_90x210", (4, 4))
doc.saveas(out / "Ornek_L_Plan.dxf")
pdfmetrics.registerFont(TTFont("D", str(ROOT / "assets" / "DejaVuSans.ttf")))
c = canvas.Canvas(str(out / "Ornek_L_Plan.pdf"), pagesize=landscape(A3))
c.setFont("D", 12)
c.drawString(60, 760, "ÖRNEK PLAN — Ölçek 1/50 — Toplam 99 m²")
sc = 72 / 0.0254 / 50
for name, pts, txt in rooms:
    p = c.beginPath()
    p.moveTo(60 + pts[0][0] * sc, 70 + pts[0][1] * sc)
    for x, y in pts[1:]:
        p.lineTo(60 + x * sc, 70 + y * sc)
    p.close()
    c.drawPath(p)
    c.drawString(60 + txt[0] * sc, 70 + txt[1] * sc, name)
c.save()
