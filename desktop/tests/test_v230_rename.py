"""TallyBeam rename: existing data stays reachable and shared files stay private."""

from pathlib import Path
import os, sys, tempfile, unittest, zipfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1]))
import domain as d
from cad_analysis import room_name
from paths import data_root
from trace_links import make_link, parse_link
from PIL import Image

APP = Path(__file__).parents[1]


class DataFolderTests(unittest.TestCase):
    def root(self, local, chosen=""):
        with patch.dict(os.environ, {"LOCALAPPDATA": str(local), "TALLYBEAM_DATA_DIR": chosen}):
            return data_root()

    def test_existing_profile_is_kept_and_new_users_get_the_new_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp)
            self.assertEqual(self.root(local), local / "TallyBeam")
            (local / "OmerMetrajData").mkdir()
            self.assertEqual(self.root(local), local / "OmerMetrajData")
            self.assertEqual(self.root(local, str(local / "x")), local / "x")

    def test_links_in_previously_exported_reports_still_open(self):
        old = "maskmetraj://select?project=C%3A%5CProjeler%5Cbina.metraj&id=" + "a" * 32 + "&kind=room"
        self.assertEqual(parse_link(old)["path"], "C:\\Projeler\\bina.metraj")
        self.assertEqual(make_link("C:\\Projeler\\bina.metraj", "a" * 32), old)


class PrivacyTests(unittest.TestCase):
    def test_saved_project_keeps_the_drawing_name_but_not_its_folder(self):
        for source in ("C:\\Users\\kişi\\Masaüstü\\plan.dxf", "/home/kisi/plan.dxf", "plan.dxf", ""):
            with self.subTest(source=source), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "p.metraj"
                project = d.Project(pages=[d.PlanPage(name="Kat", width=1, height=1, source_path=source)])
                d.save_project(path, project)
                self.assertEqual(d.load_project(path).pages[0].source_path, "plan.dxf" if source else "")
                self.assertEqual(project.pages[0].source_path, source, "Saving must not change the open project")

    def test_bundled_projects_contain_no_local_paths_or_preparer(self):
        self.assertEqual(d.Project().firm, "")
        for path in (APP / "examples").glob("*.metraj"):
            with self.subTest(path=path.name), zipfile.ZipFile(path) as archive:
                text = archive.read("project.json").decode("utf-8")
                self.assertNotRegex(text, r"(?i)[a-z]:\\\\|/home/|Users")


class ExampleTests(unittest.TestCase):
    def test_three_floor_example(self):
        project = d.load_project(APP / "examples" / "Ornek_Uc_Kat.metraj")
        self.assertEqual([page.name for page in project.pages], ["Zemin kat", "1. kat", "2. kat"])
        self.assertEqual([sum(r.page == i for r in project.rooms) for i in range(3)], [5, 6, 6])
        self.assertFalse(any(r.confirmed for r in project.rooms))

    def test_turkish_commercial_room_names(self):
        for text in ("OFİS", "Ofis 2", "DÜKKAN", "KİLER"):
            self.assertEqual(room_name(text), text)
        self.assertIsNone(room_name("OFİSLER KATI"))

    def test_icon_has_every_windows_size(self):
        with Image.open(APP / "assets" / "brand.ico") as icon:
            self.assertTrue({(n, n) for n in (16, 24, 32, 48, 256)} <= icon.info["sizes"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
