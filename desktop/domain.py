"""Geometri, maliyet ve proje verileri. Arayüzden ve algılama motorundan bağımsızdır."""

from __future__ import annotations
from dataclasses import dataclass, field, asdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import math, json, sqlite3, os, uuid, zipfile, shutil, re, hashlib
from paths import data_root

VERSION = "2.3.0-preview"
ROOT = data_root()
ROOT.mkdir(parents=True, exist_ok=True)


def ident():
    return uuid.uuid4().hex


# --- Private working-copy cache -------------------------------------------
# Every import/open writes plan previews and source copies to
# ROOT/cache/<uuid>. Each folder records the PID of the process that owns it so
# a second running window (e.g. opened from an Excel trace link) never loses
# the files it is still using.
CACHE_OWNER_FILE = ".owner"
CACHE_GRACE_SECONDS = 24 * 3600  # owner gone: keep at least one day
CACHE_LEGACY_SECONDS = 7 * 24 * 3600  # folders from older versions (no owner)


def new_cache_dir():
    folder = ROOT / "cache" / ident()
    folder.mkdir(parents=True)
    (folder / CACHE_OWNER_FILE).write_text(str(os.getpid()), encoding="ascii")
    return folder


def _process_alive(pid):
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            # Access denied still means the process exists.
            return ctypes.get_last_error() == 5
        try:
            code = wintypes.DWORD()
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)  # POSIX only: signal 0 does not terminate anything
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def clean_cache(now=None):
    """Remove abandoned cache folders; returns the number of folders deleted.

    A folder is kept while its owner process is running. Folders without an
    owner marker (created by versions before 2.2.2) are removed after a week.
    """
    import time

    base = ROOT / "cache"
    if not base.is_dir():
        return 0
    now = time.time() if now is None else now
    removed = 0
    try:
        entries = list(base.iterdir())
    except OSError:
        return 0
    for folder in entries:
        if not folder.is_dir() or folder.is_symlink():
            continue
        try:
            age = now - folder.stat().st_mtime
            marker = folder / CACHE_OWNER_FILE
            if marker.is_file():
                try:
                    pid = int(marker.read_text(encoding="ascii").strip())
                except ValueError:
                    pid = -1
                if _process_alive(pid) or age < CACHE_GRACE_SECONDS:
                    continue
            elif age < CACHE_LEGACY_SECONDS:
                continue
        except OSError:
            continue
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            removed += 1
    return removed


def money(value):
    return float(Decimal(str(value)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def parse_number(value):
    text = str(value).strip().replace("\u00a0", "").replace(" ", "")
    if "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".") if text.rfind(",") > text.rfind(".") else text.replace(",", "")
    else:
        text = text.replace(",", ".")
    try:
        number = float(text)
    except (TypeError, ValueError):
        raise ValueError("Geçerli bir sayı yazın. Örnek: 1.250,50") from None
    if not math.isfinite(number):
        raise ValueError("Geçerli, sonlu bir sayı yazın.")
    return number


def area(points):
    return (
        abs(sum(x * b - a * y for (x, y), (a, b) in zip(points, points[1:] + points[:1]))) / 2
        if len(points) > 2
        else 0.0
    )


def perimeter(points):
    return sum(math.hypot(x - a, y - b) for (x, y), (a, b) in zip(points, points[1:] + points[:1]))


def inside(point, points):
    x, y = point
    hit = False
    for (a, b), (c, d) in zip(points, points[1:] + points[:1]):
        if (b > y) != (d > y) and x < (c - a) * (y - b) / (d - b) + a:
            hit = not hit
    return hit


def segment_distance(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    den = dx * dx + dy * dy
    t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / den)) if den else 0
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def simple_polygon(points):
    if not isinstance(points, (list, tuple)) or any(
        not isinstance(pt, (list, tuple))
        or len(pt) != 2
        or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in pt)
        for pt in points
    ):
        return False
    if len(points) < 3 or area(points) <= 1e-10:
        return False
    if len(points) > 128:
        from shapely.geometry import Polygon

        return Polygon(points).is_valid

    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def on_segment(a, b, c):
        return (
            abs(cross(a, b, c)) < 1e-10
            and min(a[0], b[0]) - 1e-10 <= c[0] <= max(a[0], b[0]) + 1e-10
            and min(a[1], b[1]) - 1e-10 <= c[1] <= max(a[1], b[1]) + 1e-10
        )

    n = len(points)
    for i in range(n):
        a, b = points[i], points[(i + 1) % n]
        if a == b:
            return False
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c, d = points[j], points[(j + 1) % n]
            if cross(a, b, c) * cross(a, b, d) < -1e-10 and cross(c, d, a) * cross(c, d, b) < -1e-10:
                return False
            if on_segment(a, b, c) or on_segment(a, b, d) or on_segment(c, d, a) or on_segment(c, d, b):
                return False
    return True


def rectangle_change(points, edge, offset, width, depth, cut=True):
    """Seçilen poligon kenarına dik dikdörtgen girinti/çıkıntı; köşe noktaları gerçek geometriyi oluşturur."""
    if not simple_polygon(points):
        raise ValueError("Önce oda sınırını düzeltin.")
    a, b = points[edge], points[(edge + 1) % len(points)]
    length = math.dist(a, b)
    if offset < 0 or width <= 0 or depth <= 0 or offset + width > length + 1e-8:
        raise ValueError("Girinti/çıkıntı seçilen kenarın içinde kalmalı.")
    dx, dy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    signed = sum(x * v - u * y for (x, y), (u, v) in zip(points, points[1:] + points[:1]))
    sign = (1 if signed > 0 else -1) * (1 if cut else -1)
    nx, ny = -dy * sign, dx * sign
    p = (a[0] + dx * offset, a[1] + dy * offset)
    q = (p[0] + dx * width, p[1] + dy * width)
    seq = (
        points[: edge + 1]
        + [p, (p[0] + nx * depth, p[1] + ny * depth), (q[0] + nx * depth, q[1] + ny * depth), q]
        + points[edge + 1 :]
    )
    clean = []
    for pt in seq:
        if not clean or math.dist(pt, clean[-1]) > 1e-8:
            clean.append(pt)
    if math.dist(clean[0], clean[-1]) < 1e-8:
        clean.pop()
    changed = True
    while changed and len(clean) > 3:
        changed = False
        for i, pt in enumerate(clean):
            a, b = clean[i - 1], clean[(i + 1) % len(clean)]
            if abs((pt[0] - a[0]) * (b[1] - pt[1]) - (pt[1] - a[1]) * (b[0] - pt[0])) < 1e-9:
                clean.pop(i)
                changed = True
                break
    if not simple_polygon(clean):
        raise ValueError("Bu değişiklik oda sınırını kesiyor. Konumu veya derinliği azaltın.")
    expected = area(points) + (-1 if cut else 1) * width * depth
    if expected <= 0 or abs(area(clean) - expected) > max(1e-7, area(points) * 1e-8):
        raise ValueError("Girinti/çıkıntı mevcut sınırı aşıyor. Derinliği veya genişliği azaltın.")
    return clean


@dataclass
class Material:
    id: str = field(default_factory=ident)
    name: str = "Yeni malzeme"
    brand: str = ""
    code: str = ""
    unit: str = "m²"
    price: float = 0.0
    labor: float = 0.0
    waste: float = 0.0


@dataclass
class Assignment:
    kind: str = "Parke"
    material: dict = field(default_factory=dict)


def validate_material(material):
    if not isinstance(material.name, str) or not material.name.strip():
        raise ValueError("Malzeme adı boş olamaz.")
    if material.unit not in ["m²", "m³", "m", "adet", "kg", "ton", "ay", "gün", "iş"]:
        raise ValueError("Geçerli bir malzeme birimi seçin.")
    if (
        any(
            isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0
            for v in [material.price, material.labor, material.waste]
        )
        or material.waste > 100
    ):
        raise ValueError("Fiyatlar negatif olamaz; fire %0–100 arasında olmalı.")


# Opening-to-room association distances (metres from the room boundary).
# Manual/legacy openings carry a measured width, so the tolerance grows with it.
# The CAD engine links accepted proposals that already sit on a wall line and
# therefore uses a fixed, stricter distance to avoid linking the opposite room.
OPENING_LINK_MIN_M = 0.25
OPENING_LINK_WIDTH_RATIO = 0.6
CAD_OPENING_LINK_M = 0.20


def boundary_distance(point, polygon):
    """Distance in drawing units from a point to a closed polygon's boundary."""
    return min(segment_distance(point, a, b) for a, b in zip(polygon, polygon[1:] + polygon[:1]))


def opening_link_tolerance(opening):
    return max(OPENING_LINK_MIN_M, opening.width * OPENING_LINK_WIDTH_RATIO)


def associate_openings(project, room):
    pg = project.pages[room.page]
    if not pg.factor:
        return
    room.opening_ids = [
        op.id
        for op in pg.openings
        if boundary_distance(op.point, room.polygon) * pg.factor <= opening_link_tolerance(op)
    ]
    room.openings_reviewed = False


def update_openings_for_room(project, room, edited, deleted_ids=()):
    """Removing a room association must not delete a shared opening elsewhere."""
    pg = project.pages[room.page]
    updates = {op.id: op for op in edited}
    deleted = set(deleted_ids)
    known = {op.id: op for op in pg.openings}
    if len(updates) != len(edited) or not deleted.issubset(known) or deleted.intersection(updates):
        raise ValueError("Geçersiz veya tekrarlanan açıklık kaydı.")
    for op in edited:
        if op.id not in known or op.kind not in ["Kapı", "Pencere"]:
            raise ValueError("Geçersiz açıklık.")
        if not math.isfinite(op.width) or op.width <= 0:
            raise ValueError("Açıklık genişliği sıfırdan büyük olmalı.")
        if op.height is not None and (not math.isfinite(op.height) or op.height <= 0):
            raise ValueError("Yükseklik pozitif olmalı; bilinmiyorsa boş bırakın.")
        if op.sill is not None and (not math.isfinite(op.sill) or op.sill < 0):
            raise ValueError("Parapet negatif olamaz.")
    changed_ids = {
        key
        for key, op in updates.items()
        if (op.kind, op.width, op.height, op.sill)
        != (known[key].kind, known[key].width, known[key].height, known[key].sill)
    }
    pg.openings = [updates.get(op.id, op) for op in pg.openings if op.id not in deleted]
    room.opening_ids = list(updates)
    for other in project.rooms:
        if other is not room and other.page == room.page:
            if (changed_ids | deleted).intersection(other.opening_ids):
                other.openings_reviewed = False
            other.opening_ids = [oid for oid in other.opening_ids if oid not in deleted]
    for proposal in pg.analysis.get("opening_proposals", []):
        if proposal.get("opening_id") in deleted:
            proposal["status"] = "rejected"
            proposal.pop("opening_id", None)
    room.openings_reviewed = True


@dataclass
class Opening:
    id: str = field(default_factory=ident)
    kind: str = "Kapı"
    point: list = field(default_factory=list)
    width: float = 0.0
    height: float | None = None
    sill: float | None = None
    measured_units: float | None = None
    block: str = ""
    confirmed: bool = False
    score: float = 0.6


@dataclass
class Room:
    id: str = field(default_factory=ident)
    name: str = "Mahal"
    floor: str = ""
    page: int = 0
    polygon: list = field(default_factory=list)
    holes: list = field(default_factory=list)
    height: float | None = None
    confirmed: bool = False
    score: float = 0.5
    method: str = ""
    opening_ids: list = field(default_factory=list)
    openings_reviewed: bool = False
    finishes: list = field(default_factory=list)
    repeat: int = 1
    ceiling_override: float | None = None
    tile_height: float | None = None
    extra_wall_deduct: float = 0.0
    extra_skirt_deduct: float = 0.0
    annotations: dict = field(default_factory=dict)
    wall_heights: list = field(default_factory=list)


@dataclass
class PlanPage:
    name: str = "Plan"
    image: str = ""
    width: float = 0
    height: float = 0
    factor: float | None = None
    scale_source: str = ""
    scale_confirmed: bool = False
    lines: list = field(default_factory=list)
    polygons: list = field(default_factory=list)
    texts: list = field(default_factory=list)
    openings: list = field(default_factory=list)
    symbols: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    source_kind: str = ""
    source_path: str = ""
    line_meta: list = field(default_factory=list)
    analysis: dict = field(default_factory=dict)


@dataclass
class Project:
    name: str = "Yeni proje"
    firm: str = ""
    client: str = ""
    notes: str = ""
    height: float | None = None
    door_height: float | None = None
    window_height: float | None = None
    window_sill: float | None = None
    vat: float = 0.0
    contingency: float = 0.0
    currency: str = "TL"
    building_area: float | None = None
    pages: list = field(default_factory=list)
    rooms: list = field(default_factory=list)
    extras: list = field(default_factory=list)
    audit: list = field(default_factory=list)
    building_polygons: list = field(default_factory=list)
    construction: dict = field(default_factory=dict)


def measure(project: Project, room: Room):
    pg = project.pages[room.page]
    f = pg.factor
    if f is None:
        return {
            "area": None,
            "perimeter": None,
            "wall": None,
            "paint": None,
            "tile": None,
            "skirt": None,
            "ceiling": None,
            "openings": None,
            "gross": None,
            "issues": ["Ölçek eksik"],
        }
    a = (area(room.polygon) - sum(area(h) for h in room.holes)) * f * f
    per = (perimeter(room.polygon) + sum(perimeter(h) for h in room.holes)) * f
    h = room.height if room.height is not None else project.height
    issues = []
    opening_area = 0.0
    door_width = 0.0
    tile_open = 0.0
    rings = [room.polygon] + room.holes
    lengths = [math.dist(a, b) * f for ring in rings for a, b in zip(ring, ring[1:] + ring[:1])]
    profile = room.wall_heights
    if profile and (
        len(profile) != len(lengths)
        or any(len(pair) != 2 or any(not math.isfinite(v) or v <= 0 for v in pair) for pair in profile)
    ):
        issues.append("Duvar yükseklik bölgeleri sınırla uyuşmuyor")
        profile = []
        h = None
    if room.annotations.get("multiple_heights") and not profile:
        h = None
        issues.append("Farklı yüksekliklerin hangi duvarlarda olduğu kontrol edilmeli")
    if profile:
        h = max(v for pair in profile for v in pair)
    tile_present = any(x.kind == "Duvar seramiği" for x in room.finishes)
    th = room.tile_height if room.tile_height is not None else h
    for op in pg.openings:
        if op.id not in room.opening_ids:
            continue
        oh = (
            op.height
            if op.height is not None
            else (project.door_height if op.kind == "Kapı" else project.window_height)
        )
        if oh is None:
            issues.append(op.kind + " yüksekliği eksik")
        else:
            opening_area += op.width * oh
        if op.kind == "Kapı":
            door_width += op.width
        sill = 0 if op.kind == "Kapı" else (op.sill if op.sill is not None else project.window_sill)
        if h is not None and oh is not None and (oh > h + 1e-6 or (sill is not None and sill + oh > h + 1e-6)):
            issues.append(op.kind + " açıklığı duvar yüksekliğini aşıyor")
        if tile_present and th is not None:
            if oh is None:
                pass
            elif h is not None and abs(th - h) < 1e-7:
                tile_open += op.width * oh
            elif sill is None:
                issues.append("Kısmi seramik için pencere parapeti eksik")
            else:
                tile_open += op.width * max(0, min(th, sill + oh) - sill)
    gross = (
        sum(length * (pair[0] + pair[1]) / 2 for length, pair in zip(lengths, profile))
        if profile
        else (per * h if h is not None else None)
    )
    wall = (
        gross - opening_area - room.extra_wall_deduct
        if gross is not None and not any("yüksekliği eksik" in x for x in issues)
        else None
    )
    tile = (per * min(th, h) - tile_open if th is not None and h is not None else None) if tile_present else 0.0
    if profile and tile_present and th is not None:

        def clipped_average(pair, cap):
            a, b = sorted(pair)
            if cap <= a:
                return cap
            if cap >= b:
                return (a + b) / 2
            return cap - (cap - a) ** 2 / (2 * (b - a))

        tile = sum(length * clipped_average(pair, th) for length, pair in zip(lengths, profile)) - tile_open
    if any("parapeti" in s or "yüksekliği eksik" in s for s in issues) and tile_present:
        tile = None
    paint = wall - tile if wall is not None and tile is not None else None
    skirt = per - door_width - room.extra_skirt_deduct
    if any("duvar yüksekliğini aşıyor" in issue for issue in issues):
        wall = tile = paint = None
    if any(v is not None and v < -0.001 for v in [a, wall, tile, paint, skirt]):
        issues.append("Düşüm veya kaplama alanı mevcut ölçüden fazla")
        a, wall, tile, paint, skirt = [
            None if v is not None and v < -0.001 else v for v in [a, wall, tile, paint, skirt]
        ]
    ceiling = room.ceiling_override if room.ceiling_override is not None else a
    if room.annotations.get("multiple_heights") and room.ceiling_override is None:
        ceiling = None
        issues.append("Farklı kotlu tavanın gerçek kaplama alanı kontrol edilmeli")
    return dict(
        area=a,
        perimeter=per,
        wall=wall,
        paint=paint,
        tile=tile,
        skirt=skirt,
        ceiling=ceiling,
        openings=opening_area,
        gross=gross,
        issues=issues,
    )


KINDS = {
    "Parke": ("area", "m²"),
    "Zemin seramiği": ("area", "m²"),
    "Duvar seramiği": ("tile", "m²"),
    "Duvar boyası": ("paint", "m²"),
    "Tavan": ("ceiling", "m²"),
    "Süpürgelik": ("skirt", "m"),
}


def cost_rows(p: Project):
    rows = []
    for room in p.rooms:
        m = measure(p, room)
        for a in room.finishes:
            key, unit = KINDS[a.kind]
            net = m[key]
            mat = a.material
            material = Material(**mat)
            if material.unit != unit:
                # One mis-configured finish must not abort every cost/report view.
                rows.append(
                    dict(
                        project=p.name,
                        room_id=room.id,
                        floor=room.floor,
                        room=room.name,
                        kind=a.kind,
                        group="İnce işler",
                        net=None,
                        unit=unit,
                        waste=material.waste,
                        order=None,
                        price=material.price,
                        labor_price=material.labor,
                        material=material.name,
                        material_total=None,
                        labor_total=None,
                        total=None,
                        issue=f"{a.kind} için malzeme birimi {unit} olmalı (seçili: {material.unit}).",
                    )
                )
                continue
            if net is not None:
                net *= room.repeat
            order = net * (1 + material.waste / 100) if net is not None else None
            mc = money(order * material.price) if order is not None else None
            lc = money(net * material.labor) if net is not None else None
            rows.append(
                dict(
                    project=p.name,
                    room_id=room.id,
                    floor=room.floor,
                    room=room.name,
                    kind=a.kind,
                    group="İnce işler",
                    net=net,
                    unit=unit,
                    waste=material.waste,
                    order=order,
                    price=material.price,
                    labor_price=material.labor,
                    material=material.name,
                    material_total=mc,
                    labor_total=lc,
                    total=money(mc + lc) if mc is not None else None,
                )
            )
    for x in p.extras:
        net = x["net"]
        order = net * (1 + x.get("waste", 0) / 100)
        mc = money(order * x["price"])
        lc = money(net * x.get("labor_price", 0))
        rows.append(
            dict(
                project=p.name,
                floor="",
                room="",
                kind=x["name"],
                group=x["group"],
                net=net,
                unit=x["unit"],
                waste=x.get("waste", 0),
                order=order,
                price=x["price"],
                labor_price=x.get("labor_price", 0),
                material=x["name"],
                material_total=mc,
                labor_total=lc,
                total=money(mc + lc),
            )
        )
    return rows


def totals(p):
    rows = cost_rows(p)
    base = money(sum(r["total"] or 0 for r in rows))
    extra = money(base * p.contingency / 100)
    tax = money((base + extra) * p.vat / 100)
    return dict(
        base=base,
        extra=extra,
        tax=tax,
        total=money(base + extra + tax),
        missing=sum(r["net"] is None or (not r["price"] and not r["labor_price"]) for r in rows),
    )


def issues(p):
    result = []
    if not p.pages:
        result.append("Önce bir plan yükleyin.")
    for i, pg in enumerate(p.pages):
        if pg.factor is None:
            result.append(f"{pg.name}: Tek referans ölçü gerekli.")
        elif not pg.scale_confirmed:
            result.append(f"{pg.name}: Ölçeği onaylayın.")
        result.extend(f"{pg.name}: {message}" for message in dict.fromkeys(pg.warnings))
    for r in p.rooms:
        if not r.confirmed:
            result.append(f"{r.name}: Sınırı görsel olarak kontrol edin.")
        if not r.openings_reviewed:
            result.append(f"{r.name}: Kapı/pencere boşluklarını kontrol edin.")
        if (
            r.height is None
            and p.height is None
            and any(a.kind in ["Duvar seramiği", "Duvar boyası"] for a in r.finishes)
        ):
            result.append("Standart duvar yüksekliği gerekli.")
        if not r.finishes:
            result.append(f"{r.name}: İmalat/malzeme seçilmedi.")
        result.extend(f"{r.name}: {s}" for s in measure(p, r)["issues"])
    result.extend(f"{row['room']}: {row['issue']}" for row in cost_rows(p) if row.get("issue"))
    if not p.rooms:
        result.append("Henüz onaylanacak mahal bulunmadı.")
    if totals(p)["missing"]:
        result.append("Bazı imalatların ölçüsü veya fiyatı eksik.")
    return list(dict.fromkeys(result))


class Library:
    def __init__(self, path=None):
        self.db = sqlite3.connect(path or ROOT / "library.sqlite")
        self.db.execute("create table if not exists materials(id text primary key,data text not null)")
        self.db.execute("create table if not exists symbols(signature text primary key,kind text not null)")
        self.db.execute("create table if not exists settings(key text primary key,data text not null)")
        if not self.list():
            for name, unit, waste in [
                ("Parke", "m²", 8),
                ("Zemin seramiği", "m²", 10),
                ("Duvar seramiği", "m²", 10),
                ("Duvar boyası", "m²", 5),
                ("Tavan boyası", "m²", 5),
                ("Süpürgelik", "m", 10),
            ]:
                self.save(Material(name=name, unit=unit, waste=waste))

    def list(self):
        return [Material(**json.loads(r[0])) for r in self.db.execute("select data from materials order by rowid")]

    def save(self, m):
        validate_material(m)
        self.db.execute(
            "insert or replace into materials values(?,?)", (m.id, json.dumps(asdict(m), ensure_ascii=False))
        )
        self.db.commit()

    def learn(self, signature, kind):
        self.db.execute("insert or replace into symbols values(?,?)", (signature, kind))
        self.db.commit()

    def symbol(self, s):
        r = self.db.execute("select kind from symbols where signature=?", (s,)).fetchone()
        return r[0] if r else None

    def setting(self, key, value=None):
        if value is not None:
            self.db.execute("insert or replace into settings values(?,?)", (key, json.dumps(value)))
            self.db.commit()
            return value
        r = self.db.execute("select data from settings where key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else None


def save_project(path, p):
    path = Path(path)
    data = asdict(p)
    tmp = path.with_name(path.name + "." + ident() + ".tmp")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for i, pg in enumerate(data["pages"]):
                # Projects are shared: keep the drawing name, not the user's folders.
                pg["source_path"] = re.split(r"[\\/]", pg["source_path"])[-1]
                if pg["image"]:
                    if not Path(pg["image"]).is_file():
                        raise ValueError("Plan görseli bulunamadı: " + pg["name"])
                    name = f"pages/{i}.png"
                    z.write(pg["image"], name)
                    pg["image"] = name
            for document in data.get("construction", {}).get("documents", []):
                source = document.get("stored_path")
                if source:
                    if not Path(source).is_file():
                        raise ValueError("Kaynak dosyası bulunamadı: " + document["name"])
                    suffix = Path(source).suffix.lower()
                    # Sources are recognised by content; a missing/unusual extension
                    # must not make the whole project unsavable.
                    if not re.fullmatch(r"\.[a-z0-9]{1,10}", suffix):
                        suffix = ".bin"
                    name = "sources/" + document["id"] + suffix
                    if not re.fullmatch(r"sources/[a-f0-9]{32}\.[a-z0-9]{1,10}", name):
                        raise ValueError("Geçersiz kaynak dosyası adı.")
                    z.write(source, name)
                    document["stored_path"] = name
            z.writestr("project.json", json.dumps({"version": 3, "project": data}, ensure_ascii=False, allow_nan=False))
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + ".bak"))
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def _check_project_data(p):
    """Validate untrusted archives before a project reaches UI or quantity calculations."""

    def number(v, label, minimum=0, optional=False, maximum=1e12):
        if v is None and optional:
            return
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < minimum or v > maximum:
            raise ValueError("Geçersiz " + label + ".")

    def point(pt):
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            raise ValueError("Geçersiz çizim koordinatı.")
        for v in pt:
            number(v, "çizim koordinatı", -1e12)

    def ring(points):
        if not isinstance(points, (list, tuple)) or len(points) > 10000 or not simple_polygon(points):
            raise ValueError("Geçersiz mahal geometrisi.")
        for pt in points:
            point(pt)

    def scalar_tree(value, depth=0):
        if depth > 100:
            raise ValueError("Proje verisi çok fazla iç içe kayıt içeriyor.")
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("Geçersiz sayısal veri.")
        if isinstance(value, dict):
            for v in value.values():
                scalar_tree(v, depth + 1)
        elif isinstance(value, list):
            for v in value:
                scalar_tree(v, depth + 1)

    scalar_tree(asdict(p))
    number(p.vat, "KDV oranı", maximum=100)
    number(p.contingency, "beklenmeyen gider oranı", maximum=100)
    for v in (p.height, p.door_height, p.window_height):
        number(v, "yükseklik", 1e-12, True)
    number(p.window_sill, "parapet", optional=True)
    number(p.building_area, "bina alanı", optional=True)
    if len(p.pages) > 500 or len(p.rooms) > 50000:
        raise ValueError("Proje çok fazla sayfa veya mahal içeriyor.")
    for pg in p.pages:
        number(pg.width, "sayfa genişliği")
        number(pg.height, "sayfa yüksekliği")
        number(pg.factor, "çizim ölçeği", 1e-12, True)
        if pg.image and (pg.width <= 0 or pg.height <= 0):
            raise ValueError("Görselli sayfa boyutu sıfırdan büyük olmalı.")
        if len(pg.lines) > 200000 or len(pg.texts) > 200000:
            raise ValueError("Sayfada çok fazla çizim öğesi var.")
        for ln in pg.lines:
            if len(ln) != 2:
                raise ValueError("Geçersiz çizgi.")
            for pt in ln:
                point(pt)
        for polygon in pg.polygons:
            for pt in polygon["points"]:
                point(pt)
            for hole in polygon.get("holes", []):
                for pt in hole:
                    point(pt)
        for text in pg.texts:
            point(text["point"])
            if not isinstance(text["text"], str):
                raise ValueError("Geçersiz çizim metni.")
        ids = set()
        for opening in pg.openings:
            if not isinstance(opening.id, str) or not opening.id or opening.id in ids:
                raise ValueError("Tekrarlanan veya geçersiz açıklık kimliği.")
            ids.add(opening.id)
            point(opening.point)
            if opening.kind not in ("Kapı", "Pencere"):
                raise ValueError("Geçersiz açıklık türü.")
            number(opening.width, "açıklık genişliği", 1e-12)
            number(opening.height, "açıklık yüksekliği", 1e-12, True)
            number(opening.sill, "parapet", optional=True)
            number(opening.measured_units, "açıklık referans ölçüsü", 1e-12, True)
    ids = set()
    for room in p.rooms:
        if not isinstance(room.id, str) or not room.id or room.id in ids:
            raise ValueError("Tekrarlanan veya geçersiz mahal kimliği.")
        ids.add(room.id)
        if type(room.page) is not int or not 0 <= room.page < len(p.pages):
            raise ValueError("Geçersiz mahal sayfası.")
        ring(room.polygon)
        if room.holes:
            from shapely.geometry import Polygon

            for hole in room.holes:
                ring(hole)
            if not Polygon(room.polygon, room.holes).is_valid:
                raise ValueError("Mahal iç boşlukları sınırın dışında veya birbiriyle çakışıyor.")
        if type(room.repeat) is not int or not 1 <= room.repeat <= 1000000:
            raise ValueError("Tekrar adedi 1–1.000.000 arasında tam sayı olmalı.")
        number(room.height, "mahal yüksekliği", 1e-12, True)
        number(room.tile_height, "seramik yüksekliği", optional=True)
        number(room.ceiling_override, "tavan alanı", optional=True)
        number(room.extra_wall_deduct, "duvar düşümü")
        number(room.extra_skirt_deduct, "süpürgelik düşümü")
        if room.wall_heights:
            if len(room.wall_heights) != sum(len(poly) for poly in [room.polygon] + room.holes):
                raise ValueError("Duvar yükseklik bölgeleri sınırla uyuşmuyor.")
            for pair in room.wall_heights:
                if len(pair) != 2:
                    raise ValueError("Geçersiz duvar yüksekliği.")
                for v in pair:
                    number(v, "duvar yüksekliği", 1e-12)
        known = {op.id for op in p.pages[room.page].openings}
        if len(set(room.opening_ids)) != len(room.opening_ids) or not set(room.opening_ids).issubset(known):
            raise ValueError("Mahal açıklık bağlantısı bulunamadı veya tekrarlanmış.")
        for finish in room.finishes:
            if finish.kind not in KINDS:
                raise ValueError("Desteklenmeyen imalat türü.")
            validate_material(Material(**finish.material))
    for extra in p.extras:
        if not isinstance(extra["name"], str) or not extra["name"].strip():
            raise ValueError("Geçersiz ek maliyet adı.")
        for key in ("net", "price", "labor_price", "waste"):
            number(extra.get(key, 0), "ek maliyet kalemi", maximum=100 if key == "waste" else 1e12)
        for key in ("group", "unit"):
            if not isinstance(extra[key], str):
                raise ValueError("Geçersiz ek maliyet alanı.")
    for shape in p.building_polygons:
        if (
            type(shape["page"]) is not int
            or not 0 <= shape["page"] < len(p.pages)
            or type(shape["repeat"]) is not int
            or shape["repeat"] < 1
        ):
            raise ValueError("Geçersiz bina sınırı.")
        ring(shape["polygon"])
    if p.construction:
        from building import validate

        validate(p)


def load_project(path):
    dest = ROOT / "cache" / ident()  # created only after the archive has been validated

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Proje verisinde tekrarlanan alan var: " + key)
            result[key] = value
        return result

    def invalid_constant(value):
        raise ValueError("Geçersiz sayısal veri: " + value)

    try:
        with zipfile.ZipFile(path) as z:
            members = z.infolist()
            names = [x.filename for x in members]
            if len(members) > 4096 or sum(x.file_size for x in members) > 512 * 1024 * 1024:
                raise ValueError("Proje dosyası çok büyük.")
            if len(set(names)) != len(names):
                raise ValueError("Proje arşivinde tekrarlanan dosya adı var.")
            for member in members:
                # ZipInfo normalizes backslashes on Windows; inspect the original name too.
                name = member.orig_filename
                if (
                    "\\" in name
                    or name.startswith("/")
                    or ".." in name.split("/")
                    or ":" in name
                    or member.flag_bits & 1
                    or (member.external_attr >> 16) & 0o170000 == 0o120000
                ):
                    raise ValueError("Proje arşivinde güvenli olmayan dosya kaydı var.")
            if z.getinfo("project.json").file_size > 128 * 1024 * 1024:
                raise ValueError("Proje verisi çok büyük.")
            payload = json.loads(
                z.read("project.json"), object_pairs_hook=unique_object, parse_constant=invalid_constant
            )
            if type(payload["version"]) is not int or payload["version"] not in (1, 2, 3):
                raise ValueError("Bu proje sürümü desteklenmiyor.")
            data = payload["project"]
            pages = []
            rooms = []
            for pd in data.pop("pages", []):
                pd["openings"] = [Opening(**x) for x in pd.get("openings", [])]
                pages.append(PlanPage(**pd))
            for rd in data.pop("rooms", []):
                rd["finishes"] = [Assignment(**x) for x in rd.get("finishes", [])]
                rooms.append(Room(**rd))
            p = Project(**data, pages=pages, rooms=rooms)
            _check_project_data(p)
            dest.mkdir(parents=True)
            (dest / CACHE_OWNER_FILE).write_text(str(os.getpid()), encoding="ascii")
            doc_ids = set()
            for document in p.construction.get("documents", []):
                source = document.get("stored_path")
                if source:
                    if not re.fullmatch(r"sources/[a-f0-9]{32}\.[a-z0-9]{1,10}", source):
                        raise ValueError("Geçersiz kaynak dosyası yolu.")
                    if document["id"] in doc_ids or Path(source).stem != document["id"]:
                        raise ValueError("Tekrarlanan veya geçersiz kaynak kimliği.")
                    doc_ids.add(document["id"])
                    if z.getinfo(source).file_size > 100 * 1024 * 1024:
                        raise ValueError("Kaynak dosyası 100 MB sınırını aşıyor.")
                    content = z.read(source)
                    if hashlib.sha256(content).hexdigest() != document["hash"]:
                        raise ValueError("Kaynak dosyasının içeriği kayıtla uyuşmuyor.")
                    out = dest / Path(source).name
                    out.write_bytes(content)
                    document["stored_path"] = str(out)
            for i, page in enumerate(p.pages):
                name = page.image
                if name:
                    if name != f"pages/{i}.png":
                        raise ValueError("Geçersiz görsel yolu.")
                    if z.getinfo(name).file_size > 100 * 1024 * 1024:
                        raise ValueError("Plan görseli çok büyük.")
                    out = dest / f"{i}.png"
                    out.write_bytes(z.read(name))
                    from PIL import Image

                    with Image.open(out) as preview:
                        if preview.format != "PNG" or preview.width * preview.height > 40_000_000:
                            raise ValueError("Geçersiz veya çok büyük proje görseli.")
                        preview.verify()
                    page.image = str(out)
            return p
    except Exception as error:
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        if isinstance(error, ValueError):
            raise
        raise ValueError(
            "Proje dosyası okunamadı; arşiv bozuk veya kayıt yapısı geçersiz. " + type(error).__name__
        ) from error
