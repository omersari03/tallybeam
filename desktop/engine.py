"""Local, vector-first import. Heuristic detections are reviewable candidates, not certified AI results."""

from pathlib import Path
import math, re, subprocess, os, json, shutil, warnings
import numpy as np
from PIL import Image, ImageOps
from domain import *

ROOM_WORDS = re.compile(
    r"SALON|MUTFAK|ODA|BANYO|WC|HOL|KOR[İI]DOR|BALKON|G[İI]Y[İI]NME|DEPO|ANTRE|TERAS|BEDROOM|KITCHEN|LIVING|BATH|OFFICE|ROOM",
    re.I,
)
MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_PAGES = 80
MAX_IMAGE_PIXELS = 40_000_000
MAX_TOTAL_IMAGE_PIXELS = 160_000_000
MAX_OCR_IMAGE_DIMENSION = 10000
RASTER_FORMATS = {"PNG", "JPEG", "TIFF", "BMP", "WEBP", "GIF"}


def detect_format(path):
    """Use file signatures, not a user-controlled extension, to select a reader."""
    path = Path(path)
    if not path.is_file():
        raise ValueError("Çizim dosyası bulunamadı.")
    size = path.stat().st_size
    if not size:
        raise ValueError("Çizim dosyası boş.")
    if size > MAX_FILE_BYTES:
        raise ValueError("Tek çizim 100 MB sınırını aşıyor. Katları ayrı dosyalara ayırın.")
    with path.open("rb") as source:
        head = source.read(65536)
    if b"%PDF-" in head[:1024]:
        return "pdf"
    if re.match(rb"AC10\d\d", head):
        return "dwg"
    if head.startswith(b"AutoCAD Binary DXF") or re.search(
        rb"(?:^|[\r\n])\s*0\s*[\r\n]+\s*SECTION\s*[\r\n]+\s*2\s*[\r\n]+", head.lstrip(b"\xef\xbb\xbf"), re.I
    ):
        return "dxf"
    if head.startswith(
        (
            b"\x89PNG\r\n\x1a\n",
            b"\xff\xd8\xff",
            b"II*\x00",
            b"MM\x00*",
            b"II+\x00",
            b"MM\x00+",
            b"BM",
            b"GIF87a",
            b"GIF89a",
        )
    ) or (head.startswith(b"RIFF") and head[8:12] == b"WEBP"):
        return "image"
    suffix = path.suffix.lower()
    if suffix in (
        ".svg",
        ".ifc",
        ".dgn",
        ".dwf",
        ".skp",
        ".rvt",
        ".rfa",
        ".plt",
        ".eps",
        ".ps",
        ".heic",
        ".heif",
        ".avif",
    ):
        raise ValueError(
            f"{suffix.upper()} doğrudan desteklenmiyor. Kaynak uygulamada DXF veya vektör PDF olarak dışa aktarın; görüntüler için PNG/TIFF kullanın."
        )
    if suffix == ".metraj":
        raise ValueError("Bu bir proje kaydı. Çizim eklemek yerine Proje Aç seçeneğini kullanın.")
    raise ValueError(
        "Dosya içeriği tanınmadı veya bozuk. DXF, PDF, PNG, JPEG, TIFF, BMP, WebP veya GIF seçin. DWG için ODA dönüştürücü gerekir."
    )


def cache_dir():
    return new_cache_dir()


def get_scale(text):
    hits = re.findall(r"(?<!\d)1\s*[:/]\s*(20|25|50|75|100|125|200|250|500)(?!\d)", text)
    return int(hits[0]) if len(set(hits)) == 1 else None


def clean_name(s):
    s = re.sub(r"\\[A-Za-z][^;]*;", "", s).replace("\\P", " ").replace("{", "").replace("}", "")
    s = re.sub(r"\d+[.,]?\d*\s*m[²2]?", "", s, flags=re.I).strip()
    return s[:100]


def polygon_faces(lines):
    try:
        from shapely.geometry import LineString
        from shapely.ops import unary_union, polygonize

        shapes = list(polygonize(unary_union([LineString([a, b]) for a, b in lines if math.dist(a, b) > 1e-8])))
        return [(list(x.exterior.coords)[:-1], [list(r.coords)[:-1] for r in x.interiors]) for x in shapes]
    except ImportError:
        # Exact endpoint loops; no automatic bridging or invented wall gaps.
        adj = {}
        for a, b in lines:
            a = tuple(round(v, 5) for v in a)
            b = tuple(round(v, 5) for v in b)
            if a != b:
                adj.setdefault(a, set()).add(b)
                adj.setdefault(b, set()).add(a)
        for a in adj:
            adj[a] = sorted(adj[a], key=lambda b: math.atan2(b[1] - a[1], b[0] - a[0]))
        used = set()
        result = []
        for a in adj:
            for b in adj[a]:
                if (a, b) in used:
                    continue
                first = (a, b)
                u, v = a, b
                ring = []
                for _ in range(min(len(lines) * 2 + 1, 5000)):
                    if (u, v) in used:
                        break
                    used.add((u, v))
                    ring.append(u)
                    nbr = adj[v]
                    nxt = nbr[(nbr.index(u) - 1) % len(nbr)]
                    u, v = v, nxt
                    if (u, v) == first:
                        signed = sum(x * t - z * y for (x, y), (z, t) in zip(ring, ring[1:] + ring[:1]))
                        if signed > 0 and simple_polygon(ring):
                            result.append((ring, []))
                        break
        return result


def polygon_signature(points, factor=1.0):
    """Ignore winding, start vertex and redundant collinear vertices."""
    ring = []
    for x, y in points:
        point = (round(x * factor, 3), round(y * factor, 3))
        if not ring or point != ring[-1]:
            ring.append(point)
    if len(ring) > 1 and ring[0] == ring[-1]:
        ring.pop()
    corners = []
    for i, b in enumerate(ring):
        a, c = ring[i - 1], ring[(i + 1) % len(ring)]
        cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        if abs(cross) > 1e-9 or (b[0] - a[0]) * (c[0] - b[0]) + (b[1] - a[1]) * (c[1] - b[1]) < 0:
            corners.append(b)
    if not corners:
        return ()

    def rotate(vertices):
        start = min(range(len(vertices)), key=vertices.__getitem__)
        return tuple(vertices[start:] + vertices[:start])

    return min(rotate(corners), rotate(corners[::-1]))


def detect_rooms(page, index):
    if page.factor is None:
        return []
    f = page.factor
    candidates = [(x["points"], x.get("holes", []), x.get("layer", "")) for x in page.polygons]
    candidates.extend((poly, holes, "") for poly, holes in polygon_faces(page.lines))
    found = []
    seen = set()
    for poly, holes, layer in candidates:
        if not simple_polygon(poly):
            continue
        net = (area(poly) - sum(area(h) for h in holes)) * f * f
        per = perimeter(poly) * f
        if not 0.7 <= net <= 2000 or per <= 0 or net / (per * per) < 0.008:
            continue
        # Canonical signature independent of starting vertex and winding.
        sig = (polygon_signature(poly, f), tuple(sorted(polygon_signature(h, f) for h in holes)))
        if sig in seen:
            continue
        seen.add(sig)
        texts = [t for t in page.texts if inside(t["point"], poly) and not any(inside(t["point"], h) for h in holes)]
        labels = [clean_name(t["text"]) for t in texts if ROOM_WORDS.search(t["text"])]
        if len(labels) > 1:
            continue  # outer outline enclosing several rooms
        explicit = any(k in layer.upper() for k in ["MAHAL", "ROOM", "AREA"])
        name = labels[0] if labels else f"Mahal {len(found)+1}"
        score = 0.95 if labels and explicit else 0.88 if labels else 0.70 if explicit else 0.55
        room = Room(
            name=name,
            page=index,
            floor=page.name,
            polygon=poly,
            holes=holes,
            score=score,
            method="Kapalı vektör poligonu",
        )
        found.append(room)
    # Prefer labelled rooms. Unlabelled outlines that contain another candidate are not rooms.
    result = []
    for r in found:
        inner = [
            q
            for q in found
            if q is not r
            and all(inside(pt, r.polygon) for pt in q.polygon)
            and area(q.polygon) < area(r.polygon) * 0.98
        ]
        if inner:
            continue
        result.append(r)
    for r in result:
        for o in page.openings:
            if boundary_distance(o.point, r.polygon) * f <= opening_link_tolerance(o):
                r.opening_ids.append(o.id)
    if not result:
        page.warnings.append(
            "Kapalı mahal sınırı bulunamadı. Planda sınır çizerek veya boşluğu kapatarak düzeltebilirsiniz."
        )
    return result


def load_dxf(path):
    from cad_reader import read
    from cad_analysis import inferred_units, split_floors

    pg = read(path)
    inferred_units(pg)
    explicit_openings(pg)
    return split_floors(pg)


def explicit_openings(pg):
    for s in pg.symbols:
        kind = (
            "Kapı"
            if re.search(r"KAPI|DOOR", s["signature"], re.I)
            else "Pencere" if re.search(r"PENCERE|WINDOW", s["signature"], re.I) else None
        )
        if not kind:
            continue
        vals = " ".join([s["signature"]] + list(s.get("attrs", {}).values()))
        match = re.search(r"(\d{2,3})\s*[xX×/]\s*(\d{2,3})", vals)
        if match:
            w, h = map(lambda x: int(x) / 100, match.groups())
            if 0.3 <= w <= 5 and 0.3 <= h <= 5:
                pg.openings.append(
                    Opening(kind=kind, point=s["point"], width=w, height=h, block=s["signature"], score=0.9)
                )
        else:
            s["suggested_kind"] = kind


def load_pdf(path, progress=lambda x: None):
    import pdfplumber, pypdfium2 as pdfium

    dest = cache_dir()
    pages = []
    renderer = None
    try:
        renderer = pdfium.PdfDocument(str(path))
        if not 0 < len(renderer) <= MAX_PAGES:
            raise ValueError("Bir aktarımda 1–80 PDF sayfası desteklenir. İlgili katları ayırın.")
        with pdfplumber.open(path) as pdf:
            for i, page in enumerate(pdf.pages):
                progress(f"PDF sayfası {i+1}/{len(pdf.pages)} okunuyor…")
                if any(not math.isfinite(v) or v <= 0 for v in (page.width, page.height)):
                    raise ValueError(f"PDF sayfası {i+1}: geçersiz sayfa boyutu.")
                ratio = min(2.5, 3000 / max(page.width, page.height))
                img = dest / f"{i}.png"
                render_page = renderer[i]
                try:
                    rendered = render_page.render(scale=ratio)
                    try:
                        with rendered.to_pil().convert("RGB") as preview:
                            preview.save(img)
                    finally:
                        rendered.close()
                finally:
                    render_page.close()
                pg = PlanPage(
                    name=f"{Path(path).stem} / {i+1}",
                    image=str(img),
                    width=page.width,
                    height=page.height,
                    source_kind="PDF",
                    source_path=str(path),
                )
                pg.texts = [
                    dict(text=w["text"], point=[(w["x0"] + w["x1"]) / 2, (w["top"] + w["bottom"]) / 2])
                    for w in page.extract_words(keep_blank_chars=True)
                ]
                for ln in page.lines:
                    pts = ln.get("pts")
                    pg.lines.append(
                        [list(pts[0]), list(pts[-1])] if pts else [[ln["x0"], ln["top"]], [ln["x1"], ln["bottom"]]]
                    )
                for rect in page.rects:
                    poly = [
                        [rect["x0"], rect["top"]],
                        [rect["x1"], rect["top"]],
                        [rect["x1"], rect["bottom"]],
                        [rect["x0"], rect["bottom"]],
                    ]
                    pg.lines.extend([[a, b] for a, b in zip(poly, poly[1:] + poly[:1])])
                    pg.polygons.append(dict(points=poly))
                for curve in page.curves:
                    pts = curve.get("pts", [])
                    paths = curve.get("path", [])
                    # Curved symbols are displayed by the PDF image, not treated as straight walls.
                    if any(seg[0] == "c" for seg in paths):
                        continue
                    if len(pts) > 1:
                        pg.lines.extend([[a, b] for a, b in zip(pts, pts[1:])])
                    if len(pts) > 3 and math.dist(pts[0], pts[-1]) < 0.05:
                        pg.polygons.append(dict(points=pts[:-1]))
                if len(pg.lines) > 100000 or len(pg.texts) > 100000:
                    raise ValueError(
                        f"PDF sayfası {i+1}: çok fazla çizim öğesi var. İlgili katı ayrı PDF olarak dışa aktarın."
                    )
                scale = get_scale(page.extract_text() or "")
                if scale:
                    pg.factor = scale * 0.0254 / 72
                    pg.scale_source = f"Ölçek yazısı 1/{scale}; sayfa boyutuyla hesaplandı"
                if not pg.lines:
                    pg.source_kind = "Taranmış PDF"
                    pg.warnings.append("Vektör çizgi bulunamadı. Görüntü analizi daha fazla kontrol gerektirir.")
                    if not pg.texts:
                        pg.texts = ocr_words(img, pg.width, pg.height)
                    if not pg.factor:
                        scale = get_scale(" ".join(x["text"] for x in pg.texts))
                        if scale:
                            pg.factor = scale * 0.0254 / 72
                            pg.scale_source = f"OCR ölçek yazısı 1/{scale}; doğrulayın"
                else:
                    shapes = polygon_faces(pg.lines)
                    if shapes:
                        pg.polygons.extend(dict(points=p, holes=h) for p, h in shapes)
                if page.images and pg.lines:
                    pg.warnings.append(
                        "Bu PDF sayfasında görüntü ve vektör birlikte var; görüntü içindeki duvarlar vektör analizine dahil değildir. Sınırları kontrol edin."
                    )
                pages.append(pg)
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    finally:
        if renderer is not None:
            renderer.close()
    return pages


def ocr_words(image, width, height):
    if os.name != "nt":
        return []
    output = Path(image).with_suffix(".ocr.json")
    script = Path(__file__).with_name("ocr.ps1")
    try:
        r = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "RemoteSigned",
                "-File",
                str(script),
                "-ImagePath",
                str(image),
                "-OutputPath",
                str(output),
            ],
            capture_output=True,
            timeout=70,
            creationflags=0x08000000,
        )
        if r.returncode or not output.exists():
            return []
        data = json.loads(output.read_text("utf-8-sig"))
        with Image.open(image) as img:
            w, h = img.size
        if isinstance(data, dict):
            data = [data]
        if data is None:
            return []
        return [
            dict(text=x["text"], point=[(x["x"] + x["w"] / 2) * width / w, (x["y"] + x["h"] / 2) * height / h])
            for x in data
        ]
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []


def load_image(path, progress=lambda x: None):
    dest = cache_dir()
    pages = []
    total_pixels = 0
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as source:
                if source.format not in RASTER_FORMATS:
                    raise ValueError("Bu görüntü biçimi desteklenmiyor. PNG veya TIFF olarak kaydedin.")
                count = getattr(source, "n_frames", 1)
                if count > MAX_PAGES:
                    raise ValueError("Bir görüntü dosyasında en fazla 80 sayfa/kare desteklenir.")
                for index in range(count):
                    source.seek(index)
                    pixels = source.width * source.height
                    total_pixels += pixels
                    if pixels > MAX_IMAGE_PIXELS or total_pixels > MAX_TOTAL_IMAGE_PIXELS:
                        raise ValueError(
                            "Görüntü çözünürlüğü sınırı aşıldı: sayfa başına 40, toplam 160 milyon piksel. Görüntüyü küçültün veya sayfaları ayırın."
                        )
                    progress(f"Görüntü sayfası {index+1}/{count} okunuyor…")
                    # OCR must see the original small plan labels, not the 2800px
                    # display preview. ocr_words maps its coordinates back to the
                    # preview size; keep the private OCR image within WinRT limits.
                    ocr_image = dest / f"{index}.ocr-source.png"
                    try:
                        oriented = ImageOps.exif_transpose(source)
                        try:
                            oriented.thumbnail((MAX_OCR_IMAGE_DIMENSION, MAX_OCR_IMAGE_DIMENSION))
                            rgba = oriented.convert("RGBA")
                            try:
                                img = Image.new("RGB", rgba.size, "white")
                                img.paste(rgba, mask=rgba.getchannel("A"))
                                try:
                                    img.save(ocr_image)
                                    img.thumbnail((2800, 2800))
                                    output = dest / f"{index}.png"
                                    img.save(output)
                                    pg = PlanPage(
                                        name=Path(path).stem + (f" / {index+1}" if count > 1 else ""),
                                        image=str(output),
                                        width=img.width,
                                        height=img.height,
                                        source_kind="Görüntü",
                                        source_path=str(path),
                                    )
                                finally:
                                    img.close()
                            finally:
                                rgba.close()
                        finally:
                            oriented.close()
                        pg.texts = ocr_words(ocr_image, pg.width, pg.height)
                    finally:
                        ocr_image.unlink(missing_ok=True)
                        ocr_image.with_suffix(".ocr.json").unlink(missing_ok=True)
                    pg.warnings.append(
                        "Fotoğraf/tarama için bir referans ölçü gerekir. Perspektif bozulması olan fotoğrafları önce düzeltin."
                    )
                    if count > 1 and source.format in ("GIF", "WEBP", "PNG"):
                        pg.warnings.append(
                            "Animasyonun her karesi ayrı sayfa olarak alındı; aynı çizimi mükerrer metraja eklemeyin."
                        )
                    pages.append(pg)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        shutil.rmtree(dest, ignore_errors=True)
        raise ValueError("Görüntü çözünürlüğü güvenli sınırı aşıyor. Görüntüyü küçültüp tekrar yükleyin.") from error
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    return pages


# Boundary edge of pixel (x,y) when its neighbour in direction (dx,dy) is outside
# the region: start corner offset, end corner offset. Order is significant: it
# matches the original per-pixel scan so ring tracing is unchanged.
_PIXEL_EDGES = (((0, 0), (1, 0), 0, -1), ((1, 0), (1, 1), 1, 0), ((1, 1), (0, 1), 0, 1), ((0, 1), (0, 0), -1, 0))


def region_boundary_edges(region):
    """Directed boundary edges {start corner: end corner} of a boolean region.

    Vectorised equivalent of scanning every pixel in row-major order and its
    four sides; only boundary sides reach Python, not every pixel.
    """
    yy, xx = np.nonzero(region)
    if not len(yy):
        return {}
    padded = np.pad(region, 1, constant_values=False)
    missing = np.stack([~padded[yy + 1 + dy, xx + 1 + dx] for _, _, dx, dy in _PIXEL_EDGES], axis=1)
    pixel, side = np.nonzero(missing)  # row-major: pixel order first, then side order
    starts = np.array([e[0] for e in _PIXEL_EDGES])
    ends = np.array([e[1] for e in _PIXEL_EDGES])
    ax = (xx[pixel] + starts[side, 0]).tolist()
    ay = (yy[pixel] + starts[side, 1]).tolist()
    bx = (xx[pixel] + ends[side, 0]).tolist()
    by = (yy[pixel] + ends[side, 1]).tolist()
    return dict(zip(zip(ax, ay), zip(bx, by)))


def raster_rooms(pg, index):
    from scipy import ndimage as ndi

    with Image.open(pg.image) as source:
        im = source.convert("L")
    im.thumbnail((1800, 1800))
    pixels = np.array(im)
    mask = pixels < 150
    # Bridge only one-pixel printing gaps; door-sized gaps remain explicit review issues.
    mask = ndi.binary_closing(mask, structure=np.ones((2, 2)))
    labels, n = ndi.label(~mask)
    border = set(np.unique(np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1]))))
    rooms = []
    sx, sy = pg.width / im.width, pg.height / im.height
    for lab, sl in enumerate(ndi.find_objects(labels), 1):
        if lab in border or sl is None:
            continue
        region = labels[sl] == lab
        count = int(region.sum())
        if count < 120 or count * sx * sy * pg.factor**2 < 0.7:
            continue
        x0, y0 = sl[1].start, sl[0].start
        edges = region_boundary_edges(region)
        rings = []
        while edges:
            start = next(iter(edges))
            cur = start
            ring = []
            for _ in range(len(edges) + 1):
                if cur not in edges:
                    break
                ring.append(cur)
                cur = edges.pop(cur)
                if cur == start:
                    break
            if len(ring) > 3:
                rings.append(ring)
        if not rings:
            continue
        ring = max(rings, key=area)
        simple = []
        for i, p in enumerate(ring):
            a, b = ring[i - 1], ring[(i + 1) % len(ring)]
            if (p[0] - a[0]) * (b[1] - p[1]) != (p[1] - a[1]) * (b[0] - p[0]):
                simple.append(((p[0] + x0) * sx, (p[1] + y0) * sy))
        if len(simple) > 700:
            continue
        # Text islands inside rooms are excluded from boundaries, not subtracted from floor area.
        texts = [x["text"] for x in pg.texts if inside(x["point"], simple) and ROOM_WORDS.search(x["text"])]
        rooms.append(
            Room(
                name=clean_name(" ".join(texts)) if texts else f"Mahal {len(rooms)+1}",
                page=index,
                floor=pg.name,
                polygon=simple,
                score=0.5,
                method="Görüntüde kapalı beyaz alan; kontrol gerekli",
            )
        )
    if not rooms:
        pg.warnings.append("Görüntüde kapalı oda bulunamadı. Açık kapıları kontrol edin veya sınırı planda çizin.")
    return rooms


def import_plan(path, progress=lambda x: None):
    kind = detect_format(path)
    try:
        if kind == "dwg":
            from building_io import convert_dwg

            pages = load_dxf(convert_dwg(path))
            for page in pages:
                page.source_path = str(path)
                page.source_kind = "DWG → DXF"
        elif kind == "dxf":
            pages = load_dxf(path)
        elif kind == "pdf":
            pages = load_pdf(path, progress)
        else:
            pages = load_image(path, progress)
    except ValueError:
        raise
    except Exception as error:
        raise ValueError(
            "Dosya okunamadı: içerik bozuk, şifreli veya desteklenmeyen özellik içeriyor. Kaynak uygulamada yeniden dışa aktarıp deneyin. "
            + type(error).__name__
        ) from error
    suffix = Path(path).suffix.lower()
    expected = {
        "dxf": {".dxf"},
        "dwg": {".dwg"},
        "pdf": {".pdf"},
        "image": {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".gif"},
    }
    if suffix not in expected[kind]:
        for page in pages:
            page.warnings.append(f"Dosya uzantısı içeriğiyle uyuşmuyor; içerik {kind.upper()} olarak okundu.")
    return pages


def analyse(pg, index):
    if pg.factor is None:
        return []
    if pg.source_kind in ["Görüntü", "Taranmış PDF"]:
        return raster_rooms(pg, index)
    from cad_analysis import analyze

    return analyze(pg, index)


def similar_symbols(pg, rect):
    """Raster template matching returns proposals for review, never automatic deductions."""
    from scipy.signal import fftconvolve

    if not pg.image:
        return []
    with Image.open(pg.image) as source:
        im = source.convert("L")
    im.thumbnail((1600, 1600))
    a = np.array(im, dtype=np.float32) / 255
    sx, sy = im.width / pg.width, im.height / pg.height
    x, y, w, h = rect
    x, y, w, h = round(x * sx), round(y * sy), round(w * sx), round(h * sy)
    if w < 8 or h < 8 or x < 0 or y < 0 or x + w > im.width or y + h > im.height:
        return []
    template = a[y : y + h, x : x + w]
    t = template - template.mean()
    energy = float((t * t).sum())
    if energy < 0.05:
        return []
    ones = np.ones(t.shape, dtype=np.float32)
    n = w * h
    sums = fftconvolve(a, ones, mode="valid")
    sumsq = fftconvolve(a * a, ones, mode="valid")
    corr = fftconvolve(a, t[::-1, ::-1], mode="valid") / np.sqrt(np.maximum((sumsq - sums * sums / n) * energy, 1e-10))
    result = []
    for _ in range(500):
        iy, ix = np.unravel_index(np.argmax(corr), corr.shape)
        score = float(corr[iy, ix])
        if score < 0.86:
            break
        result.append(dict(point=[(ix + w / 2) / sx, (iy + h / 2) / sy], score=score))
        corr[max(0, iy - h // 2) : iy + h // 2 + 1, max(0, ix - w // 2) : ix + w // 2 + 1] = -1
    return result
