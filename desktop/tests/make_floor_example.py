"""Build the synthetic three-floor CAD example. No real project data is used.

Output: examples/Ornek_Uc_Kat.dxf, .metraj and _Analiz.pdf
"""

from pathlib import Path
import os, sys, tempfile

PROFILE = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["TALLYBEAM_DATA_DIR"] = PROFILE.name
sys.path.insert(0, str(Path(__file__).parents[1]))
import ezdxf
from building import state
from building_io import read_cad, register_document
from cad_reporting import analysis_pdf
from domain import Project, save_project
from engine import analyse, import_plan

OUT = Path(__file__).parents[1] / "examples"
NAME = "Ornek_Uc_Kat"
WALL = 10  # half wall thickness, cm

# Room axes in cm: name, (x0, y0, x1, y1), finishes, height note.
UNIT = [
    ("SALON", (0, 0, 560, 420), "PARKE", "BOYA"),
    ("MUTFAK", (560, 0, 900, 420), "SERAMİK", "BOYA"),
    ("HOL", (0, 420, 900, 560), "PARKE", "BOYA"),
    ("YATAK ODASI", (0, 560, 400, 960), "PARKE", "BOYA"),
    ("ÇOCUK ODASI", (400, 560, 700, 960), "PARKE", "BOYA"),
    ("BANYO", (700, 560, 900, 960), "SERAMİK", "SERAMİK"),
]
GROUND = [
    ("OFİS", (0, 0, 560, 420), "SERAMİK", "BOYA"),
    ("DEPO", (560, 0, 900, 420), "SERAMİK", "BOYA"),
    ("KORİDOR", (0, 420, 900, 560), "SERAMİK", "BOYA"),
    ("SALON", (0, 560, 700, 960), "PARKE", "BOYA"),
    ("WC", (700, 560, 900, 960), "SERAMİK", "SERAMİK"),
]
FLOORS = [("ZEMİN KAT PLANI", GROUND, 300), ("1. KAT PLANI", UNIT, 280), ("2. KAT PLANI", UNIT, 280)]
DOORS = [(250, 420), (720, 420), (150, 560), (500, 560), (760, 560)]  # lower-left x, wall axis y
WINDOWS = [(150, 0, 180), (640, 0, 150), (100, 960, 150), (480, 960, 120)]


def draw():
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 5
    for name, color in [("DUVAR", 7), ("KAPI", 30), ("CAM", 140), ("YAZI", 8), ("KAT", 1), ("MOBİLYA", 9)]:
        doc.layers.add(name, color=color)
    table = doc.blocks.new("MASA")
    table.add_lwpolyline([(0, 0), (120, 0), (120, 70), (0, 70)], close=True, dxfattribs={"layer": "MOBİLYA"})
    space = doc.modelspace()
    for number, (title, rooms, height) in enumerate(FLOORS):
        ox = number * 1500

        def line(a, b, layer):
            space.add_line((ox + a[0], a[1]), (ox + b[0], b[1]), dxfattribs={"layer": layer})

        outline = [(-WALL, -WALL), (900 + WALL, -WALL), (900 + WALL, 960 + WALL), (-WALL, 960 + WALL)]
        for a, b in zip(outline, outline[1:] + outline[:1]):
            line(a, b, "DUVAR")
        for name, (x0, y0, x1, y1), floor, wall in rooms:
            x0, y0, x1, y1 = x0 + WALL, y0 + WALL, x1 - WALL, y1 - WALL
            corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            for a, b in zip(corners, corners[1:] + corners[:1]):
                line(a, b, "DUVAR")
            square = (x1 - x0) * (y1 - y0) / 10000
            # One deliberate disagreement, so the control screen has something to find.
            if number == 2 and name == "MUTFAK":
                square += 1.5
            notes = [name, f"ALAN: {square:.2f} m2".replace(".", ","), f"H: {height} cm"]
            if number == 2 and name == "SALON":
                notes[2:] = [f"GENEL H: {height} cm", "DÜŞÜK H: 240 cm"]
            notes += [f"ZEMİN: {floor}", f"DUVAR: {wall}"]
            for row, text in enumerate(notes):
                at = (ox + x0 + 25, y1 - 40 - row * 17)
                space.add_text(text, dxfattribs={"layer": "YAZI", "height": 9 if row else 12, "insert": at})
        for x, y in DOORS:
            if y == 560 and number == 0 and x == 500:
                continue
            line((x, y), (x + 90, y), "KAPI")
        for x, y, width in WINDOWS:
            inner = y + WALL if y == 0 else y - WALL
            line((x, inner), (x + width, inner), "CAM")
        space.add_blockref("MASA", (ox + 300, 120), dxfattribs={"layer": "MOBİLYA", "rotation": 15})
        space.add_text(title, dxfattribs={"layer": "KAT", "height": 24, "insert": (ox + 300, -90)})
    path = OUT / (NAME + ".dxf")
    doc.saveas(path)
    return path


def build(path):
    project = Project(
        name="ÖRNEK · Üç katlı yapay plan",
        firm="TallyBeam",
        notes="Yazılım örneği: çizim tümüyle yapaydır. Sınır, açıklık ve yükseklikler kontrol bekler; "
        "2. kat mutfağında yazılı alan bilerek geometriden farklıdır.",
    )
    document = register_document(project, path, "Mimari", "Örnek bina")
    document["cad"] = read_cad(path)
    document["warnings"] = document["cad"]["warnings"]
    pages = import_plan(path)
    for index, page in enumerate(pages):
        rooms = analyse(page, index)
        for room in rooms:
            room.floor = page.name
        project.rooms.extend(rooms)
    project.pages.extend(pages)
    document["status"] = f"{len(pages)} sayfa · mimari kontrol"
    state(project)["documents"].append(document)
    return project


if __name__ == "__main__":
    example = build(draw())
    save_project(OUT / (NAME + ".metraj"), example)
    (OUT / (NAME + ".metraj.bak")).unlink(missing_ok=True)
    analysis_pdf(OUT / (NAME + "_Analiz.pdf"), example)
    for page in example.pages:
        count = sum(room.floor == page.name for room in example.rooms)
        proposals = page.analysis.get("opening_proposals", [])
        blank = page.analysis.get("unlabeled_candidates", [])
        print(page.name, page.factor, count, len(proposals), len(blank), page.warnings, page.analysis.get("unresolved"))
