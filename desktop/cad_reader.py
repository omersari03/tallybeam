"""DXF expansion with transformed source provenance; no layer-name dependency."""

from pathlib import Path
import math
from domain import PlanPage, inside, area

UNITS = {
    1: 0.0254,
    2: 0.3048,
    3: 1609.344,
    4: 0.001,
    5: 0.01,
    6: 1.0,
    7: 1000.0,
    8: 2.54e-8,
    9: 2.54e-5,
    10: 0.9144,
    11: 1e-10,
    12: 1e-9,
    13: 1e-6,
    14: 0.1,
    15: 10.0,
    16: 100.0,
    17: 1e9,
    18: 149597870700.0,
    19: 9.4607304725808e15,
    20: 3.085677581491367e16,
    21: 1200 / 3937,
    22: 100 / 3937,
    23: 3600 / 3937,
    24: 6336000 / 3937,
}
MAX_PATH_POINTS = 20000
MAX_TOTAL_POINTS = 160000


def unit_factor(doc):
    """($INSUNITS code, metres per drawing unit or None when undeclared)."""
    unit = int(doc.header.get("$INSUNITS", 0))
    return unit, UNITS.get(unit)


def layer_hidden(doc, layer):
    """True when CAD does not display the layer (off or frozen)."""
    if layer not in doc.layers:
        return False
    entry = doc.layers.get(layer)
    return entry.is_off() or entry.is_frozen()


def entity_hidden(doc, entity, layer=None):
    return bool(entity.dxf.get("invisible", 0)) or layer_hidden(
        doc, layer if layer is not None else entity.dxf.get("layer", "0")
    )


def is_xref_insert(doc, insert):
    name = insert.dxf.name
    return name in doc.blocks and doc.blocks[name].block.is_xref


class CadResourceLimit(ValueError):
    """Limits must abort import, never silently omit part of a measured plan."""


class CadInvalidGeometry(ValueError):
    """A malformed coordinate must not leak into bounds, scale or quantities."""


def read(path):
    import ezdxf
    from ezdxf import path as ep
    from ezdxf.math import arc_segment_count
    from ezdxf.xclip import XClip

    doc = ezdxf.readfile(path)
    unit, factor = unit_factor(doc)
    pg = PlanPage(
        name=Path(path).stem,
        factor=factor,
        scale_source=(
            "CAD birimi: " + {4: "mm", 5: "cm", 6: "m"}.get(unit, str(unit))
            if factor
            else "CAD birimi belirsiz; tek referans gerekli"
        ),
        source_kind="DXF",
        source_path=str(path),
    )
    pg.analysis = dict(
        engine="2.2",
        unit_code=unit,
        block_definitions=len(doc.blocks),
        layer_definitions=len(doc.layers),
        ignored={},
        source_origin=[],
        rules={"precision_mm": 1.0, "gap_mm": 3.0},
        curve_tolerance_mm=1.0,
    )
    skipped = pg.analysis["ignored"]
    count = 0
    point_count = 0

    def ignored(reason):
        skipped[reason] = skipped.get(reason, 0) + 1

    curve_tolerance = 0.001 / factor if factor else 0.5

    def vertices(vectors):
        nonlocal point_count
        result = []
        for v in vectors:
            if not all(math.isfinite(c) for c in v):
                raise CadInvalidGeometry("Çizimde sonlu olmayan koordinat bulundu.")
            if len(result) >= MAX_PATH_POINTS or point_count >= MAX_TOTAL_POINTS:
                raise CadResourceLimit(
                    "Eğri/çizgi ayrıntı sınırı aşıldı. Çizimi sadeleştirin veya katları ayrı dosyalar halinde yükleyin."
                )
            result.append([v.x, -v.y])
            point_count += 1
        return result

    def flatten(path):
        return vertices(path.flattening(curve_tolerance, segments=12))

    def handle(e):
        origin = getattr(e, "origin_of_copy", None)
        return e.dxf.get("handle") or (origin.dxf.get("handle") if origin is not None else "") or "?"

    def expand(entities, chain=(), inherited="", depth=0):
        nonlocal count
        if depth > 32:
            raise CadResourceLimit("Blok iç içe derinliği sınırı aşıldı; döngüsel blokları veya çizimi kontrol edin.")
        for e in entities:
            count += 1
            if count > 60000:
                raise ValueError("Çizim öğesi sınırı aşıldı; katları ayrı dosyalar halinde yükleyin.")
            layer = e.dxf.get("layer", "0")
            layer = inherited if layer == "0" and inherited else layer
            if e.dxf.get("invisible", 0):
                ignored("Gizli öğe")
                continue
            if layer_hidden(doc, layer):
                ignored("Kapalı/donmuş katman")
                continue
            token = "/".join(chain + (handle(e),))
            if e.dxftype() == "INSERT":
                if is_xref_insert(doc, e):
                    ignored("Dış referans (XREF)")
                    continue
                # Extension dictionaries also contain ordinary dynamic-block data.
                # Only an enabled spatial clipping path implies unhandled XCLIP.
                clip = XClip(e)
                if clip.has_clipping_path and clip.is_clipping_enabled:
                    ignored("Blok kırpma (XCLIP); tam blok gösteriliyor")
                if e.mcount > 1:
                    for n, instance in enumerate(e.multi_insert()):
                        yield from expand([instance], chain + (handle(e) + "#" + str(n),), layer, depth + 1)
                    continue
                p = e.ocs().to_wcs(e.dxf.insert)
                pg.symbols.append(
                    dict(
                        signature=e.dxf.name,
                        point=[p.x, -p.y],
                        attrs={a.dxf.tag: a.dxf.text for a in e.attribs},
                        handle=token,
                        layer=layer,
                    )
                )
                yield from expand(e.attribs, chain + (handle(e),), layer, depth + 1)
                yield from expand(
                    e.virtual_entities(skipped_entity_callback=lambda obj, reason: ignored("Blok: " + reason)),
                    chain + (handle(e),),
                    layer,
                    depth + 1,
                )
            else:
                yield e, dict(handle=token, layer=layer, type=e.dxftype())

    for e, meta in expand(doc.modelspace()):
        typ = e.dxftype()
        if typ in ("TEXT", "MTEXT", "ATTRIB"):
            st = e.plain_text() if typ == "MTEXT" else e.dxf.text
            if typ == "MTEXT":
                loc = e.dxf.insert
            else:
                # ALIGNED/FIT endpoints are not the text center, but TEXT's second
                # alignment point is required for centered/right/justified labels.
                alignment, a, b = e.get_placement()
                loc = b if b is not None and alignment.name not in ("ALIGNED", "FIT") else a
                if alignment.name in ("ALIGNED", "FIT") and b is not None:
                    loc = (a + b) * 0.5
                loc = e.ocs().to_wcs(loc)
            if not all(math.isfinite(c) for c in loc):
                raise CadInvalidGeometry("Çizim yazısında geçersiz koordinat bulundu.")
            pg.texts.append(dict(meta, text=st, point=[loc.x, -loc.y]))
            continue
        if typ == "HATCH":
            # Preserve hatch boundaries for review; do not promote decorative fill
            # strokes to walls or subtract furniture islands from floor areas.
            try:
                rings = [flatten(p) for p in ep.from_hatch(e)]
                rings = [ring[:-1] if math.dist(ring[0], ring[-1]) < 1e-7 else ring for ring in rings if len(ring) > 3]
                containers = {
                    i: [j for j, q in enumerate(rings) if i != j and area(q) > area(r) and inside(r[0], q)]
                    for i, r in enumerate(rings)
                }
                for i, ring in enumerate(rings):
                    if len(containers[i]) % 2 == 0:
                        holes = [
                            q
                            for j, q in enumerate(rings)
                            if len(containers[j]) == len(containers[i]) + 1 and i in containers[j]
                        ]
                        pg.polygons.append(dict(meta, points=ring, holes=holes, hatch=True))
            except (CadResourceLimit, CadInvalidGeometry):
                raise
            except (ValueError, TypeError, AttributeError):
                ignored("Tarama sınırı")
            continue
        if typ not in ("LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE"):
            ignored(typ)
            continue
        try:
            if typ in ("CIRCLE", "ARC"):
                radius = abs(e.dxf.radius)
                if not math.isfinite(radius):
                    raise CadInvalidGeometry("Yay yarıçapı sonlu olmalı.")
                # Native circular points avoid the extra cubic-Bézier error in
                # display paths. Check before ezdxf allocates its angle array.
                if radius and arc_segment_count(radius, math.tau, curve_tolerance) + 1 > MAX_PATH_POINTS:
                    raise CadResourceLimit("Eğri ayrıntı sınırı aşıldı; çizimi sadeleştirin.")
                pts = vertices(e.flattening(curve_tolerance))
            elif typ == "ELLIPSE":
                pts = vertices(e.flattening(curve_tolerance, segments=12))
            else:
                pts = flatten(ep.make_path(e))
            for a, b in zip(pts, pts[1:]):
                if math.dist(a, b) > 1e-10:
                    pg.lines.append([a, b])
                    pg.line_meta.append(dict(meta))
            if len(pts) > 3 and math.dist(pts[0], pts[-1]) < 1e-7 and typ in ("POLYLINE", "LWPOLYLINE"):
                pg.polygons.append(dict(meta, points=pts[:-1]))
        except (CadResourceLimit, CadInvalidGeometry):
            raise
        except (ValueError, TypeError, AttributeError):
            ignored(typ + " geometrisi")
    points = (
        [p for seg in pg.lines for p in seg]
        + [t["point"] for t in pg.texts]
        + [p for poly in pg.polygons for p in poly["points"]]
    )
    if not points:
        raise ValueError("Dosyada okunabilir plan geometrisi bulunamadı.")
    x0 = min(p[0] for p in points)
    y0 = min(p[1] for p in points)
    pg.width = max(p[0] for p in points) - x0
    pg.height = max(p[1] for p in points) - y0
    pg.analysis["source_origin"] = [x0, y0]
    pg.analysis["expanded_entities"] = count
    pg.analysis["flattened_points"] = point_count

    def move(p):
        return [p[0] - x0, p[1] - y0]

    pg.lines = [[move(a), move(b)] for a, b in pg.lines]
    for poly in pg.polygons:
        poly["points"] = [move(p) for p in poly["points"]]
        poly["holes"] = [[move(p) for p in ring] for ring in poly.get("holes", [])]
    for item in pg.texts + pg.symbols:
        item["point"] = move(item["point"])
    if skipped:
        pg.warnings.append("Bazı CAD öğeleri/kırpma bilgileri ayrıca kontrol edilmeli: " + ", ".join(skipped))
    return pg
