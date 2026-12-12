"""Regression cases for topology, provenance, unknown data and traceability."""

import unittest, tempfile, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from domain import *
from cad_topology import node_faces
from cad_analysis import *
from cad_reader import read
from wall_network import shared_walls
from trace_links import make_link, parse_link


def pg_rect(scale=1):
    poly = [[0, 0], [4 / scale, 0], [4 / scale, 3 / scale], [0, 3 / scale]]
    return PlanPage(
        factor=scale,
        lines=[[a, b] for a, b in zip(poly, poly[1:] + poly[:1])],
        texts=[{"text": "SALON\nALAN:12 m²\nGENEL H:280cm", "point": [1 / scale, 1 / scale], "handle": "A"}],
        width=4 / scale,
        height=3 / scale,
    )


class CadV21Tests(unittest.TestCase):
    def test_intersections_and_t_junctions_are_noded(self):
        pg = pg_rect()
        pg.lines.extend([[[2, 0], [2, 3]], [[0, 1], [4, 1]]])
        faces, stats = node_faces(pg.lines, 0.001)
        self.assertEqual(len(faces), 4)
        self.assertAlmostEqual(sum(area(f) for f in faces), 12)

    def test_reversed_and_collinear_duplicate_edges(self):
        pg = pg_rect()
        pg.lines.extend([[[4, 0], [0, 0]], [[1, 0], [3, 0]]])
        faces, stats = node_faces(pg.lines, 0.001)
        self.assertEqual(len(faces), 1)
        self.assertAlmostEqual(area(faces[0]), 12)
        self.assertGreater(stats["duplicates_removed"], 0)

    def test_invalid_coordinate_is_rejected(self):
        with self.assertRaises(ValueError):
            node_faces([[[0, 0], [float("nan"), 1]]], 0.001)

    def test_small_gap_virtual_closure_does_not_close_a_door(self):
        pg = pg_rect()
        pg.lines[0] = [[0.002, 0], [4, 0]]
        rs = analyze(pg, 0)
        self.assertEqual(len(rs), 1)
        self.assertTrue(rs[0].annotations["virtual_closures"])
        self.assertFalse(notes_reviewed(pg, rs[0]))
        pg = pg_rect()
        pg.lines[0] = [[0.9, 0], [4, 0]]
        self.assertEqual(analyze(pg, 0), [])

    def test_two_room_labels_are_not_silently_merged(self):
        pg = pg_rect()
        pg.texts.append({"text": "MUTFAK", "point": [3, 1]})
        self.assertEqual(analyze(pg, 0), [])
        self.assertEqual(len(pg.analysis["unresolved"]), 2)

    def test_mm_cm_and_m_produce_same_area(self):
        for f in [0.001, 0.01, 1]:
            rs = analyze(pg_rect(f), 0)
            self.assertEqual(len(rs), 1)
            self.assertAlmostEqual(area(rs[0].polygon) * f * f, 12)

    def test_l_room_retains_recess(self):
        poly = [[0, 0], [7, 0], [7, 3], [4, 3], [4, 5], [0, 5]]
        pg = PlanPage(
            factor=1,
            lines=[[a, b] for a, b in zip(poly, poly[1:] + poly[:1])],
            texts=[{"text": "SALON", "point": [1, 1]}],
        )
        rs = analyze(pg, 0)
        self.assertEqual(len(rs), 1)
        self.assertEqual(area(rs[0].polygon), 29)
        self.assertEqual(perimeter(rs[0].polygon), 24)

    def test_scattered_annotations_and_low_height_preserved(self):
        pg = pg_rect()
        pg.texts = [
            {"text": "SALON", "point": [1, 1]},
            {"text": "ALAN:12,00 m2", "point": [1, 1.5]},
            {"text": "GENEL H:251cm\nDÜŞÜK H:192cm\nZEMİN:PARKE\nDUVAR:BOYA", "point": [1, 2]},
        ]
        r = analyze(pg, 0)[0]
        self.assertTrue(r.annotations["multiple_heights"])
        self.assertIsNone(r.height)
        self.assertIn("Parke", r.annotations["finishes"])
        self.assertIn("Duvar boyası", r.annotations["finishes"])
        p = Project(pages=[pg], rooms=[r], height=2.8)
        m = measure(p, r)
        self.assertIsNone(m["wall"])
        self.assertIsNone(m["ceiling"])
        self.assertEqual(m["area"], 12)

    def test_height_profile_integrates_sloped_edges(self):
        pg = pg_rect()
        r = analyze(pg, 0)[0]
        r.annotations["multiple_heights"] = True
        r.wall_heights = [[2, 3], [3, 3], [3, 2], [2, 2]]
        p = Project(pages=[pg], rooms=[r])
        m = measure(p, r)
        self.assertAlmostEqual(m["gross"], 35)
        self.assertIsNone(m["ceiling"])
        r.wall_heights.pop()
        self.assertIsNone(measure(p, r)["wall"])

    def test_partial_tile_with_sloped_walls(self):
        pg = pg_rect()
        r = analyze(pg, 0)[0]
        r.wall_heights = [[2, 3], [3, 3], [3, 2], [2, 2]]
        r.tile_height = 2.5
        r.finishes = [Assignment("Duvar seramiği", asdict(Material()))]
        self.assertAlmostEqual(measure(Project(pages=[pg]), r)["tile"], 32.5)

    def test_unitless_area_is_not_assumed_m2(self):
        notes = parse_notes([{"text": "ALAN:24,3\nH:241", "point": [1, 1]}], 0.01)
        self.assertIsNone(notes["areas"][0]["m2"])
        self.assertEqual(notes["areas"][0]["value"], 24.3)
        self.assertTrue(notes["heights"][0]["inferred_unit"])

    def test_socket_height_not_wall_height(self):
        n = parse_notes([{"text": "PRİZİN YERDEN YÜKSEKLİĞİ: 110\n83 H:197,5"}], 0.01)
        self.assertEqual(n["heights"], [])

    def test_annotation_cannot_replace_geometry(self):
        pg = pg_rect()
        pg.texts[0]["text"] = "SALON\nALAN:19m2"
        r = analyze(pg, 0)[0]
        self.assertEqual(area(r.polygon), 12)
        self.assertTrue(any("farklı" in x for x in note_issues(pg, r)))

    def test_note_review_invalidated_by_boundary_change(self):
        pg = pg_rect()
        pg.texts[0]["text"] = "SALON\nALAN:19m2"
        r = analyze(pg, 0)[0]
        approve_notes(pg, r, "Geometri kontrol edildi.")
        self.assertTrue(notes_reviewed(pg, r))
        r.polygon[1][0] += 1
        self.assertFalse(notes_reviewed(pg, r))

    def test_shared_wall_unique_finish_faces_stay_separate(self):
        a = Room(name="A", polygon=[[0, 0], [4, 0], [4, 3], [0, 3]])
        b = Room(name="B", polygon=[[4, 0], [8, 0], [8, 3], [4, 3]])
        walls = shared_walls([a, b], 1)
        self.assertEqual(len(walls), 1)
        self.assertAlmostEqual(walls[0]["length"], 3)
        self.assertEqual(perimeter(a.polygon) + perimeter(b.polygon), 28)

    def test_parallel_wall_faces_match_with_thickness(self):
        a = Room(polygon=[[0, 0], [4, 0], [4, 3], [0, 3]])
        b = Room(polygon=[[4.2, 0], [8.2, 0], [8.2, 3], [4.2, 3]])
        walls = shared_walls([a, b], 1)
        self.assertEqual(len(walls), 1)
        self.assertAlmostEqual(walls[0]["thickness"], 0.2)

    def test_far_apart_faces_not_shared(self):
        a = Room(polygon=[[0, 0], [4, 0], [4, 3], [0, 3]])
        b = Room(polygon=[[5, 0], [9, 0], [9, 3], [5, 3]])
        self.assertEqual(shared_walls([a, b], 1), [])

    def test_explicit_internal_hole(self):
        pg = pg_rect()
        hole = [[2, 1], [3, 1], [3, 2], [2, 2]]
        pg.polygons = [dict(points=[[0, 0], [4, 0], [4, 3], [0, 3]], holes=[hole], layer="MAHAL")]
        r = analyze(pg, 0)[0]
        self.assertEqual(measure(Project(pages=[pg]), r)["area"], 11)

    def test_named_anonymous_blocks_not_counted_as_windows(self):
        pg = pg_rect()
        pg.symbols = [{"signature": "*U189", "point": [0, 1]}] * 8
        analyze(pg, 0)
        self.assertEqual(pg.openings, [])

    def test_floor_label_parser_does_not_take_room_name(self):
        self.assertEqual(floor_name("1.KAT"), "1. kat")
        self.assertEqual(floor_name("ZEMİN"), "Zemin kat")
        self.assertIsNone(floor_name("ZEMİN BANYO"))

    def test_nested_rotated_scaled_blocks_with_text(self):
        import ezdxf

        with tempfile.TemporaryDirectory() as tmp:
            doc = ezdxf.new()
            doc.units = 6
            inner = doc.blocks.new("inner")
            inner.add_lwpolyline([(0, 0), (4, 0), (4, 3), (0, 3)], close=True)
            inner.add_text("SALON", dxfattribs={"insert": (1, 1), "height": 0.2})
            outer = doc.blocks.new("outer")
            outer.add_blockref("inner", (1, 2), dxfattribs={"rotation": 90})
            doc.modelspace().add_blockref("outer", (20, 30), dxfattribs={"xscale": 2, "yscale": 2})
            path = Path(tmp) / "n.dxf"
            doc.saveas(path)
            pg = read(path)
            r = analyze(pg, 0)
            self.assertEqual(len(r), 1)
            self.assertAlmostEqual(area(r[0].polygon), 48)
            self.assertTrue("/" in r[0].annotations["source_handles"][0])

    def test_multi_insert_and_mirrored_blocks(self):
        import ezdxf

        with tempfile.TemporaryDirectory() as tmp:
            doc = ezdxf.new()
            doc.units = 6
            inner = doc.blocks.new("room")
            inner.add_lwpolyline([(0, 0), (4, 0), (4, 3), (0, 3)], close=True)
            inner.add_text("ODA A", dxfattribs={"insert": (1, 1), "height": 0.2})
            doc.modelspace().add_blockref(
                "room", (0, 0), dxfattribs={"xscale": -1, "column_count": 2, "column_spacing": 8}
            )
            path = Path(tmp) / "m.dxf"
            doc.saveas(path)
            pg = read(path)
            rooms = analyze(pg, 0)
            self.assertEqual(len(rooms), 2)
            self.assertAlmostEqual(sum(area(r.polygon) for r in rooms), 24)

    def test_room_hatch_hole_and_text_alignment(self):
        import ezdxf
        from ezdxf.enums import TextEntityAlignment

        with tempfile.TemporaryDirectory() as tmp:
            doc = ezdxf.new()
            doc.units = 6
            h = doc.modelspace().add_hatch(dxfattribs={"layer": "MAHAL"})
            h.paths.add_polyline_path([(0, 0), (4, 0), (4, 3), (0, 3)], is_closed=True, flags=1)
            h.paths.add_polyline_path([(2, 1), (3, 1), (3, 2), (2, 2)], is_closed=True, flags=0)
            doc.modelspace().add_text("SALON", dxfattribs={"height": 0.2}).set_placement(
                (1, 1), align=TextEntityAlignment.MIDDLE_CENTER
            )
            path = Path(tmp) / "h.dxf"
            doc.saveas(path)
            pg = read(path)
            rs = analyze(pg, 0)
            self.assertEqual(len(rs), 1)
            self.assertEqual(measure(Project(pages=[pg]), rs[0])["area"], 11)

    def test_unit_inference_needs_three_consistent_explicit_areas(self):
        pg = pg_rect(0.01)
        pg.factor = None
        pg.polygons = [{"points": [[0, 0], [400, 0], [400, 300], [0, 300]]}]
        inferred_units(pg)
        self.assertIsNone(pg.factor)
        for dx in (1000, 2000):
            pg.polygons.append({"points": [[dx, 0], [dx + 400, 0], [dx + 400, 300], [dx, 300]]})
            pg.texts.append({"text": "ODA A\nALAN:12 m2", "point": [dx + 100, 100]})
        inferred_units(pg)
        self.assertEqual(pg.factor, 0.01)

    def test_shared_wall_source_change_invalidates_approval(self):
        from wall_network import room_source_state
        import building as b

        pg = pg_rect()
        r = analyze(pg, 0)[0]
        p = Project(pages=[pg], rooms=[r])
        e = b.create_element(
            "masonry",
            name="Duvar",
            floor="Kat",
            params={"length": 3, "height": 2.8, "thickness": 0.2, "openings": 0},
            source={"description": "Ortak sınır", "linked_rooms": room_source_state(p, [r.id])},
        )
        b.approve(p, e)
        self.assertTrue(b.is_approved(p, e))
        r.polygon[1][0] += 1
        self.assertFalse(b.is_approved(p, e))
        self.assertTrue(b.evaluate(p, e)["issues"])

    def test_reanalysis_does_not_duplicate_accepted_opening(self):
        pg = pg_rect()
        pg.lines.append([[0, 1], [0, 2]])
        pg.line_meta = [{"type": "LINE", "layer": "wall", "handle": str(i)} for i in range(4)] + [
            {"type": "LINE", "layer": "KAPI", "handle": "door"}
        ]
        analyze(pg, 0)
        proposal = pg.analysis["opening_proposals"][0]
        op = Opening(point=proposal["point"], width=1, block="door")
        pg.openings.append(op)
        analyze(pg, 0)
        self.assertEqual(pg.analysis["opening_proposals"][0]["status"], "accepted")
        self.assertEqual(pg.analysis["opening_proposals"][0]["opening_id"], op.id)
        self.assertEqual(len(pg.openings), 1)

    def test_room_cost_groups_use_identity_not_duplicated_wc_name(self):
        import building as b

        template = {
            "floor": "Kat",
            "room": "WC",
            "material_total": 100,
            "labor_total": 20,
            "equipment_total": 0,
            "total": 120,
        }
        rows = [dict(template, room_id="a"), dict(template, room_id="b"), dict(template, room_id="a")]
        grouped = b.cost_group_rows(rows, True)
        self.assertEqual(len(grouped), 2)
        self.assertEqual([g["total"] for g in grouped], [240, 120])
        self.assertEqual(b.cost_group_rows(rows)[0]["total"], 360)

    def test_unlabeled_regions_warn_without_fabricated_room(self):
        pg = pg_rect()
        poly = [[6, 0], [8, 0], [8, 2], [6, 2]]
        pg.lines.extend([[a, b] for a, b in zip(poly, poly[1:] + poly[:1])])
        rooms = analyze(pg, 0)
        self.assertEqual(len(rooms), 1)
        self.assertEqual(len(pg.analysis["unlabeled_candidates"]), 1)
        self.assertEqual(pg.analysis["unlabeled_candidates"][0]["area_m2"], 4)

    def test_trace_link_roundtrip_and_rejections(self):
        link = make_link("C:\\Projeler\\Ömer projesi.metraj", "a" * 32)
        r = parse_link(link)
        self.assertEqual(r["path"], "C:\\Projeler\\Ömer projesi.metraj")
        for link in [
            "https://evil.test",
            "maskmetraj://select?project=x.exe&id=" + ("a" * 32) + "&kind=room",
            make_link("\\\\server\\share\\x.metraj", "b" * 32),
            make_link("../x.metraj", "c" * 32),
            "maskmetraj://select?project=x.metraj&project=y.metraj&id=" + ("a" * 32) + "&kind=room",
        ]:
            with self.assertRaises(ValueError):
                parse_link(link)

    def test_v3_roundtrip_annotations_and_profiles(self):
        pg = pg_rect()
        r = analyze(pg, 0)[0]
        r.wall_heights = [[2.8, 2.8]] * 4
        p = Project(pages=[pg], rooms=[r])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "v3.metraj"
            save_project(path, p)
            q = load_project(path)
            self.assertEqual(q.rooms[0].annotations, r.annotations)
            self.assertEqual(q.rooms[0].wall_heights, r.wall_heights)

    def test_xlsx_links_and_unknown_costs(self):
        from building_reports import xlsx_report
        import openpyxl

        pg = pg_rect()
        r = analyze(pg, 0)[0]
        p = Project(pages=[pg], rooms=[r])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.xlsx"
            xlsx_report(path, p, "C:\\Projeler\\ornek.metraj")
            book = openpyxl.load_workbook(path, data_only=True)
            sheet = book["Mahal Analizi"]
            self.assertEqual(sheet["C4"].value, 12)
            self.assertTrue(sheet["B4"].hyperlink.target.startswith("maskmetraj://select?"))
            self.assertNotEqual(book["Bina Özeti"]["B17"].value, 0)

    def test_floor_partition_vertical_and_horizontal(self):
        for dx, dy in [(10, 0), (0, 10)]:
            pg = pg_rect()
            other = pg_rect()
            pg.lines.extend([[[x + dx, y + dy] for x, y in ln] for ln in other.lines])
            pg.texts.extend(
                [
                    {"text": "ODA B", "point": [1 + dx, 1 + dy]},
                    {"text": "ZEMİN KAT", "point": [1, -1]},
                    {"text": "1.KAT", "point": [1 + dx, -1 + dy]},
                ]
            )
            pages = split_floors(pg)
            self.assertEqual(len(pages), 2)
            self.assertEqual([p.name for p in pages], ["Zemin kat", "1. kat"])
            self.assertEqual([len(analyze(p, i)) for i, p in enumerate(pages)], [1, 1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
