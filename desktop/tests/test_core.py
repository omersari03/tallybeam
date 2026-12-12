import unittest, tempfile, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from domain import *
from engine import load_dxf, load_pdf, detect_rooms, get_scale
from reports import pdf_report, xlsx_report


class CoreTests(unittest.TestCase):
    def project(self):
        pg = PlanPage(name="Kat", factor=1, scale_confirmed=True, width=10, height=10)
        r = Room(name="Salon", polygon=[[0, 0], [4, 0], [4, 5], [0, 5]], confirmed=True, openings_reviewed=True)
        p = Project(height=2.8, door_height=2.1, pages=[pg], rooms=[r])
        return p, r, pg

    def test_l_polygon(self):
        p = [[0, 0], [7, 0], [7, 3], [4, 3], [4, 5], [0, 5]]
        self.assertEqual(area(p), 29)
        self.assertEqual(perimeter(p), 24)

    def test_indents_and_extensions(self):
        rect = [[0, 0], [4, 0], [4, 5], [0, 5]]
        self.assertAlmostEqual(area(rectangle_change(rect, 0, 1, 1, 0.5, True)), 19.5)
        self.assertAlmostEqual(perimeter(rectangle_change(rect, 0, 1, 1, 0.5, True)), 19)
        self.assertAlmostEqual(area(rectangle_change(rect, 0, 1, 1, 0.5, False)), 20.5)
        # Corner notch correctly preserves the original perimeter.
        self.assertAlmostEqual(perimeter(rectangle_change(rect, 0, 0, 1, 1, True)), 18)
        with self.assertRaises(ValueError):
            rectangle_change(rect, 0, 3.5, 2, 1)
        with self.assertRaises(ValueError):
            rectangle_change(rect, 0, 0, 4, 6)
        self.assertFalse(simple_polygon([[0, 0], [4, 0], [4, 4], [2, 2], [2, 0], [0, 4]]))

    def test_net_and_material_labor(self):
        p, r, pg = self.project()
        o = Opening(width=0.9, height=2.1, point=[0, 1])
        pg.openings = [o]
        r.opening_ids = [o.id]
        r.finishes = [Assignment("Parke", asdict(Material(name="Parke", price=100, labor=20, waste=10)))]
        m = measure(p, r)
        self.assertAlmostEqual(m["wall"], 48.51)
        self.assertAlmostEqual(m["skirt"], 17.1)
        row = cost_rows(p)[0]
        self.assertEqual(row["order"], 22)
        self.assertEqual(row["material_total"], 2200)
        self.assertEqual(row["labor_total"], 400)
        self.assertEqual(row["total"], 2600)
        p.contingency = 5
        p.vat = 20
        self.assertEqual(totals(p)["total"], 3276)

    def test_partial_tile_window_intersection(self):
        p, r, pg = self.project()
        pg.openings = [Opening(kind="Pencere", width=1.2, height=1.5, sill=0.9)]
        r.opening_ids = [pg.openings[0].id]
        r.finishes = [Assignment("Duvar seramiği", asdict(Material()))]
        r.tile_height = 1.2
        self.assertAlmostEqual(measure(p, r)["tile"], 21.24)
        pg.openings[0].sill = None
        self.assertIsNone(measure(p, r)["tile"])

    def test_unknown_height_not_zero(self):
        p, r, pg = self.project()
        p.height = None
        self.assertIsNone(measure(p, r)["wall"])
        self.assertEqual(measure(p, r)["area"], 20)

    def test_unknown_opening_does_not_inflate_tile(self):
        p, r, pg = self.project()
        pg.openings = [Opening(kind="Pencere", width=1.2, height=None)]
        r.opening_ids = [pg.openings[0].id]
        r.finishes = [Assignment("Duvar seramiği", asdict(Material()))]
        self.assertIsNone(measure(p, r)["tile"])
        self.assertIsNone(cost_rows(p)[0]["net"])

    def test_unknown_scale(self):
        p, r, pg = self.project()
        pg.factor = None
        self.assertIsNone(measure(p, r)["area"])

    def test_persist_library_snapshots(self):
        p, r, pg = self.project()
        with tempfile.TemporaryDirectory() as tmp:
            lib = Library(Path(tmp) / "db.sqlite")
            m = lib.list()[0]
            m.price = 50
            lib.save(m)
            r.finishes = [Assignment("Parke", asdict(m))]
            m.price = 80
            lib.save(m)
            self.assertEqual(cost_rows(p)[0]["price"], 50)
            path = Path(tmp) / "p.metraj"
            save_project(path, p)
            loaded = load_project(path)
            self.assertEqual(totals(p), totals(loaded))
            lib.db.close()

    def test_file_engines(self):
        base = Path(__file__).parents[1] / "examples"
        pg = load_dxf(base / "Ornek_L_Plan.dxf")[0]
        rooms = detect_rooms(pg, 0)
        self.assertEqual(len(rooms), 6)
        self.assertAlmostEqual(sum(area(r.polygon) for r in rooms), 99)
        self.assertEqual(len(pg.openings), 1)
        pages = load_pdf(base / "Ornek_L_Plan.pdf")
        rooms = detect_rooms(pages[0], 0)
        self.assertEqual(len(rooms), 6)
        self.assertAlmostEqual(sum(area(r.polygon) * pages[0].factor ** 2 for r in rooms), 99, places=3)

    def test_report_exports(self):
        import pdfplumber
        import zipfile

        p, r, pg = self.project()
        r.finishes = [Assignment("Parke", asdict(Material(name="Parke", price=750, labor=120, waste=8)))]
        p.vat = 20
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.pdf"
            b = Path(tmp) / "a.xlsx"
            pdf_report(a, p)
            xlsx_report(b, p)
            with pdfplumber.open(a) as reader:
                self.assertGreaterEqual(len(reader.pages), 4)
                self.assertIn("GENEL", reader.pages[0].extract_text())
                self.assertIn("TallyBeam", reader.pages[0].extract_text())
            with zipfile.ZipFile(b) as z:
                self.assertIn("xl/worksheets/sheet2.xml", z.namelist())
                self.assertIn(b"ROUND", z.read("xl/worksheets/sheet2.xml"))

    def test_scale_text_ambiguity(self):
        self.assertEqual(get_scale("OLCEK 1/50"), 50)
        self.assertIsNone(get_scale("1/50 detay 1/20"))

    def test_turkish_price_input(self):
        self.assertEqual(parse_number("1.250,50"), 1250.5)
        self.assertEqual(parse_number("1,250.50"), 1250.5)
        self.assertEqual(parse_number("750,25"), 750.25)
        self.assertEqual(parse_number("750.25"), 750.25)
        for value in ["nan", "inf", "", "1,2,3"]:
            with self.assertRaises(ValueError):
                parse_number(value)

    def test_shared_door_unlink_preserves_neighbor(self):
        p, r, pg = self.project()
        other = Room(name="Hol", polygon=[[4, 0], [6, 0], [6, 5], [4, 5]], openings_reviewed=True)
        p.rooms.append(other)
        door = Opening(point=[4, 2], width=0.9, height=2.1)
        pg.openings = [door]
        r.opening_ids = [door.id]
        other.opening_ids = [door.id]
        before = measure(p, other)["wall"]
        update_openings_for_room(p, r, [])
        self.assertEqual(other.opening_ids, [door.id])
        self.assertEqual(measure(p, other)["wall"], before)
        self.assertEqual(len(pg.openings), 1)
        self.assertFalse(r.opening_ids)

    def test_shared_door_dimension_change_requires_neighbor_review(self):
        import copy

        p, r, pg = self.project()
        other = Room(name="Hol", polygon=[[4, 0], [6, 0], [6, 5], [4, 5]], openings_reviewed=True)
        p.rooms.append(other)
        door = Opening(point=[4, 2], width=0.9, height=2.1)
        pg.openings = [door]
        r.opening_ids = [door.id]
        other.opening_ids = [door.id]
        edited = copy.deepcopy(door)
        edited.width = 1.2
        update_openings_for_room(p, r, [edited])
        self.assertFalse(other.openings_reviewed)
        self.assertTrue(r.openings_reviewed)
        self.assertAlmostEqual(measure(p, other)["openings"], 2.52)

    def test_invalid_door_edit_is_atomic(self):
        import copy

        p, r, pg = self.project()
        door = Opening(point=[0, 1], width=0.9, height=2.1)
        pg.openings = [door]
        r.opening_ids = [door.id]
        edited = copy.deepcopy(door)
        edited.height = 0
        with self.assertRaises(ValueError):
            update_openings_for_room(p, r, [edited])
        self.assertEqual(pg.openings[0].height, 2.1)

    def test_redrawn_boundary_reassociates_openings(self):
        p, r, pg = self.project()
        door = Opening(point=[4, 2], width=0.9, height=2.1)
        pg.openings = [door]
        associate_openings(p, r)
        self.assertIn(door.id, r.opening_ids)
        r.polygon = [[0, 0], [2, 0], [2, 5], [0, 5]]
        associate_openings(p, r)
        self.assertNotIn(door.id, r.opening_ids)
        self.assertFalse(r.openings_reviewed)

    def test_duplicate_room_names_have_separate_cost_identity(self):
        import copy

        p, r, pg = self.project()
        r.finishes = [Assignment("Parke", asdict(Material(name="Parke", price=100)))]
        other = copy.deepcopy(r)
        other.id = ident()
        p.rooms.append(other)
        rows = cost_rows(p)
        self.assertEqual(len({x["room_id"] for x in rows}), 2)

    def test_extra_cost_edit_and_remove_recalculates(self):
        p, r, pg = self.project()
        p.extras = [dict(name="Nakliye", group="Diğer giderler", unit="iş", net=2, price=2500, labor_price=0, waste=0)]
        self.assertEqual(totals(p)["base"], 5000)
        p.extras[0]["net"] = 3
        self.assertEqual(totals(p)["base"], 7500)
        p.extras.clear()
        self.assertEqual(totals(p)["base"], 0)

    def test_backup_preserves_previous_project(self):
        p, r, pg = self.project()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "proje.metraj"
            p.name = "Önceki"
            save_project(path, p)
            p.name = "Sonraki"
            save_project(path, p)
            self.assertEqual(load_project(path).name, "Sonraki")
            self.assertEqual(load_project(str(path) + ".bak").name, "Önceki")

    def test_invalid_scale_in_saved_file_rejected(self):
        p, r, pg = self.project()
        pg.factor = 0
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "proje.metraj"
            save_project(path, p)
            with self.assertRaises(ValueError):
                load_project(path)

    def test_material_validation_and_snapshot_roundtrip(self):
        with self.assertRaises(ValueError):
            validate_material(Material(price=-1))
        with self.assertRaises(ValueError):
            validate_material(Material(unit="yanlış"))
        with self.assertRaises(ValueError):
            validate_material(Material(waste=101))

    def test_negative_deductions_not_priced_as_credit(self):
        p, r, pg = self.project()
        r.extra_skirt_deduct = 100
        r.finishes = [Assignment("Süpürgelik", asdict(Material(unit="m", price=100)))]
        self.assertIsNone(cost_rows(p)[0]["net"])
        self.assertGreater(totals(p)["missing"], 0)

    def test_room_repeat_applies_once_to_cost(self):
        p, r, pg = self.project()
        r.repeat = 3
        r.finishes = [Assignment("Parke", asdict(Material(price=100, waste=10, labor=20)))]
        row = cost_rows(p)[0]
        self.assertEqual(row["net"], 60)
        self.assertEqual(row["order"], 66)
        self.assertEqual(row["total"], 7800)


if __name__ == "__main__":
    unittest.main(verbosity=2)
