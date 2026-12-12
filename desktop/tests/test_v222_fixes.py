"""Regression tests for the 2.2.2 maintenance fixes."""

from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch
import os, sys, tempfile, time, unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np

import domain
from domain import Project, PlanPage, Room, Assignment, Material, cost_rows, issues, save_project, load_project


def reference_boundary_edges(region):
    """The original per-pixel implementation, kept as an oracle."""
    edges = {}
    yy, xx = np.nonzero(region)
    for y, x in zip(yy, xx):
        for a, b, dx, dy in [
            ((x, y), (x + 1, y), 0, -1),
            ((x + 1, y), (x + 1, y + 1), 1, 0),
            ((x + 1, y + 1), (x, y + 1), 0, 1),
            ((x, y + 1), (x, y), -1, 0),
        ]:
            nx, ny = x + dx, y + dy
            if nx < 0 or ny < 0 or ny >= region.shape[0] or nx >= region.shape[1] or not region[ny, nx]:
                edges[a] = b
    return edges


class RasterBoundaryTests(unittest.TestCase):
    def test_vectorised_edges_match_original_scan_exactly(self):
        from engine import region_boundary_edges

        rng = np.random.default_rng(7)
        for shape in [(1, 1), (3, 5), (17, 11), (40, 40)]:
            for density in (0.2, 0.5, 0.9):
                region = rng.random(shape) < density
                with self.subTest(shape=shape, density=density):
                    expected = reference_boundary_edges(region)
                    actual = region_boundary_edges(region)
                    self.assertEqual(actual, expected)
                    # Ring tracing starts from the first inserted key.
                    self.assertEqual(list(actual), list(expected))

    def test_empty_region(self):
        from engine import region_boundary_edges

        self.assertEqual(region_boundary_edges(np.zeros((4, 4), bool)), {})


class CacheCleanupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.patch = patch("domain.ROOT", self.root)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def folder(self, owner=None, age=0.0):
        path = self.root / "cache" / domain.ident()
        path.mkdir(parents=True)
        (path / "preview.png").write_bytes(b"x")
        if owner is not None:
            (path / domain.CACHE_OWNER_FILE).write_text(str(owner), encoding="ascii")
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))
        return path

    def test_new_cache_dir_records_owner(self):
        path = domain.new_cache_dir()
        self.assertEqual((path / domain.CACHE_OWNER_FILE).read_text(encoding="ascii"), str(os.getpid()))

    def test_only_abandoned_folders_are_removed(self):
        week = 8 * 24 * 3600
        own = self.folder(os.getpid(), week)  # running owner
        dead_old = self.folder(999999999, 2 * 24 * 3600)  # owner gone, past grace
        dead_new = self.folder(999999999, 60)  # owner gone, within grace
        legacy_old = self.folder(None, week)
        legacy_new = self.folder(None, 3600)
        with patch("domain._process_alive", side_effect=lambda pid: pid == os.getpid()):
            removed = domain.clean_cache()
        self.assertEqual(removed, 2)
        self.assertTrue(own.exists())
        self.assertFalse(dead_old.exists())
        self.assertTrue(dead_new.exists())
        self.assertFalse(legacy_old.exists())
        self.assertTrue(legacy_new.exists())

    def test_missing_cache_folder_is_not_an_error(self):
        self.assertEqual(domain.clean_cache(), 0)

    def test_current_process_is_alive(self):
        self.assertTrue(domain._process_alive(os.getpid()))
        self.assertFalse(domain._process_alive(0))


def unit_mismatch_project():
    material = asdict(Material(name="Hatalı", unit="m", price=10.0))
    room = Room(
        name="Salon",
        polygon=[[0, 0], [4, 0], [4, 3], [0, 3]],
        confirmed=True,
        openings_reviewed=True,
        finishes=[Assignment(kind="Parke", material=material)],
    )
    page = PlanPage(factor=1.0, scale_confirmed=True, width=10, height=10)
    return Project(pages=[page], rooms=[room])


class UnitMismatchTests(unittest.TestCase):
    def test_wrong_finish_unit_is_a_row_issue_not_a_crash(self):
        p = unit_mismatch_project()
        rows = cost_rows(p)
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["total"])
        self.assertIn("m² olmalı", rows[0]["issue"])
        self.assertTrue(any("m² olmalı" in item for item in issues(p)))

    def test_building_rows_and_summary_survive(self):
        import building as b

        p = unit_mismatch_project()
        rows = b.all_rows(p)
        arch = [r for r in rows if r.get("room_id")]
        self.assertTrue(any("m² olmalı" in issue for issue in arch[0]["issues"]))
        self.assertIsNone(arch[0]["total"])
        self.assertIsNone(b.summary(p, rows)["total"])


class SaveSourceWithoutExtensionTests(unittest.TestCase):
    def test_project_with_extensionless_source_saves_and_loads(self):
        import building as b, building_io as io

        with tempfile.TemporaryDirectory() as tmp, patch("domain.ROOT", Path(tmp)):
            source = Path(tmp) / "cetvel"
            source.write_text("kind;quantity\nquantity;5\n", encoding="utf-8")
            p = Project()
            doc = io.register_document(p, source, "Metraj cetveli", "Zemin")
            b.state(p)["documents"].append(doc)
            out = Path(tmp) / "p.metraj"
            save_project(out, p)
            loaded = load_project(out)
            stored = Path(b.state(loaded)["documents"][0]["stored_path"])
            self.assertEqual(stored.suffix, ".bin")
            self.assertEqual(stored.read_bytes(), source.read_bytes())


class FloorNamingTests(unittest.TestCase):
    def test_floor_names_are_normalised(self):
        from cad_analysis import floor_name

        self.assertEqual(floor_name("BODRUM KAT PLANI"), "Bodrum kat")
        self.assertEqual(floor_name("Çatı Kat"), "Çatı kat")
        self.assertEqual(floor_name("ASMA"), "Asma kat")
        self.assertEqual(floor_name("2. BODRUM KAT"), "2. bodrum kat")
        self.assertEqual(floor_name("ZEMIN KAT PLANI"), "Zemin kat")


if __name__ == "__main__":
    unittest.main()
