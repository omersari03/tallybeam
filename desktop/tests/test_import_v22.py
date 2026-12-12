"""Windows adversarial import and saved-project integrity regressions.

All fixtures are local generated files. OCR is stubbed for deterministic image
tests; the real Windows OCR/UI smoke test is a separate integration check.
"""

import copy
import hashlib
import json
import struct
import sys
import tempfile
import unittest
import warnings
import zipfile
import zlib
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1]))
import domain
import engine
import building_io
from domain import Project, PlanPage, Room, Opening, save_project, load_project, update_openings_for_room
from PIL import Image

REAL_OCR_WORDS = engine.ocr_words


class ImportV22Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.cache = self.base / "data"
        self.cache.mkdir()
        for target, value in [
            ("domain.ROOT", self.cache),
            ("engine.ROOT", self.cache),
            ("engine.ocr_words", lambda *args: []),
        ]:
            mock = patch(target, value)
            mock.start()
            self.addCleanup(mock.stop)

    def project(self):
        pg = PlanPage(width=10, height=10, factor=1)
        r = Room(polygon=[[0, 0], [4, 0], [4, 3], [0, 3]])
        return Project(pages=[pg], rooms=[r], height=2.8)

    def archive(self, data=None, extras=None, version=3):
        path = self.base / "project.metraj"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(
                "project.json",
                json.dumps({"version": version, "project": asdict(self.project()) if data is None else data}),
            )
            for name, content in (extras or {}).items():
                z.writestr(name, content)
        return path

    def image_file(self, fmt="PNG", suffix=None):
        path = self.base / ("çizim öçğ." + (suffix or fmt.lower()))
        with Image.new("RGB", (40, 30), "white") as image:
            image.save(path, format=fmt)
        return path

    def test_image_signature_overrides_extension(self):
        path = self.image_file(suffix="dxf")
        self.assertEqual(engine.detect_format(path), "image")
        pages = engine.import_plan(path)
        self.assertEqual(len(pages), 1)
        self.assertTrue(any("uzantısı" in item for item in pages[0].warnings))

    def test_raster_formats_and_unicode_paths(self):
        for fmt in ("PNG", "JPEG", "TIFF", "BMP", "WEBP", "GIF"):
            with self.subTest(format=fmt):
                pages = engine.import_plan(self.image_file(fmt))
                self.assertEqual((pages[0].width, pages[0].height), (40, 30))
                self.assertIsNone(pages[0].factor)
                self.assertTrue(Path(pages[0].image).is_file())

    def test_dxf_signature_works_with_wrong_extension(self):
        import ezdxf

        path = self.base / "floor.pdf"
        doc = ezdxf.new()
        doc.units = 6
        doc.modelspace().add_lwpolyline([(0, 0), (4, 0), (4, 3), (0, 3)], close=True)
        doc.saveas(path)
        self.assertEqual(engine.detect_format(path), "dxf")
        self.assertTrue(engine.import_plan(path)[0].lines)
        self.assertTrue(building_io.read_cad(path)["items"])

    def test_pdf_signature_works_with_wrong_extension(self):
        from reportlab.pdfgen import canvas

        path = self.base / "floor.png"
        doc = canvas.Canvas(str(path))
        doc.rect(10, 10, 100, 80)
        doc.save()
        self.assertEqual(engine.detect_format(path), "pdf")
        pages = engine.import_plan(path)
        self.assertTrue(pages[0].lines)
        path.unlink()  # Windows: PDF handles must be closed.

    def test_empty_missing_and_corrupt_files_are_clear_errors(self):
        path = self.base / "bad.png"
        for data in (b"", b"not a drawing", b"\x89PNG\r\n\x1a\ntruncated", b"%PDF-1.7\nbroken"):
            with self.subTest(data=data):
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    engine.import_plan(path)
                self.assertFalse(list((self.cache / "cache").glob("*")))
        path.unlink()
        with self.assertRaises(ValueError):
            engine.import_plan(path)

    def test_unsupported_formats_offer_export_guidance(self):
        for suffix in ("svg", "ifc", "dgn", "dwf", "skp", "rvt", "heic", "avif"):
            path = self.base / ("unsupported." + suffix)
            path.write_text("<svg/>")
            with self.subTest(suffix=suffix), self.assertRaisesRegex(ValueError, "dışa aktarın"):
                engine.import_plan(path)

    def test_project_input_uses_project_open_guidance(self):
        path = self.archive()
        with self.assertRaisesRegex(ValueError, "Proje Aç"):
            engine.import_plan(path)

    def test_input_size_limit_before_decode(self):
        path = self.image_file()
        with patch("engine.MAX_FILE_BYTES", 8), self.assertRaisesRegex(ValueError, "100 MB"):
            engine.import_plan(path)

    def test_all_tiff_pages_are_loaded(self):
        path = self.base / "pages.tiff"
        with Image.new("RGB", (40, 30), "white") as first, Image.new("RGB", (70, 20), "white") as second:
            first.save(path, save_all=True, append_images=[second])
        progress = []
        pages = engine.import_plan(path, progress.append)
        self.assertEqual([(p.width, p.height) for p in pages], [(40, 30), (70, 20)])
        self.assertEqual(len(progress), 2)
        self.assertNotEqual(pages[0].image, pages[1].image)
        path.unlink()  # Windows: TIFF must not remain locked.

    def test_gif_frames_warn_about_duplicate_takeoff(self):
        path = self.base / "animated.gif"
        with Image.new("RGB", (40, 30), "white") as first, Image.new("RGB", (40, 30), "black") as second:
            first.save(path, save_all=True, append_images=[second], duration=100)
        pages = engine.import_plan(path)
        self.assertEqual(len(pages), 2)
        self.assertTrue(all(any("mükerrer" in warning for warning in p.warnings) for p in pages))

    def test_exif_orientation_and_transparency(self):
        path = self.base / "rotated.jpg"
        with Image.new("RGB", (40, 20), "white") as img:
            exif = Image.Exif()
            exif[274] = 6
            img.save(path, exif=exif)
        page = engine.import_plan(path)[0]
        self.assertEqual((page.width, page.height), (20, 40))
        path = self.base / "transparent.png"
        with Image.new("RGBA", (10, 10), (0, 0, 0, 0)) as img:
            img.save(path)
        page = engine.import_plan(path)[0]
        with Image.open(page.image) as output:
            self.assertEqual(output.getpixel((2, 2)), (255, 255, 255))

    def test_ocr_keeps_small_label_resolution_and_maps_to_preview(self):
        path = self.base / "geniş küçük yazılı pafta.png"
        with Image.new("RGBA", (4000, 1000), (0, 0, 0, 0)) as image:
            # A small original mark must reach OCR without preview downsampling.
            image.putpixel((3200, 500), (0, 0, 0, 255))
            image.save(path)
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        private = []

        def windows_ocr(command, **kwargs):
            source = Path(command[command.index("-ImagePath") + 1])
            result = Path(command[command.index("-OutputPath") + 1])
            private.extend((source, result))
            self.assertNotEqual(source, path)
            with Image.open(source) as normalized:
                self.assertEqual(normalized.size, (4000, 1000))
                self.assertEqual(normalized.mode, "RGB")
                self.assertEqual(normalized.getpixel((10, 10)), (255, 255, 255))
                self.assertEqual(normalized.getpixel((3200, 500)), (0, 0, 0))
            result.write_text(
                json.dumps([{"text": "MUTFAK", "x": 3200, "y": 500, "w": 100, "h": 30}]), encoding="utf-8"
            )
            return SimpleNamespace(returncode=0)

        with patch("engine.ocr_words", REAL_OCR_WORDS), patch("engine.subprocess.run", side_effect=windows_ocr):
            page = engine.import_plan(path)[0]
        self.assertEqual((page.width, page.height), (2800, 700))
        self.assertEqual(page.texts, [{"text": "MUTFAK", "point": [2275.0, 360.5]}])
        self.assertTrue(all(not item.exists() for item in private))
        self.assertEqual({p.name for p in Path(page.image).parent.iterdir()} - {domain.CACHE_OWNER_FILE}, {"0.png"})
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)

    def test_ocr_dimension_limit_and_each_tiff_frame(self):
        path = self.base / "uzun çok sayfalı pafta.tiff"
        with Image.new("RGB", (20000, 100), "white") as first, Image.new("RGB", (3000, 1000), "white") as second:
            first.save(path, save_all=True, append_images=[second])
        observed = []

        def inspect_ocr(source, width, height):
            with Image.open(source) as image:
                observed.append((Path(source), image.size, (width, height)))
                self.assertLessEqual(max(image.size), 10000)
                self.assertLessEqual(image.width * image.height, engine.MAX_IMAGE_PIXELS)
            Path(source).with_suffix(".ocr.json").write_text("[]")
            return []

        with patch("engine.ocr_words", side_effect=inspect_ocr):
            pages = engine.import_plan(path)
        self.assertEqual([entry[1] for entry in observed], [(10000, 50), (3000, 1000)])
        self.assertEqual([entry[2] for entry in observed], [(2800, 14), (2800, 933)])
        self.assertNotEqual(observed[0][0], observed[1][0])
        self.assertTrue(
            all(not item[0].exists() and not item[0].with_suffix(".ocr.json").exists() for item in observed)
        )
        self.assertTrue(all(Path(page.image).exists() for page in pages))

    def test_ocr_orientation_and_failure_remove_private_images(self):
        path = self.base / "exif OCR.jpg"
        with Image.new("RGB", (1000, 4000), "white") as image:
            exif = Image.Exif()
            exif[274] = 6
            image.save(path, exif=exif)
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        private = []

        def fail(source, width, height):
            with Image.open(source) as image:
                self.assertEqual(image.size, (4000, 1000))
            self.assertEqual((width, height), (2800, 700))
            result = Path(source).with_suffix(".ocr.json")
            result.write_text("[]")
            private.extend((Path(source), result))
            raise RuntimeError("simulated OCR failure")

        with patch("engine.ocr_words", side_effect=fail), self.assertRaises(ValueError):
            engine.import_plan(path)
        self.assertTrue(all(not item.exists() for item in private))
        self.assertFalse(list((self.cache / "cache").glob("*")))
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)

    def test_oversize_image_header_rejected_before_allocation(self):
        path = self.image_file()
        content = bytearray(path.read_bytes())
        content[16:24] = struct.pack(">II", 50000, 50000)
        content[29:33] = struct.pack(">I", zlib.crc32(content[12:29]) & 0xFFFFFFFF)
        path.write_bytes(content)
        with self.assertRaisesRegex(ValueError, "çözünürlüğü"):
            engine.import_plan(path)
        self.assertFalse(list((self.cache / "cache").glob("*")))

    def test_pixel_budget_and_frame_count_rejection_cleans_partial_cache(self):
        path = self.base / "pages.tiff"
        with Image.new("RGB", (40, 30), "white") as first, Image.new("RGB", (40, 30), "black") as second:
            first.save(path, save_all=True, append_images=[second])
        with patch("engine.MAX_TOTAL_IMAGE_PIXELS", 1300), self.assertRaises(ValueError):
            engine.import_plan(path)
        self.assertFalse(list((self.cache / "cache").glob("*")))
        with patch("engine.MAX_PAGES", 1), self.assertRaises(ValueError):
            engine.import_plan(path)
        self.assertFalse(list((self.cache / "cache").glob("*")))

    def test_pdf_page_limit_and_failure_cleanup(self):
        from reportlab.pdfgen import canvas

        path = self.base / "two.pdf"
        doc = canvas.Canvas(str(path))
        for _ in range(2):
            doc.rect(10, 10, 100, 80)
            doc.showPage()
        doc.save()
        with patch("engine.MAX_PAGES", 1), self.assertRaises(ValueError):
            engine.import_plan(path)
        self.assertFalse(list((self.cache / "cache").glob("*")))

        def fail(message):
            raise RuntimeError("simulated progress failure")

        with self.assertRaises(ValueError):
            engine.import_plan(path, fail)
        self.assertFalse(list((self.cache / "cache").glob("*")))
        path.unlink()

    def test_unknown_dwg_requires_converter(self):
        from ezdxf.addons import odafc

        path = self.base / "floor.dwg"
        path.write_bytes(b"AC1027" + b"\0" * 30)
        self.assertEqual(engine.detect_format(path), "dwg")
        with patch.object(odafc, "is_installed", return_value=False), self.assertRaisesRegex(ValueError, "ODA"):
            engine.import_plan(path)

    def test_renamed_dwg_is_staged_with_correct_extension(self):
        from ezdxf.addons import odafc
        import ezdxf

        path = self.base / "renamed.pdf"
        path.write_bytes(b"AC1027" + b"\0" * 30)
        staged_paths = []

        def fake_reader(source):
            staged_paths.append(Path(source))
            self.assertEqual(Path(source).suffix, ".dwg")
            self.assertEqual(Path(source).read_bytes(), path.read_bytes())
            doc = ezdxf.new()
            doc.units = 6
            doc.modelspace().add_line((0, 0), (4, 3))
            return doc

        with (
            patch.object(odafc, "is_installed", return_value=True),
            patch.object(odafc, "readfile", side_effect=fake_reader),
        ):
            pages = engine.import_plan(path)
        self.assertEqual(pages[0].source_path, str(path))
        self.assertEqual(pages[0].source_kind, "DWG → DXF")
        self.assertFalse(staged_paths[0].exists())
        self.assertTrue(path.exists())

    def test_collinear_duplicate_room_not_counted_twice(self):
        poly = [[0, 0], [4, 0], [4, 3], [0, 3]]
        extra = [[0, 0], [2, 0], [4, 0], [4, 3], [0, 3]]
        pg = PlanPage(factor=1, polygons=[{"points": poly}, {"points": extra}])
        rooms = engine.detect_rooms(pg, 0)
        self.assertEqual(len(rooms), 1)
        self.assertEqual(domain.area(rooms[0].polygon), 12)

    def test_archive_v1_v2_v3_compatible_defaults(self):
        for version in (1, 2, 3):
            data = asdict(self.project())
            data.pop("construction")
            for room in data["rooms"]:
                room.pop("annotations")
                room.pop("wall_heights")
            for pg in data["pages"]:
                pg.pop("analysis")
                pg.pop("line_meta")
            loaded = load_project(self.archive(data, version=version))
            self.assertEqual(domain.measure(loaded, loaded.rooms[0])["area"], 12)

    def test_malformed_archive_or_json_gives_value_error(self):
        path = self.base / "broken.metraj"
        for content in (b"not a zip", b"PK\x03\x04"):
            path.write_bytes(content)
            with self.assertRaises(ValueError):
                load_project(path)
        for text in (
            "{}",
            "[]",
            '{"version":3,"project":null}',
            "{invalid",
            '{"version":true,"project":{}}',
            '{"version":3,"project":{},"project":{}}',
        ):
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("project.json", text)
            with self.subTest(text=text), self.assertRaises(ValueError):
                load_project(path)

    def test_zip_traversal_duplicate_symlink_rejected_without_extracting(self):
        for name in ("../outside.txt", "/outside.txt", "C:/outside.txt"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                load_project(self.archive(extras={name: b"attack"}))
        path = self.archive(extras={"pages/evil.png": b"attack"})
        path.write_bytes(path.read_bytes().replace(b"pages/evil.png", b"pages\\evil.png"))
        with self.assertRaises(ValueError):
            load_project(path)
        path = self.archive()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with zipfile.ZipFile(path, "a") as z:
                z.writestr("project.json", "{}")
        with self.assertRaisesRegex(ValueError, "tekrarlanan"):
            load_project(path)
        path = self.archive()
        info = zipfile.ZipInfo("link")
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        with zipfile.ZipFile(path, "a") as z:
            z.writestr(info, "../outside")
        with self.assertRaises(ValueError):
            load_project(path)
        self.assertFalse((self.base / "outside.txt").exists())

    def test_declared_zip_bomb_size_rejected_before_read(self):
        path = self.archive()
        raw = bytearray(path.read_bytes())
        offset = raw.index(b"PK\x01\x02")
        struct.pack_into("<I", raw, offset + 24, 513 * 1024 * 1024)
        path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "çok büyük"):
            load_project(path)

    def test_nonfinite_and_invalid_numeric_schema_rejected(self):
        cases = [
            ("factor", 0),
            ("factor", float("nan")),
            ("factor", float("inf")),
            ("factor", "1"),
            ("factor", True),
            ("width", -1),
        ]
        for key, value in cases:
            data = asdict(self.project())
            data["pages"][0][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                load_project(self.archive(data))
        for key, value in [
            ("height", 0),
            ("height", -1),
            ("repeat", True),
            ("repeat", 1.5),
            ("page", True),
            ("extra_wall_deduct", -1),
        ]:
            data = asdict(self.project())
            data["rooms"][0][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                load_project(self.archive(data))

    def test_bad_coordinate_holes_profile_and_reference_rejected(self):
        cases = [
            ("polygon", [[0, 0], [float("nan"), 0], [4, 3]]),
            ("polygon", [[0, 0], [4, 3], [4, 0], [0, 3]]),
            ("holes", [[[1, 1], [3, 1], [3, 2], [1, 2]], [[2, 1], [3.5, 1], [3.5, 2], [2, 2]]]),
            ("holes", [[[10, 10], [11, 10], [11, 11], [10, 11]]]),
            ("wall_heights", [[2, 3]]),
            ("opening_ids", ["missing"]),
        ]
        for key, value in cases:
            data = asdict(self.project())
            data["rooms"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                load_project(self.archive(data))
        self.assertFalse(domain.simple_polygon([[0, 0], [float("nan"), 0], [4, 3]]))

    def test_duplicate_room_and_opening_identity_rejected(self):
        p = self.project()
        p.rooms.append(copy.deepcopy(p.rooms[0]))
        with self.assertRaises(ValueError):
            load_project(self.archive(asdict(p)))
        p = self.project()
        op = Opening(point=[0, 1], width=0.9)
        p.pages[0].openings = [op, copy.deepcopy(op)]
        with self.assertRaises(ValueError):
            load_project(self.archive(asdict(p)))

    def test_embedded_source_hash_mismatch_and_missing_image_cleanup(self):
        data = asdict(self.project())
        identity = "a" * 32
        name = "sources/" + identity + ".tiff"
        data["construction"] = {
            "documents": [
                {
                    "id": identity,
                    "name": "drawing.tiff",
                    "stored_path": name,
                    "hash": hashlib.sha256(b"valid").hexdigest(),
                }
            ]
        }
        with self.assertRaisesRegex(ValueError, "uyuşmuyor"):
            load_project(self.archive(data, {name: b"changed"}))
        self.assertFalse(list((self.cache / "cache").glob("*")))
        data = asdict(self.project())
        data["pages"][0]["image"] = "pages/0.png"
        with self.assertRaises(ValueError):
            load_project(self.archive(data, {"pages/0.png": b"not a png"}))
        self.assertFalse(list((self.cache / "cache").glob("*")))

    def test_tiff_source_and_preview_roundtrip(self):
        image = self.image_file("TIFF")
        p = self.project()
        p.pages = engine.import_plan(image)
        p.pages[0].factor = 1
        p.rooms = []
        doc = building_io.register_document(p, image, "Mimari", "Kat")
        p.construction["documents"].append(doc)
        path = self.base / "saved.metraj"
        save_project(path, p)
        q = load_project(path)
        self.assertTrue(Path(q.pages[0].image).exists())
        self.assertEqual(Path(q.construction["documents"][0]["stored_path"]).read_bytes(), image.read_bytes())

    def test_failed_save_preserves_old_project_and_leaves_no_temp(self):
        path = self.base / "saved.metraj"
        p = self.project()
        save_project(path, p)
        old = path.read_bytes()
        p.pages[0].image = str(self.base / "missing.png")
        with self.assertRaises(ValueError):
            save_project(path, p)
        self.assertEqual(path.read_bytes(), old)
        self.assertFalse(list(self.base.glob("*.tmp")))
        p.pages[0].image = ""
        p.vat = float("nan")
        with self.assertRaises(ValueError):
            save_project(path, p)
        self.assertEqual(path.read_bytes(), old)
        self.assertFalse(list(self.base.glob("*.tmp")))

    def test_global_delete_clears_shared_openings_and_proposal(self):
        p = self.project()
        room = p.rooms[0]
        other = copy.deepcopy(room)
        other.id = domain.ident()
        p.rooms.append(other)
        op = Opening(point=[0, 1], width=0.9, height=2.1)
        p.pages[0].openings = [op]
        for r in p.rooms:
            r.opening_ids = [op.id]
            r.openings_reviewed = True
        p.pages[0].analysis = {"opening_proposals": [{"status": "accepted", "opening_id": op.id}]}
        update_openings_for_room(p, room, [], deleted_ids=[op.id])
        self.assertEqual(p.pages[0].openings, [])
        self.assertEqual(other.opening_ids, [])
        self.assertFalse(other.openings_reviewed)
        self.assertEqual(p.pages[0].analysis["opening_proposals"][0], {"status": "rejected"})

    def test_invalid_opening_delete_is_atomic(self):
        p = self.project()
        room = p.rooms[0]
        op = Opening(point=[0, 1], width=0.9, height=2.1)
        p.pages[0].openings = [op]
        room.opening_ids = [op.id]
        before = asdict(p)
        for deleted, edited in [(["unknown"], []), ([op.id], [op]), ([], [op, op])]:
            with self.assertRaises(ValueError):
                update_openings_for_room(p, room, edited, deleted)
            self.assertEqual(asdict(p), before)

    def test_csv_missing_cells_duplicate_headers_and_windows_encoding(self):
        path = self.base / "schedule.csv"
        path.write_text("kind;name;count;length\nfixture;Priz;10\n", encoding="utf-8")
        rows = building_io.csv_records(path)
        self.assertEqual(rows[0]["length"], "")
        p = Project()
        doc = building_io.register_document(p, path, "Cetvel", "Kat")
        self.assertEqual(len(building_io.import_schedule(path, p, doc)), 1)
        for text in ("kind;kind\nfixture;fixture", "kind;;count\nfixture;;1", "kind;count\nfixture;1;unexpected"):
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError):
                building_io.csv_records(path)
        path.write_bytes("kind;name;count\nfixture;Işıklık;3".encode("cp1254"))
        self.assertEqual(building_io.csv_records(path)[0]["name"], "Işıklık")


if __name__ == "__main__":
    unittest.main(verbosity=2)
