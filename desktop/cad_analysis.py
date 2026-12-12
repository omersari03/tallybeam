"""Evidence-based CAD room proposals, annotation checks and floor partitioning."""

from __future__ import annotations
import copy, hashlib, json, math, re
from collections import defaultdict
from domain import (
    Room,
    area,
    perimeter,
    inside,
    segment_distance,
    simple_polygon,
    boundary_distance,
    CAD_OPENING_LINK_M,
)
from cad_topology import node_faces


def normal(text):
    return re.sub(r"\s+", " ", str(text).translate(str.maketrans("ıİşŞğĞüÜöÖçÇ", "iIsSgGuUoOcC")).upper()).strip()


def room_name(text):
    first = normal(text.split("\n")[0])
    if first.startswith("GENEL ALAN"):
        return "Ortak alan"
    first = re.sub(r"^ZEMIN\s+(?=WC|BANYO|MUTFAK|SALON|ODA)", "", first)
    if re.match(
        r"^(?:ODA\b|[A-Z0-9]+\s+ODASI\b|(?:YATAK|COCUK|CAMASIR|GIYINME|OTURMA|YEMEK|CALISMA)\s+ODASI\b|SALON\b|MUTFAK\b|BANYO\b|WC\b|HOL\b|KORIDOR\b|BALKON\b|TERAS\b|DEPO\b|ANTRE\b|OFIS\b|DUKKAN\b|KILER\b|ROOM\b|BEDROOM\b|KITCHEN\b|LIVING\b|OFFICE\b)",
        first,
    ):
        original = text.split("\n")[0].strip()
        original = re.sub(r"^ZEM[İI]N\s+(?=WC|BANYO|MUTFAK|SALON|ODA)", "", original, flags=re.I)
        return original[:100]
    return None


def floor_name(text):
    s = normal(text)
    if re.fullmatch(r"ZEMIN(?: KAT)?(?: PLANI)?", s):
        return "Zemin kat"
    m = re.fullmatch(r"(BODRUM|ASMA|CATI)(?: KAT)?(?: PLANI)?", s)
    if m:
        return {"BODRUM": "Bodrum", "ASMA": "Asma", "CATI": "Çatı"}[m[1]] + " kat"
    m = re.fullmatch(r"(\d+)\s*\.?\s*(?:NORMAL\s+)?KAT(?: PLANI)?", s)
    if m:
        return m[1] + ". kat"
    m = re.fullmatch(r"(\d+)\s*\.?\s*BODRUM(?: KAT)?(?: PLANI)?", s)
    if m:
        return m[1] + ". bodrum kat"
    return None


def bridges(lines, tolerance, grid):
    """Mutual-nearest dangling endpoints only. No door-sized closing."""

    def key(p):
        return tuple(round(v / grid) * grid for v in p)

    degree = defaultdict(set)
    for a, b in lines:
        a, b = key(a), key(b)
        if a != b:
            degree[a].add(b)
            degree[b].add(a)
    ends = [p for p, neighbors in degree.items() if len(neighbors) == 1]
    buckets = defaultdict(list)
    for p in ends:
        buckets[(math.floor(p[0] / tolerance), math.floor(p[1] / tolerance))].append(p)
    nearest = {}
    for p in ends:
        x, y = math.floor(p[0] / tolerance), math.floor(p[1] / tolerance)
        found = sorted(
            (math.dist(p, q), q)
            for dx in (-1, 0, 1)
            for dy in (-1, 0, 1)
            for q in buckets[(x + dx, y + dy)]
            if q != p and math.dist(p, q) <= tolerance
        )
        # Ambiguous endpoints require manual correction.
        if len(found) == 1:
            nearest[p] = found[0][1]
    return [[list(p), list(q)] for p, q in nearest.items() if p < q and nearest.get(q) == p]


def parse_notes(texts, factor):
    result = {"texts": texts, "areas": [], "heights": [], "finishes": []}
    for t in texts:
        s = normal(t["text"])
        handle = t.get("handle", "")
        for m in re.finditer(
            r"(?:\bALAN\s*[:=]?\s*)?(\d+(?:[.,]\d+)?)\s*(M[²2]|CM[²2]|MM[²2])\b|\bALAN\s*[:=]?\s*(\d+(?:[.,]\d+)?)(?!\d)",
            s,
        ):
            raw = float((m[1] or m[3]).replace(",", "."))
            unit = m[2]
            val = (
                raw * {"M2": 1, "M²": 1, "CM2": 0.0001, "CM²": 0.0001, "MM2": 0.000001, "MM²": 0.000001}.get(unit, 1)
                if unit
                else None
            )
            result["areas"].append(dict(value=raw, unit=unit or "", m2=val, handle=handle))
        for line in t["text"].split("\n"):
            line = normal(line)
            m = re.match(r"^(?:(GENEL|DUSUK)\s+)?H\s*[:=]\s*(\d+(?:[.,]\d+)?)\s*(CM|MM|M)?\b", line)
            if not m:
                continue  # electrical device elevation is not a wall height
            raw = float(m[2].replace(",", "."))
            unit = m[3]
            scale = {"CM": 0.01, "MM": 0.001, "M": 1.0}.get(unit, factor)
            metres = raw * scale if scale else None
            result["heights"].append(
                dict(
                    value=raw,
                    unit=unit or "",
                    metres=metres,
                    role="low" if m[1] == "DUSUK" else "general",
                    inferred_unit=not bool(unit),
                    handle=handle,
                )
            )
        for m in re.finditer(
            r"(ZEMIN|DUVAR|TAVAN)\s*:\s*([^\n]+)",
            t["text"].translate(str.maketrans("ıİşŞğĞüÜöÖçÇ", "iIsSgGuUoOcC")).upper(),
        ):
            value = m[2]
            kind = None
            if m[1] == "ZEMIN":
                kind = "Parke" if "PARKE" in value else "Zemin seramiği" if "SERAMIK" in value else None
            elif m[1] == "DUVAR":
                kind = "Duvar boyası" if "BOYA" in value else "Duvar seramiği" if "SERAMIK" in value else None
            elif "BOYA" in value:
                kind = "Tavan"
            if kind and kind not in result["finishes"]:
                result["finishes"].append(kind)
    values = {round(h["metres"], 5) for h in result["heights"] if h["metres"] is not None}
    result["multiple_heights"] = len(values) > 1
    return result


def inferred_units(pg):
    if pg.factor:
        return
    # Units are inferred only from at least three independent, explicit m² notes
    # with a consistent closed room polygon. A single note cannot calibrate CAD.
    votes = {}
    polygons = [p["points"] for p in pg.polygons if not p.get("hatch")]
    for t in pg.texts:
        notes = parse_notes([t], None)
        values = [a["m2"] for a in notes["areas"] if a["m2"] and a["m2"] > 0]
        shapes = [(i, p) for i, p in enumerate(polygons) if inside(t["point"], p) and area(p) > 0]
        if not values or not shapes:
            continue
        i, shape = min(shapes, key=lambda item: area(item[1]))
        actual = area(shape)
        # Repeated labels or copied outlines of one room are one piece of evidence.
        key = tuple(sorted(tuple(p) for p in shape))
        ratios = {f for f in (0.001, 0.01, 1.0) if all(abs(actual * f * f - value) / value < 0.03 for value in values)}
        votes[key] = votes.get(key, ratios) & ratios
    agreed = [next(iter(value)) for value in votes.values() if len(value) == 1]
    if len(agreed) >= 3 and len(agreed) == len(votes) and len(set(agreed)) == 1:
        pg.factor = agreed[0]
        pg.scale_source = "En az üç bağımsız kapalı mahalin açık alan notuyla tutarlı CAD birimi; doğrulayın"
        pg.analysis["inferred_unit"] = True


def analyze(pg, index):
    if not pg.factor:
        return []
    if not math.isfinite(pg.factor) or pg.factor <= 0:
        raise ValueError("Çizim ölçeği pozitif ve sonlu olmalı.")
    previous_messages = set(pg.analysis.get("messages", []))
    pg.warnings = [w for w in pg.warnings if w not in previous_messages]
    existing_messages = set(pg.warnings)
    f = pg.factor
    rules = pg.analysis.get("rules", {})
    grid = max(0.00001, min(0.002, float(rules.get("precision_mm", 1)) / 1000)) / f
    gap = max(grid, min(0.02 / f, float(rules.get("gap_mm", 3)) / 1000 / f))
    excluded = set(rules.get("exclude_layers", []))
    lines = [
        ln
        for i, ln in enumerate(pg.lines)
        if not excluded or i >= len(pg.line_meta) or pg.line_meta[i].get("layer") not in excluded
    ]
    virtual = bridges(lines, gap, grid) if gap > grid else []
    faces, stats = node_faces(lines, grid)
    repaired_faces, _ = node_faces(lines + virtual, grid) if virtual else ([], {})
    pg.analysis.update(topology=stats, virtual_closures=virtual, unresolved=[], excluded_layers=sorted(excluded))
    candidates = []
    seen = set()

    def add(poly, holes=None, meta=None):
        holes = holes or []
        ar = (area(poly) - sum(area(h) for h in holes)) * f * f
        per = perimeter(poly) * f
        if not 0.5 <= ar <= 3000 or not per or ar / per**2 < 0.006:
            return
        sig = tuple(sorted(tuple(round(v / grid) for v in p) for p in poly))
        if sig in seen:
            return
        if not simple_polygon(poly):
            return
        seen.add(sig)
        candidates.append((poly, holes, meta or {}, ar))

    for p in pg.polygons:
        if p.get("layer") not in excluded and (
            p.get("holes") or any(x in normal(p.get("layer", "")) for x in ("MAHAL", "ROOM", "AREA"))
        ):
            add(p["points"], p.get("holes"), p)
    for face in faces:
        add(face)
    for face in repaired_faces:
        add(face, meta={"repaired": True})
    candidates.sort(key=lambda c: c[3])
    seeds = []
    for t in pg.texts:
        name = room_name(t["text"])
        if not name:
            continue
        # Duplicated CAD text at the same anchor is common. Separated equal names
        # may describe two different rooms and must not silently become one room.
        if any(normal(s["name"]) == normal(name) and math.dist(s["point"], t["point"]) * f <= 0.01 for s in seeds):
            continue
        seeds.append(dict(t, name=name))

    def contained(t, c):
        return inside(t["point"], c[0]) and not any(inside(t["point"], h) for h in c[1])

    selected = {}
    rooms = []
    for t in seeds:
        matches = [(i, c) for i, c in enumerate(candidates) if contained(t, c)]
        if not matches:
            pg.analysis["unresolved"].append(
                dict(
                    name=t["name"],
                    point=t["point"],
                    handle=t.get("handle", ""),
                    reason="Etiket bulundu; kapalı sınır bulunamadı.",
                )
            )
            continue
        original = [(i, c) for i, c in matches if not c[2].get("repaired") and sum(contained(s, c) for s in seeds) <= 1]
        i, c = (original or matches)[0]
        selected.setdefault(i, []).append(t)
    if not seeds:
        # Preserve explicitly drawn/legacy closed room outlines, not arbitrary
        # furniture: an unlabeled nested face is not a room automatically.
        for i, c in enumerate(candidates):
            if c[2] or not any(
                area(q[0]) < area(c[0]) * 0.98 and all(inside(p, c[0]) for p in q[0]) for q in candidates if q is not c
            ):
                selected[i] = []
    for i, labels in selected.items():
        poly, holes, meta, ar = candidates[i]
        if len(labels) > 1:
            for t in labels:
                pg.analysis["unresolved"].append(
                    dict(name=t["name"], point=t["point"], reason="Aynı sınır içinde birden fazla mahal adı var.")
                )
            continue
        # Large outlines enclosing other labeled candidate faces are not rooms.
        if any(
            j != i and labels2 and candidates[j][3] < ar * 0.98 and all(inside(p, poly) for p in candidates[j][0])
            for j, labels2 in selected.items()
        ):
            for t in labels:
                pg.analysis["unresolved"].append(
                    dict(name=t["name"], point=t["point"], reason="İç içe sınır / mahal birleşmesi kontrol edilmeli.")
                )
            continue
        texts = [t for t in pg.texts if inside(t["point"], poly) and not any(inside(t["point"], h) for h in holes)]
        notes = parse_notes(texts, f)
        notes["source_handles"] = list(dict.fromkeys(t.get("handle", "") for t in texts))
        notes["seed"] = labels[0]["point"] if labels else poly[0]
        notes["virtual_closures"] = [
            edge
            for edge in virtual
            if meta.get("repaired")
            and any(
                segment_distance(edge[0], a, b) <= grid * 2 and segment_distance(edge[1], a, b) <= grid * 2
                for a, b in zip(poly, poly[1:] + poly[:1])
            )
        ]
        room = Room(
            name=labels[0]["name"] if labels else f"Mahal {len(rooms)+1}",
            page=index,
            floor=pg.name,
            polygon=poly,
            holes=holes,
            annotations=notes,
            method="CAD: kesişimleri çözülmüş kapalı poligon + mahal yazıları",
            score=0.88 if labels else 0.5,
        )
        heights = [h["metres"] for h in notes["heights"] if h["metres"] and 0.5 < h["metres"] < 20]
        if heights and not notes["multiple_heights"]:
            room.height = heights[0]
        reasons = note_issues(pg, room)
        room.score = max(0.35, room.score - min(0.4, len(reasons) * 0.06))
        rooms.append(room)
    if pg.analysis["unresolved"]:
        pg.warnings.append(str(len(pg.analysis["unresolved"])) + " mahal etiketi için sınır kontrolü gerekiyor.")
    if not rooms:
        pg.warnings.append("Mahal sınırı bulunamadı; tek referans/kapalı sınır kontrolü gerekli.")
    uncovered = []
    for poly, holes, meta, ar in candidates:
        if meta.get("repaired") or any(
            inside(t["point"], poly) and not any(inside(t["point"], h) for h in holes) for t in seeds
        ):
            continue
        # An interior sample, not the bounding-box center, also handles L shapes.
        point = [sum(p[k] for p in poly) / len(poly) for k in (0, 1)]
        if not inside(point, poly):
            point = next(
                (
                    [sum(p[k] for p in (poly[i - 1], p, poly[(i + 1) % len(poly)])) / 3 for k in (0, 1)]
                    for i, p in enumerate(poly)
                    if inside(
                        [sum(v[k] for v in (poly[i - 1], p, poly[(i + 1) % len(poly)])) / 3 for k in (0, 1)], poly
                    )
                ),
                poly[0],
            )
        if any(inside(point, r.polygon) and not any(inside(point, h) for h in r.holes) for r in rooms):
            continue
        uncovered.append(
            dict(points=poly, area_m2=ar, reason="Etiketsiz kapalı bölge; mahal, sabit eşya veya boşluk olabilir.")
        )
    pg.analysis["unlabeled_candidates"] = uncovered[:200]
    if uncovered:
        pg.warnings.append(f"{len(uncovered)} etiketsiz kapalı bölge var; plandaki kesikli alanları kontrol edin.")
    detect_opening_proposals(pg, rooms)
    for r in rooms:
        r.opening_ids = [o.id for o in pg.openings if boundary_distance(o.point, r.polygon) * f <= CAD_OPENING_LINK_M]
    pg.analysis["messages"] = [w for w in pg.warnings if w not in existing_messages]
    return rooms


def note_issues(pg, room):
    a = room.annotations
    if not a:
        return []
    result = []
    actual = (area(room.polygon) - sum(area(h) for h in room.holes)) * (pg.factor or 0) ** 2
    areas = [x["m2"] for x in a.get("areas", []) if x.get("m2") is not None]
    if not a.get("areas"):
        result.append("Karşılaştırılacak yazılı alan yok")
    if any(x.get("m2") is None for x in a.get("areas", [])):
        result.append("Alan notunun birimi yazılmamış; m² kabul edilmedi")
    if len(set(areas)) > 1:
        result.append("Birden fazla farklı alan notu var")
    for val in areas:
        if abs(actual - val) > max(0.1, val * 0.03):
            result.append(f"Yazılı alan {val:g} m² ile geometri {actual:.3f} m² farklı")
    if a.get("multiple_heights") and not room.wall_heights:
        result.append("Birden fazla yükseklik var; duvar bölgeleri gerekli")
    if any(h.get("inferred_unit") for h in a.get("heights", [])):
        result.append("Yükseklik birimi CAD biriminden yorumlandı; kontrol edin")
    if a.get("virtual_closures"):
        result.append("Küçük çizim boşluğu sanal olarak bağlandı")
    if not a.get("heights"):
        result.append("Mahal yüksekliği çizimden okunamadı")
    return result


def review_signature(pg, room):
    notes = {k: v for k, v in room.annotations.items() if k not in ("review_hash", "review_note")}
    data = [room.polygon, room.holes, pg.factor, notes, room.height, room.wall_heights, room.ceiling_override]
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def notes_reviewed(pg, room):
    return (
        not room.annotations
        or not note_issues(pg, room)
        or room.annotations.get("review_hash") == review_signature(pg, room)
    )


def approve_notes(pg, room, note):
    if not note.strip():
        raise ValueError("Kontrol sonucunu kısa bir notla belirtin.")
    room.annotations["review_note"] = note.strip()
    room.annotations["review_hash"] = review_signature(pg, room)


def region_signature(pg, rooms):
    data = [pg.factor, pg.analysis.get("unlabeled_candidates", []), [(r.id, r.polygon, r.holes) for r in rooms]]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def detect_opening_proposals(pg, rooms):
    """Semantic LINE proposals, never automatic certainty or floor deductions.

    Anonymous window component INSERTs are deliberately not counted as windows.
    Named explicit dimensions from the old reader remain available.
    """
    if not pg.line_meta:
        return
    f = pg.factor
    seen = set()
    proposals = []
    for (a, b), meta in zip(pg.lines, pg.line_meta):
        layer = normal(meta.get("layer", ""))
        width = math.dist(a, b) * f
        if meta.get("type") != "LINE" or not 0.55 <= width <= 3.5:
            continue
        kind = (
            "Kapı" if re.search(r"KAPI|DOOR", layer) else "Pencere" if re.search(r"CAM|WINDOW|PENCERE", layer) else None
        )
        if not kind:
            continue
        midpoint = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
        owners = [
            r
            for r in rooms
            if min(segment_distance(midpoint, c, d) for c, d in zip(r.polygon, r.polygon[1:] + r.polygon[:1])) * f
            <= 0.15
        ]
        if not owners:
            continue
        # Doors on an exterior edge might actually be window drafting. Keep a
        # proposal and require explicit type review before creating an Opening.
        signature = tuple(sorted(tuple(round(v * f, 3) for v in p) for p in (a, b)))
        if signature in seen:
            continue
        seen.add(signature)
        proposals.append(
            dict(
                kind=kind,
                point=midpoint,
                edge=[a, b],
                width=width,
                handle=meta.get("handle", ""),
                layer=meta.get("layer", ""),
                rooms=[r.id for r in owners],
                reason="Katman + sınır konumu; tür / açıklık genişliği kontrol edilmeli",
                status="proposal",
            )
        )
    # Parallel glazing lines are a single proposed aperture, not several windows.
    kept = []
    for p in proposals:
        if any(
            p["kind"] == q["kind"]
            and abs(p["width"] - q["width"]) < 0.08
            and math.dist(p["point"], q["point"]) * f < 0.20
            for q in kept
        ):
            continue
        kept.append(p)
    previous = {p.get("handle"): p for p in pg.analysis.get("opening_proposals", [])}
    for p in kept:
        old = previous.get(p["handle"])
        existing = next(
            (o for o in pg.openings if o.block == p["handle"] and math.dist(o.point, p["point"]) * f < 0.02), None
        )
        if existing:
            p.update(status="accepted", opening_id=existing.id, kind=existing.kind)
        elif old and old.get("status") == "rejected" and math.dist(old["point"], p["point"]) * f < 0.02:
            p["status"] = "rejected"
    pg.analysis["opening_proposals"] = kept


def split_floors(pg):
    """Partition disconnected floor layouts by nearby unambiguous floor labels.

    Geometry stays in the source coordinate frame. Cropping is a display concern;
    source tracing and reanalysis retain the same coordinates.
    """
    floors = [dict(t, name=floor_name(t["text"])) for t in pg.texts if floor_name(t["text"])]
    if not floors:
        return [pg]
    rooms = analyze(pg, 0)
    if not rooms:
        return [pg]
    groups = defaultdict(list)
    for room in rooms:
        point = room.annotations["seed"]
        dist = sorted((math.dist(point, t["point"]), i) for i, t in enumerate(floors))
        if len(dist) > 1 and dist[0][0] > dist[1][0] * 0.85:
            pg.warnings.append("Kat etiketleri bazı mahallere aynı uzaklıkta; kat ayrımı yapılmadı.")
            return [pg]
        groups[dist[0][1]].append(room)
    if len(groups) == 1:
        i = next(iter(groups))
        pg.name = floors[i]["name"]
        pg.analysis["floor_detected"] = True
        return [pg]
    boxes = {}
    margin = 0.5 / (pg.factor or 1)
    for i, rs in groups.items():
        pts = [p for r in rs for p in r.polygon]
        boxes[i] = [
            min(p[0] for p in pts) - margin,
            min(p[1] for p in pts) - margin,
            max(p[0] for p in pts) + margin,
            max(p[1] for p in pts) + margin,
        ]
    for i, box in boxes.items():
        for j, other in boxes.items():
            if (
                i < j
                and min(box[2], other[2]) > max(box[0], other[0])
                and min(box[3], other[3]) > max(box[1], other[1])
            ):
                pg.warnings.append("Kat bölgeleri iç içe; otomatik ayırma yerine kat kontrolü gerekli.")
                return [pg]
    result = []
    for i, rs in groups.items():
        box = boxes[i]
        cp = copy.deepcopy(pg)
        cp.name = floors[i]["name"]
        cp.analysis["floor_detected"] = True
        cp.analysis["floor_label"] = floors[i]
        cp.analysis["view_bounds"] = box

        def contains(p):
            return box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3]

        selected = [n for n, (a, b) in enumerate(pg.lines) if contains(a) or contains(b)]
        cp.lines = [pg.lines[n] for n in selected]
        cp.line_meta = [pg.line_meta[n] for n in selected] if pg.line_meta else []
        cp.polygons = [p for p in pg.polygons if all(contains(pt) for pt in p["points"])]
        cp.texts = [t for t in pg.texts if contains(t["point"]) or t is floors[i]]
        cp.symbols = [s for s in pg.symbols if contains(s["point"])]
        cp.openings = [o for o in pg.openings if contains(o.point)]
        cp.analysis.pop("opening_proposals", None)
        cp.analysis.pop("unresolved", None)
        result.append(cp)

    def order(p):
        # Bottom-up: 2. bodrum < 1. bodrum < zemin < 1. kat < ... < unnumbered (çatı/asma)
        name = normal(p.name)
        number = re.search(r"\d+", name)
        if "BODRUM" in name:
            return -100 - (int(number[0]) if number else 1)
        if "ZEMIN" in name:
            return 0
        return int(number[0]) if number else 100

    return sorted(result, key=order)
