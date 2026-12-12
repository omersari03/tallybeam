import copy, json, math, tempfile, unittest, sys, zipfile
from pathlib import Path
from datetime import date

sys.path.insert(0, str(Path(__file__).parents[1]))
from domain import Project, save_project, load_project, Room, PlanPage, Opening, measure, Assignment, Material
from dataclasses import asdict
import building as b
import building_io as io
from building_reports import pdf_report, xlsx_report, quantity_groups


class BuildingTests(unittest.TestCase):
    def make(self, kind, params, system=b.SYSTEMS[0]):
        p = Project()
        e = b.create_element(
            kind, params=params, floor="Zemin", system=system, source={"description": "Statik proje / poz 12"}
        )
        b.state(p)["elements"].append(e)
        return p, e

    def quantities(self, p, e):
        return {x["base_code"]: x["net"] for x in b.evaluate(p, e)["rows"]}

    def price(self, p, e):
        b.approve(p, e)
        for row in b.evaluate(p, e)["rows"]:
            r = b.blank_rate(row["code"], row["kind"], row["unit"], p.currency)
            r.update(
                price=100,
                labor=20,
                equipment=5,
                waste=10,
                source="Test teklifi",
                date=date.today().isoformat(),
                confirmed=True,
            )
            b.state(p)["rates"][row["code"]] = r

    def close_scope(self, p):
        rows = b.all_rows(p)
        for g in b.GROUPS:
            b.set_scope(
                p, g, "complete" if any(r["group"] == g for r in rows) else "excluded", "Test kapsamında bulunmuyor"
            )
        b.state(p)["cost"]["confirmed"] = True

    def test_excavation_fill_and_lean(self):
        for kind, params, expected in [
            ("excavation", dict(area=100, depth=1.8), 180),
            ("fill", dict(area=100, thickness=0.3), 30),
            ("lean", dict(area=120, thickness=0.1), 12),
        ]:
            p, e = self.make(kind, params)
            self.assertAlmostEqual(self.quantities(p, e)[kind], expected)

    def test_foundation_concrete_and_side_form(self):
        p, e = self.make("foundation", dict(area=100, thickness=0.65, perimeter=40))
        self.assertEqual(self.quantities(p, e), {"foundation": 65, "foundation_form": 26})

    def test_column_concrete_and_form(self):
        p, e = self.make("column", dict(area=0.12, perimeter=1.4, height=3, repeat=10))
        q = self.quantities(p, e)
        self.assertAlmostEqual(q["column"], 3.6)
        self.assertAlmostEqual(q["column_form"], 42)

    def test_beam_does_not_recount_slab_volume(self):
        p, e = self.make("beam", dict(length=5, width=0.3, beam_depth=0.6, slab_thickness=0.15))
        q = self.quantities(p, e)
        self.assertAlmostEqual(q["beam"], 0.675)
        self.assertAlmostEqual(q["beam_form"], 6)

    def test_invalid_beam_depth_rejected(self):
        p, e = self.make("beam", dict(length=5, width=0.3, beam_depth=0.1, slab_thickness=0.15))
        with self.assertRaises(ValueError):
            b.evaluate(p, e)

    def test_slab_form_requires_explicit_beam_deduction(self):
        p, e = self.make("slab", dict(area=100, thickness=0.15))
        self.assertTrue(b.evaluate(p, e)["issues"])
        e["params"]["form_deduction"] = 12
        self.assertEqual(self.quantities(p, e), {"slab": 15, "slab_form": 88})

    def test_shear_and_masonry_openings(self):
        for kind in ("shear", "masonry"):
            p, e = self.make(kind, dict(length=10, height=3, thickness=0.2, openings=6))
            self.assertAlmostEqual(self.quantities(p, e)[kind], 4.8)
        self.assertEqual(
            self.quantities(*self.make("shear", dict(length=10, height=3, thickness=0.2, openings=6)))["shear_form"], 48
        )

    def test_stair_volume(self):
        p, e = self.make("stairs", dict(width=1.2, thickness=0.15, rise=0.17, tread=0.3, steps=16, landing_volume=0.36))
        expected = 1.2 * 0.15 * 16 * math.hypot(0.17, 0.3) + 16 * 0.17 * 0.3 * 1.2 / 2 + 0.36
        self.assertAlmostEqual(self.quantities(p, e)["stairs"], expected)

    def test_rebar_diameter_count_cut_length(self):
        p, e = self.make("rebar", dict(diameter=16, length=6, count=20))
        self.assertAlmostEqual(self.quantities(p, e)["rebar"], 189.40033789962223)

    def test_rebar_unknown_diameter_never_estimated(self):
        p, e = self.make("rebar", dict(length=6, count=20))
        self.assertTrue(b.evaluate(p, e)["issues"])
        self.assertIsNone(b.all_rows(p)[0]["net"])
        with self.assertRaises(ValueError):
            b.approve(p, e)

    def test_steel_and_light_steel_use_schedule_mass(self):
        for kind, system in [("steel", b.SYSTEMS[1]), ("light_steel", b.SYSTEMS[2])]:
            p, e = self.make(kind, dict(length=120, mass_per_m=2.7), system)
            self.assertAlmostEqual(self.quantities(p, e)[kind], 324)

    def test_plate_density_and_thickness(self):
        p, e = self.make("plate", dict(area=0.12, thickness=0.01, density=7850))
        self.assertAlmostEqual(self.quantities(p, e)["plate"], 9.42)

    def test_roof_uses_surface_area(self):
        p, e = self.make("roof", dict(area=120, slope=30))
        q = self.quantities(p, e)
        self.assertAlmostEqual(q["roof"], 120 / math.cos(math.pi / 6))
        self.assertEqual(q["roof"], q["roof_insulation"])

    def test_roof_invalid_slope(self):
        for angle in (-1, 80, 90):
            p, e = self.make("roof", dict(area=120, slope=angle))
            with self.assertRaises(ValueError):
                b.evaluate(p, e)

    def test_mep_vertical_and_parallel_lengths(self):
        p, e = self.make("cable", dict(length=50, vertical=6, runs=3))
        self.assertEqual(self.quantities(p, e)["cable"], 168)
        p, e = self.make("pipe", dict(length=50, vertical=6))
        self.assertEqual(self.quantities(p, e)["pipe"], 56)

    def test_remaining_templates(self):
        for kind, params, expected in [
            ("waterproof", {"area": 40}, 40),
            ("bolts", {"count": 10}, 10),
            ("fixture", {"count": 5}, 5),
            ("plaster", {"area": 40, "faces": 2}, 80),
            ("screed", {"area": 40, "thickness": 0.05}, 2),
            ("insulation", {"area": 40}, 40),
            ("drywall", {"area": 40, "faces": 2}, 80),
            ("joinery", {"area": 20}, 20),
            ("gutter", {"length": 25}, 25),
            ("quantity", {"quantity": 0}, 0),
        ]:
            p, e = self.make(kind, params)
            self.assertAlmostEqual(next(iter(self.quantities(p, e).values())), expected)
        p, e = self.make("facade", dict(area=50))
        self.assertEqual(self.quantities(p, e), {"facade_insulation": 50, "facade_cover": 50})

    def test_negative_nonfinite_fractional_count_rejected(self):
        for params in [dict(count=-1), dict(count=float("nan")), dict(count=1.5), dict(count=True)]:
            p, e = self.make("fixture", params)
            with self.assertRaises(ValueError):
                b.evaluate(p, e)

    def test_deduction_cannot_exceed_quantity(self):
        p, e = self.make("foundation", dict(area=10, thickness=0.2, perimeter=10, deduction=3))
        with self.assertRaises(ValueError):
            b.evaluate(p, e)

    def test_defaults_once_and_floor_exception(self):
        p, e = self.make("column", dict(area=0.12, perimeter=1.4))
        b.state(p)["defaults"]["*|column"] = {"height": 3}
        self.assertAlmostEqual(self.quantities(p, e)["column"], 0.36)
        b.state(p)["defaults"]["Zemin|column"] = {"height": 4}
        self.assertAlmostEqual(self.quantities(p, e)["column"], 0.48)
        e["params"]["height"] = 5
        self.assertAlmostEqual(self.quantities(p, e)["column"], 0.6)

    def test_default_edit_invalidates_approval(self):
        p, e = self.make("column", dict(area=0.12, perimeter=1.4))
        b.state(p)["defaults"]["*|column"] = {"height": 3}
        b.approve(p, e)
        self.assertTrue(b.is_approved(p, e))
        b.state(p)["defaults"]["*|column"]["height"] = 4
        self.assertFalse(b.is_approved(p, e))

    def test_source_and_quantity_edit_invalidates_approval(self):
        p, e = self.make("fixture", dict(count=10))
        b.approve(p, e)
        e["source"]["description"] = "Başka proje"
        self.assertFalse(b.is_approved(p, e))

    def test_unknown_scale_blocks_approval(self):
        p, e = self.make("fixture", dict(count=1))
        e["source"]["scale_pending"] = True
        with self.assertRaises(ValueError):
            b.approve(p, e)

    def test_unapproved_quantity_never_enters_cost(self):
        p, e = self.make("fixture", dict(count=10))
        self.price(p, e)
        e["approved_hash"] = ""
        self.assertEqual(b.summary(p)["base"], 0)
        self.assertIsNone(b.summary(p)["total"])

    def test_price_components_and_fire(self):
        p, e = self.make("fixture", dict(count=10))
        self.price(p, e)
        r = b.all_rows(p)[0]
        self.assertEqual(
            (r["order"], r["material_total"], r["labor_total"], r["equipment_total"], r["waste_total"], r["total"]),
            (11, 1100, 200, 50, 100, 1350),
        )

    def test_missing_price_and_explicit_zero_differ(self):
        p, e = self.make("fixture", dict(count=10))
        self.price(p, e)
        rate = b.state(p)["rates"]["fixture"]
        rate["equipment"] = None
        self.assertIsNone(b.all_rows(p)[0]["total"])
        rate["equipment"] = 0
        self.assertEqual(b.all_rows(p)[0]["total"], 1300)

    def test_currency_unit_source_date_controls(self):
        p, e = self.make("fixture", dict(count=10))
        self.price(p, e)
        original = copy.deepcopy(b.state(p)["rates"]["fixture"])
        for key, value in [("currency", "EUR"), ("unit", "kg"), ("source", ""), ("date", ""), ("confirmed", False)]:
            b.state(p)["rates"]["fixture"] = dict(original, **{key: value})
            self.assertIsNone(b.all_rows(p)[0]["total"])

    def test_overhead_profit_tax_and_incomplete_total(self):
        p, e = self.make("fixture", dict(count=10))
        self.price(p, e)
        c = b.state(p)["cost"]
        c.update(general_percent=10, site_fixed=100, profit_percent=20, vat_percent=20)
        self.assertIsNone(b.summary(p)["total"])
        self.close_scope(p)
        s = b.summary(p)
        self.assertEqual((s["general"], s["profit"], s["tax"], s["total"]), (135, 317, 380.4, 2282.4))

    def test_scope_changes_cannot_leave_false_complete_state(self):
        p, e = self.make("fixture", dict(count=10))
        self.price(p, e)
        self.close_scope(p)
        self.assertIsNotNone(b.summary(p)["total"])
        e["params"]["count"] = 11
        b.approve(p, e)
        self.assertIsNone(b.summary(p)["total"])

    def test_empty_scope_cannot_be_claimed_complete(self):
        p = Project()
        b.set_scope(p, b.GROUPS[0], "complete")
        self.assertTrue(any("metraj yok" in x for x in b.checklist(p)))

    def test_exclusion_needs_reason(self):
        with self.assertRaises(ValueError):
            b.set_scope(Project(), b.GROUPS[0], "excluded", "")

    def test_project_roundtrip_and_v1_migration(self):
        p, e = self.make("steel", dict(length=10, mass_per_m=20), b.SYSTEMS[1])
        self.price(p, e)
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "p.metraj"
            save_project(file, p)
            loaded = load_project(file)
            self.assertEqual(b.all_rows(loaded)[0]["total"], b.all_rows(p)[0]["total"])
            self.assertTrue(b.is_approved(loaded, b.state(loaded)["elements"][0]))
            from dataclasses import asdict

            data = asdict(Project())
            data.pop("construction")
            legacy = Path(tmp) / "old.metraj"
            with zipfile.ZipFile(legacy, "w") as z:
                z.writestr("project.json", json.dumps({"version": 1, "project": data}))
            self.assertEqual(b.state(load_project(legacy))["elements"], [])

    def test_saved_source_document_is_embedded_and_hash_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "schedule.csv"
            source.write_text("kind;name;count\nfixture;Priz;10\n")
            p = Project()
            doc = io.register_document(p, source, "Metraj cetveli", "Zemin")
            b.state(p)["documents"].append(doc)
            out = Path(tmp) / "p.metraj"
            save_project(out, p)
            loaded = load_project(out)
            stored = Path(b.state(loaded)["documents"][0]["stored_path"])
            self.assertEqual(stored.read_bytes(), source.read_bytes())

    def test_duplicate_document_and_element_prevented(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "a.csv"
            source.write_text("a;b\n1;2")
            p = Project()
            d = io.register_document(p, source, "Metraj cetveli", "Zemin")
            b.state(p)["documents"].append(d)
            with self.assertRaises(ValueError):
                io.register_document(p, source, "Metraj cetveli", "Zemin")
        e = b.create_element(
            "fixture",
            params={"count": 1},
            floor="Zemin",
            source={"document_id": "d", "handle": "1", "description": "Poz"},
        )
        io.append_elements(p, [e])
        with self.assertRaises(ValueError):
            io.append_elements(p, [copy.deepcopy(e)])

    def test_schedule_import_preserves_unknowns_and_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.csv"
            path.write_text(
                "kind;name;floor;diameter;length;count\nrebar;P1;Zemin;16;6;20\nrebar;P2;Zemin;;4;10\n",
                encoding="utf-8",
            )
            p = Project()
            doc = io.register_document(p, path, "Metraj cetveli", "Zemin")
            elements = io.import_schedule(path, p, doc)
            self.assertEqual(len(elements), 2)
            self.assertTrue(b.evaluate(p, elements[1])["issues"])
            self.assertFalse(elements[0]["approved_hash"])

    def test_csv_does_not_evaluate_formula_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.csv"
            path.write_text("kind;name;count\nfixture;=2+2;10\n")
            p = Project()
            doc = io.register_document(p, path, "Metraj cetveli", "Zemin")
            self.assertEqual(io.import_schedule(path, p, doc)[0]["name"], "=2+2")

    def test_dxf_units_nested_void_and_line_length(self):
        import ezdxf

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.dxf"
            d = ezdxf.new()
            d.units = 5
            m = d.modelspace()
            m.add_lwpolyline([(0, 0), (1000, 0), (1000, 1000), (0, 1000)], close=True, dxfattribs={"layer": "QTO_slab"})
            m.add_lwpolyline(
                [(200, 200), (300, 200), (300, 300), (200, 300)], close=True, dxfattribs={"layer": "QTO_slab"}
            )
            m.add_line((0, 0), (300, 400), dxfattribs={"layer": "QTO_steel"})
            d.saveas(path)
            p = Project()
            doc = io.register_document(p, path, "Statik / temel", "Zemin")
            doc["cad"] = io.read_cad(path)
            e, skipped = io.cad_elements(doc, {"QTO_slab": "slab", "QTO_steel": "steel"}, b.SYSTEMS[0])
            self.assertEqual(len(e), 2)
            slab = next(x for x in e if x["kind"] == "slab")
            steel = next(x for x in e if x["kind"] == "steel")
            self.assertAlmostEqual(slab["params"]["area"], 99)
            self.assertAlmostEqual(steel["params"]["length"], 5)

    def test_dxf_unknown_units_cannot_create_quantities(self):
        doc = {"cad": {"factor": None, "items": []}}
        with self.assertRaises(ValueError):
            io.cad_elements(doc, {}, b.SYSTEMS[0])

    def test_architectural_opening_above_wall_not_priced(self):
        pg = PlanPage(factor=1, openings=[Opening(width=1, height=4)])
        r = Room(polygon=[[0, 0], [4, 0], [4, 5], [0, 5]], opening_ids=[pg.openings[0].id])
        p = Project(height=2.8, pages=[pg], rooms=[r])
        self.assertIsNone(measure(p, r)["wall"])

    def test_export_totals_formulas_and_pdf_text(self):
        import pdfplumber
        import openpyxl

        p, e = self.make("fixture", dict(count=10))
        p.name = "=DDE_TEST"
        self.price(p, e)
        self.close_scope(p)
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "report.pdf"
            xlsx = Path(tmp) / "report.xlsx"
            pdf_report(pdf, p)
            xlsx_report(xlsx, p)
            with pdfplumber.open(pdf) as d:
                text = "\n".join(page.extract_text() or "" for page in d.pages)
                self.assertIn("BİNA METRAJI", text)
                self.assertIn("1.350,00", text)
                self.assertNotIn("TASLAK:", text)
            wb = openpyxl.load_workbook(xlsx, data_only=True)
            self.assertEqual(wb["Bina Özeti"]["B17"].value, 1350)
            self.assertEqual(wb["Metraj ve Maliyet"]["Q4"].value, 1350)
            wb.close()
            wb = openpyxl.load_workbook(xlsx, data_only=False)
            self.assertEqual(wb["Bina Özeti"]["A1"].data_type, "s")
            self.assertTrue(wb["Metraj ve Maliyet"]["N4"].value.startswith("=IF"))
            wb.close()

    def test_draft_report_total_is_not_zero(self):
        import openpyxl

        p, e = self.make("fixture", dict(count=10))
        with tempfile.TemporaryDirectory() as tmp:
            xlsx = Path(tmp) / "draft.xlsx"
            xlsx_report(xlsx, p)
            wb = openpyxl.load_workbook(xlsx, data_only=True)
            self.assertEqual(wb["Bina Özeti"]["B17"].value, "Eksikler tamamlanmalı")
            self.assertEqual(wb["Metraj ve Maliyet"]["Q4"].value, "Eksik")
            wb.close()

    def test_mixed_units_not_added_as_one_quantity(self):
        p, e = self.make("fixture", dict(count=10))
        e2 = b.create_element(
            "steel",
            params={"length": 10, "mass_per_m": 20},
            floor="Zemin",
            system=b.SYSTEMS[1],
            source={"description": "Profil listesi"},
        )
        b.state(p)["elements"].append(e2)
        self.assertEqual({g["unit"] for g in quantity_groups(b.all_rows(p))}, {"adet", "kg"})

    def test_legacy_extra_cost_migrates_once_without_loss(self):
        p = Project(extras=[dict(name="Vinç", net=2, unit="gün", price=500, labor_price=100, waste=0, group="Ekipman")])
        s = b.state(p)
        self.assertFalse(p.extras)
        self.assertEqual(len(s["elements"]), 1)
        e = s["elements"][0]
        self.assertEqual(e["group"], b.OTHER_GROUP)
        rate = s["rates"][e["rate_codes"]["custom"]]
        self.assertEqual((rate["price"], rate["labor"], rate["equipment"]), (500, 100, 0))
        self.assertEqual(len(b.state(p)["elements"]), 1)
        self.assertIsNone(b.all_rows(p)[0]["total"])
        b.approve(p, e)
        rate.update(date=date.today().isoformat(), confirmed=True)
        self.assertEqual(b.all_rows(p)[0]["total"], 1200)

    def architectural(self):
        room = Room(
            name="Salon",
            floor="Zemin",
            polygon=[[0, 0], [4, 0], [4, 5], [0, 5]],
            confirmed=True,
            openings_reviewed=True,
            finishes=[Assignment("Parke", asdict(Material(name="Parke", price=250, labor=75, waste=8)))],
        )
        return Project(pages=[PlanPage(factor=1, scale_confirmed=True)], rooms=[room]), room

    def test_architectural_price_preserved_but_requires_price_review(self):
        p, r = self.architectural()
        row = b.all_rows(p)[0]
        self.assertTrue(row["approved"])
        self.assertIsNone(row["total"])
        self.assertEqual(row["rate"]["price"], 250)
        row["rate"].update(date=date.today().isoformat(), confirmed=True)
        self.assertEqual(b.all_rows(p)[0]["total"], 6900)
        r.finishes[0].material["price"] = 300
        self.assertFalse(b.all_rows(p)[0]["rate"]["confirmed"])
        self.assertIsNone(b.all_rows(p)[0]["total"])

    def test_architectural_geometry_changes_scope_signature(self):
        p, r = self.architectural()
        first = b.scope_signature(p, b.GROUPS[2])
        r.polygon[1] = [5, 0]
        self.assertNotEqual(first, b.scope_signature(p, b.GROUPS[2]))

    def test_same_code_across_groups_does_not_mix_floor_totals(self):
        import openpyxl

        p = Project()
        for group, n in zip(b.GROUPS[:2], [3, 7]):
            e = b.create_element("quantity", floor="Zemin", params={"quantity": n}, source={"description": "Kaynak"})
            e["group"] = group
            b.state(p)["elements"].append(e)
            b.approve(p, e)
        self.assertEqual([g["approved"] for g in quantity_groups(b.all_rows(p))], [3, 7])
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "x.xlsx"
            xlsx_report(out, p)
            wb = openpyxl.load_workbook(out, data_only=False)
            self.assertIn("$B$4:$B$5,B4", wb["Kat ve İmalat"]["E4"].value)
            wb.close()
            wb = openpyxl.load_workbook(out, data_only=True)
            self.assertEqual(wb["Kat ve İmalat"]["E4"].value, 3)
            self.assertEqual(wb["Kat ve İmalat"]["E5"].value, 7)
            wb.close()

    def test_pdf_explicit_rebar_table_units_and_incomplete_row(self):
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle
        from reportlab.lib import colors

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bars.pdf"
            t = Table([["Poz", "Cap (mm)", "Boy (cm)", "Adet"], ["P1", "16", "600", "20"], ["P2", "12", "", "10"]])
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
            SimpleDocTemplate(str(path)).build([t])
            p = Project()
            doc = io.register_document(p, path, "Statik / temel", "Temel")
            elements, warnings = io.pdf_rebar_schedule(path, p, doc)
            self.assertFalse(warnings)
            self.assertEqual(len(elements), 2)
            self.assertEqual(elements[0]["params"]["length"], 6)
            self.assertAlmostEqual(self.quantities(p, elements[0])["rebar"], 189.40033789962223)
            self.assertTrue(b.evaluate(p, elements[1])["issues"])
            self.assertIn("sayfa 1", elements[0]["source"]["description"])

    def test_pdf_rebar_missing_diameter_unit_is_not_guessed(self):
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle
        from reportlab.lib import colors

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bars.pdf"
            t = Table([["Poz", "Cap", "Boy (m)", "Adet"], ["P1", "16", "6", "20"]])
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
            SimpleDocTemplate(str(path)).build([t])
            p = Project()
            doc = io.register_document(p, path, "Statik / temel", "Temel")
            elements, warnings = io.pdf_rebar_schedule(path, p, doc)
            self.assertFalse(elements)
            self.assertTrue(warnings)

    def test_cad_duplicates_reverse_direction_but_distinct_elevations_preserved(self):
        import ezdxf

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.dxf"
            d = ezdxf.new()
            d.units = 6
            m = d.modelspace()
            for start, end in [((0, 0, 0), (5, 0, 0)), ((5, 0, 0), (0, 0, 0)), ((0, 0, 3), (5, 0, 3))]:
                m.add_line(start, end, dxfattribs={"layer": "QTO_steel"})
            d.saveas(path)
            p = Project()
            doc = io.register_document(p, path, "Çelik / hafif çelik", "Çatı")
            doc["cad"] = io.read_cad(path)
            elements, skipped = io.cad_elements(doc, {"QTO_steel": "steel"}, b.SYSTEMS[1])
            self.assertEqual(len(elements), 2)
            self.assertEqual(skipped, 1)

    def test_cad_nonplanar_area_and_xref_require_review(self):
        import ezdxf

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.dxf"
            d = ezdxf.new()
            d.units = 6
            m = d.modelspace()
            m.add_polyline3d([(0, 0, 0), (5, 0, 0), (5, 5, 1), (0, 5, 0)], close=True, dxfattribs={"layer": "QTO_slab"})
            d.add_xref_def(filename="missing.dwg", name="external")
            m.add_blockref("external", (0, 0))
            d.saveas(path)
            cad = io.read_cad(path)
            self.assertFalse(any(x["mode"] == "area" for x in cad["items"]))
            self.assertTrue(any("XREF" in w for w in cad["warnings"]))

    def test_invalid_schedule_group_rejected(self):
        p, e = self.make("quantity", {"quantity": 1})
        e["group"] = "Unknown"
        with self.assertRaises(ValueError):
            b.evaluate(p, e)

    def test_unreviewed_source_warnings_block_final_total(self):
        p, e = self.make("fixture", dict(count=10))
        self.price(p, e)
        self.close_scope(p)
        b.state(p)["documents"].append({"name": "plan.dxf", "warnings": ["Okunamayan geometri"], "status": "Aday"})
        self.assertIsNone(b.summary(p)["total"])
        b.state(p)["documents"][0]["warnings_reviewed"] = True
        self.assertEqual(b.summary(p)["total"], 1350)


if __name__ == "__main__":
    unittest.main(verbosity=2)
