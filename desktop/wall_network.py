"""Shared-wall candidates. Finish faces stay separate; physical segments are unique.

Close parallel faces require review: proximity does not prove wall construction.
No masonry element is silently created from these proposals.
"""

import math, hashlib, json
from domain import inside


def shared_walls(rooms, factor, max_thickness=0.4):
    if not math.isfinite(factor) or factor <= 0 or not math.isfinite(max_thickness) or max_thickness < 0:
        raise ValueError("Duvar eşleştirme ölçeği pozitif; kalınlık sınırı sonlu ve negatif olmayan bir sayı olmalı.")
    edges = []
    for r in rooms:
        for i, (a, b) in enumerate(zip(r.polygon, r.polygon[1:] + r.polygon[:1])):
            a = [v * factor for v in a]
            b = [v * factor for v in b]
            length = math.dist(a, b)
            if length > 0.05:
                edges.append((r, i, a, b, length))
    result = []
    seen = set()
    for j, (r, i, a, b, length) in enumerate(edges):
        u = [(b[k] - a[k]) / length for k in (0, 1)]
        normal = [-u[1], u[0]]
        for s, n, c, d, other_length in edges[j + 1 :]:
            if s.id == r.id or s.page != r.page:
                continue
            v = [(d[k] - c[k]) / other_length for k in (0, 1)]
            if abs(u[0] * v[1] - u[1] * v[0]) > 0.003:
                continue
            offset = sum((c[k] - a[k]) * normal[k] for k in (0, 1))
            if abs(offset) > max_thickness:
                continue
            t0, t1 = sorted(sum((p[k] - a[k]) * u[k] for k in (0, 1)) for p in (c, d))
            lo = max(0, t0)
            hi = min(length, t1)
            if hi - lo < 0.15:
                continue
            pa = [a[k] + lo * u[k] + offset * 0.5 * normal[k] for k in (0, 1)]
            pb = [a[k] + hi * u[k] + offset * 0.5 * normal[k] for k in (0, 1)]
            middle = [(pa[k] + pb[k]) / (2 * factor) for k in (0, 1)]
            # A partition face pointing into the neighbor's room is not a wall gap.
            if abs(offset) > 0.005 and (inside(middle, r.polygon) or inside(middle, s.polygon)):
                continue
            key = (tuple(sorted((r.id, s.id))), tuple(sorted(tuple(round(v, 3) for v in p) for p in (pa, pb))))
            if key in seen:
                continue
            seen.add(key)
            result.append(
                dict(
                    id=hashlib.sha256(json.dumps(key).encode()).hexdigest()[:24],
                    rooms=[r.id, s.id],
                    names=[r.name, s.name],
                    edge_indices=[i, n],
                    geometry=[pa, pb],
                    length=hi - lo,
                    thickness=abs(offset) if abs(offset) > 0.005 else None,
                    method="Ortak sınır" if abs(offset) <= 0.005 else "Yakın paralel yüzler; kalınlık kontrolü",
                )
            )
    return result


def room_source_state(project, identities):
    result = {}
    rooms = {r.id: r for r in project.rooms}
    for key in identities:
        r = rooms.get(key)
        if r is None:
            result[key] = None
            continue
        pg = project.pages[r.page]
        geometry = [
            r.polygon,
            r.holes,
            pg.factor,
            r.height or project.height,
            r.wall_heights,
            [(o.id, o.width, o.height, o.sill) for o in pg.openings if o.id in r.opening_ids],
        ]
        result[key] = hashlib.sha256(json.dumps(geometry, sort_keys=True).encode()).hexdigest()
    return result
