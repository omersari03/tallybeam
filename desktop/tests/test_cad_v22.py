"""Adversarial and metamorphic CAD tests with independently known geometry."""

from pathlib import Path
import math, random, sys, tempfile, unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1]))
import ezdxf
import cad_reader
from cad_reader import read
from cad_analysis import analyze, inferred_units
from cad_topology import node_faces
from domain import PlanPage, Room, area
from wall_network import shared_walls


def rectangle(factor=1.0, name="ODA"):
    poly = [[0, 0], [4 / factor, 0], [4 / factor, 3 / factor], [0, 3 / factor]]
    return PlanPage(
        factor=factor,
        lines=[[a, b] for a, b in zip(poly, poly[1:] + poly[:1])],
        texts=[{"text": name, "point": [1 / factor, 1 / factor]}],
    )


class CadV22Tests(unittest.TestCase):
    def read_doc(self, doc):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Örnek karmaşık çizim.dxf"
            doc.saveas(path)
            return read(path)

    def test_equal_names_at_separate_anchors_require_boundary_review(self):
        pg = rectangle()
        pg.texts.append({"text": "ODA", "point": [3, 1]})
        self.assertEqual(analyze(pg, 0), [])
        self.assertEqual(len(pg.analysis["unresolved"]), 2)

    def test_duplicate_label_same_anchor_is_one_room(self):
        pg = rectangle()
        pg.texts.append({"text": "ODA", "point": [1.001, 1]})
        self.assertEqual(len(analyze(pg, 0)), 1)

    def test_repeated_notes_do_not_prove_units(self):
        pg = rectangle(0.01)
        pg.factor = None
        pg.polygons = [{"points": [[0, 0], [400, 0], [400, 300], [0, 300]]}]
        pg.texts = [{"text": "ODA\nALAN:12m2", "point": [100 + i, 100]} for i in range(3)]
        inferred_units(pg)
        self.assertIsNone(pg.factor)

    def test_duplicate_polygons_do_not_prove_units(self):
        pg = rectangle(0.01)
        pg.factor = None
        poly = [[0, 0], [400, 0], [400, 300], [0, 300]]
        pg.polygons = [{"points": poly}, {"points": poly[1:] + poly[:1]}, {"points": list(reversed(poly))}]
        pg.texts = [{"text": "ODA\nALAN:12m2", "point": [100 + i, 100]} for i in range(3)]
        inferred_units(pg)
        self.assertIsNone(pg.factor)

    def test_conflicting_notes_block_unit_inference(self):
        pg = rectangle(0.01)
        pg.factor = None
        pg.polygons = []
        pg.texts = []
        for x in [0, 1000, 2000]:
            pg.polygons.append({"points": [[x, 0], [x + 400, 0], [x + 400, 300], [x, 300]]})
            pg.texts.append({"text": "ODA\nALAN:12m2", "point": [x + 100, 100]})
        pg.texts.append({"text": "ALAN:15m2", "point": [150, 150]})
        inferred_units(pg)
        self.assertIsNone(pg.factor)

    def test_excluded_layer_polygon_cannot_resurrect_room(self):
        pg = rectangle()
        pg.lines = []
        pg.polygons = [{"points": [[0, 0], [4, 0], [4, 3], [0, 3]], "layer": "MAHAL_ESKI"}]
        pg.analysis = {"rules": {"exclude_layers": ["MAHAL_ESKI"]}}
        self.assertEqual(analyze(pg, 0), [])

    def test_all_small_and_large_cad_units_preserve_area(self):
        for code, factor in [
            (1, 0.0254),
            (2, 0.3048),
            (4, 0.001),
            (5, 0.01),
            (6, 1.0),
            (7, 1000.0),
            (10, 0.9144),
            (14, 0.1),
            (21, 1200 / 3937),
        ]:
            with self.subTest(unit=code):
                doc = ezdxf.new()
                doc.units = code
                doc.modelspace().add_lwpolyline(
                    [(0, 0), (4 / factor, 0), (4 / factor, 3 / factor), (0, 3 / factor)], close=True
                )
                doc.modelspace().add_text("SALON", dxfattribs={"insert": (1 / factor, 1 / factor)})
                pg = self.read_doc(doc)
                rooms = analyze(pg, 0)
                self.assertAlmostEqual(pg.factor, factor, places=10)
                self.assertEqual(len(rooms), 1)
                self.assertAlmostEqual(area(rooms[0].polygon) * pg.factor**2, 12, places=5)

    def test_near_parallel_crossing_units_have_identical_topology(self):
        for factor in [0.001, 0.01, 1.0, 1000.0]:
            pg = rectangle(factor)
            pg.lines.extend([[[2 / factor, 0], [2 / factor, 3 / factor]], [[0, 1 / factor], [4 / factor, 1 / factor]]])
            faces, _ = node_faces(pg.lines, 0.001 / factor)
            self.assertEqual(len(faces), 4)
            self.assertAlmostEqual(sum(area(p) for p in faces) * factor**2, 12)

    def test_plain_extension_dictionary_is_not_clipping(self):
        doc = ezdxf.new()
        doc.units = 6
        block = doc.blocks.new("room")
        block.add_lwpolyline([(0, 0), (4, 0), (4, 3), (0, 3)], close=True)
        insert = doc.modelspace().add_blockref("room", (0, 0))
        insert.new_extension_dict().add_xrecord("ordinary_metadata")
        pg = self.read_doc(doc)
        self.assertFalse(any("kırpma" in key.casefold() for key in pg.analysis["ignored"]))

    def test_real_enabled_xclip_still_requires_review(self):
        from ezdxf.xclip import XClip

        doc = ezdxf.new()
        doc.units = 6
        block = doc.blocks.new("room")
        block.add_lwpolyline([(0, 0), (4, 0), (4, 3), (0, 3)], close=True)
        insert = doc.modelspace().add_blockref("room", (0, 0))
        clip = XClip(insert)
        clip.set_block_clipping_path([(0, 0), (2, 2)])
        clip.enable_clipping()
        pg = self.read_doc(doc)
        self.assertTrue(any("kırpma" in key.casefold() or "XCLIP" in key for key in pg.analysis["ignored"]))

    def test_disabled_clipping_does_not_create_false_warning(self):
        from ezdxf.xclip import XClip

        doc = ezdxf.new()
        doc.units = 6
        block = doc.blocks.new("room")
        block.add_lwpolyline([(0, 0), (4, 0), (4, 3), (0, 3)], close=True)
        insert = doc.modelspace().add_blockref("room", (0, 0))
        clip = XClip(insert)
        clip.set_block_clipping_path([(0, 0), (2, 2)])
        clip.disable_clipping()
        pg = self.read_doc(doc)
        self.assertFalse(any("kırpma" in key.casefold() or "XCLIP" in key for key in pg.analysis["ignored"]))

    def test_hidden_geometry_cannot_split_room(self):
        for mode in ["invisible", "off", "frozen"]:
            with self.subTest(mode=mode):
                doc = ezdxf.new()
                doc.units = 6
                doc.modelspace().add_lwpolyline([(0, 0), (4, 0), (4, 3), (0, 3)], close=True)
                doc.modelspace().add_text("SALON", dxfattribs={"insert": (1, 1)})
                layer = doc.layers.new("old")
                line = doc.modelspace().add_line((2, 0), (2, 3), dxfattribs={"layer": "old"})
                if mode == "invisible":
                    line.dxf.invisible = 1
                elif mode == "off":
                    layer.off()
                else:
                    layer.freeze()
                pg = self.read_doc(doc)
                rooms = analyze(pg, 0)
                self.assertEqual(len(rooms), 1)
                self.assertAlmostEqual(area(rooms[0].polygon), 12)

    def test_nested_mirror_rotation_anisotropic_geometry(self):
        doc = ezdxf.new()
        doc.units = 6
        inner = doc.blocks.new("inner")
        inner.add_lwpolyline([(0, 0), (4, 0), (4, 3), (0, 3)], close=True)
        inner.add_text("SALON", dxfattribs={"insert": (1, 1), "height": 0.2})
        outer = doc.blocks.new("outer")
        outer.add_blockref("inner", (1, 2), dxfattribs={"rotation": 90, "xscale": -1})
        doc.modelspace().add_blockref("outer", (20, 30), dxfattribs={"xscale": 2, "yscale": 3, "rotation": 30})
        pg = self.read_doc(doc)
        rooms = analyze(pg, 0)
        self.assertEqual(len(rooms), 1)
        self.assertAlmostEqual(area(rooms[0].polygon), 72, delta=0.015)
        self.assertTrue("/" in rooms[0].annotations["source_handles"][0])

    def test_curve_matches_known_circular_area(self):
        doc = ezdxf.new()
        doc.units = 6
        doc.modelspace().add_circle((0, 0), 2)
        doc.modelspace().add_text("SALON", dxfattribs={"insert": (0, 0)})
        pg = self.read_doc(doc)
        rooms = analyze(pg, 0)
        self.assertEqual(len(rooms), 1)
        self.assertLess(abs(area(rooms[0].polygon) - math.pi * 4), 0.01)

    def test_curve_budget_aborts_instead_of_partial_import(self):
        doc = ezdxf.new()
        doc.units = 6
        doc.modelspace().add_circle((0, 0), 2)
        with patch.object(cad_reader, "MAX_PATH_POINTS", 8, create=True):
            with self.assertRaisesRegex(ValueError, "sınırı"):
                self.read_doc(doc)

    def test_large_circular_vertices_stay_on_source_curve(self):
        doc = ezdxf.new()
        doc.units = 6
        doc.modelspace().add_circle((1000, 2000), 100)
        pg = self.read_doc(doc)
        origin = pg.analysis["source_origin"]
        for segment in pg.lines:
            for x, y in segment:
                radius = math.hypot(x + origin[0] - 1000, y + origin[1] + 2000)
                self.assertAlmostEqual(radius, 100, places=7)
        # Max sagitta has a geometric meaning independent of sample count.
        for a, b in pg.lines:
            radius = math.hypot((a[0] + b[0]) / 2 + origin[0] - 1000, (a[1] + b[1]) / 2 + origin[1] + 2000)
            self.assertLessEqual(100 - radius, 0.001001)

    def test_recursive_block_aborts_instead_of_partial_import(self):
        doc = ezdxf.new()
        doc.units = 6
        block = doc.blocks.new("recursive")
        block.add_blockref("recursive", (0, 0))
        block.add_line((0, 0), (1, 0))
        doc.modelspace().add_blockref("recursive", (0, 0))
        with self.assertRaisesRegex(ValueError, "derinliği"):
            self.read_doc(doc)

    def test_invalid_precision_or_factor_rejected(self):
        for value in [math.nan, math.inf, -1.0]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    node_faces(rectangle().lines, value)
                pg = rectangle()
                pg.factor = value
                with self.assertRaises(ValueError):
                    analyze(pg, 0)

    def test_random_duplicate_reversal_and_collinear_fragments(self):
        for seed in range(12):
            rng = random.Random(seed)
            pg = rectangle()
            for _ in range(30):
                a, b = rng.choice(pg.lines[:4])
                lo, hi = sorted([rng.random(), rng.random()])
                p = [a[k] + lo * (b[k] - a[k]) for k in range(2)]
                q = [a[k] + hi * (b[k] - a[k]) for k in range(2)]
                pg.lines.append([p, q])
                pg.lines.append([b, a])
            rng.shuffle(pg.lines)
            faces, _ = node_faces(pg.lines, 0.001)
            self.assertEqual(len(faces), 1)
            self.assertAlmostEqual(area(faces[0]), 12)

    def test_separate_floors_cannot_share_physical_wall(self):
        a = Room(page=0, polygon=[[0, 0], [4, 0], [4, 3], [0, 3]])
        b = Room(page=1, polygon=[[4, 0], [8, 0], [8, 3], [4, 3]])
        self.assertEqual(shared_walls([a, b], 1), [])

    def test_invalid_shared_wall_scale_rejected(self):
        for value in [0, -1, math.nan, math.inf]:
            with self.assertRaises(ValueError):
                shared_walls([], value)


if __name__ == "__main__":
    unittest.main(verbosity=2)
