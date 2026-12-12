"""Deterministic planar graph construction; no GPU or network service required."""

import math
from collections import defaultdict, deque


def node_faces(lines, tolerance, limit=40000):
    """Node crossings/T-junctions/collinear overlaps on a declared precision grid.

    This does not bridge door-sized gaps. Returned coordinates differ from source
    by at most the grid rounding plus intersection round-off. Dangles are counted.
    """
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("Geometri toleransı pozitif ve sonlu olmalı.")

    def snap(p):
        return (round(p[0] / tolerance) * tolerance, round(p[1] / tolerance) * tolerance)

    unique = {}
    for a, b in lines:
        if not all(math.isfinite(v) for p in (a, b) for v in p):
            raise ValueError("Çizimde geçersiz koordinat var; ilgili CAD öğesini kontrol edin.")
        a, b = snap(a), snap(b)
        if a == b:
            continue
        key = tuple(sorted((a, b)))
        unique[key] = key
        if len(unique) > limit:
            raise ValueError("Analiz çizgi sınırı aşıldı; katları ayrı dosyalar olarak alın.")
    edges = list(unique.values())
    if len(edges) > limit:
        raise ValueError("Analiz çizgi sınırı aşıldı; katları ayrı dosyalar olarak alın.")
    if not edges:
        return [], {"segments": 0, "dangles": 0, "faces": 0, "precision": tolerance}
    lengths = sorted(math.dist(a, b) for a, b in edges)
    cell = max(lengths[len(lengths) // 2] * 2, tolerance * 50)
    # Bound bucket growth for long lines spanning the whole drawing.
    xs = [p[0] for e in edges for p in e]
    ys = [p[1] for e in edges for p in e]
    cell = max(cell, max(max(xs) - min(xs), max(ys) - min(ys)) / 100)
    buckets = defaultdict(list)
    pairs = set()
    splits = [{0.0, 1.0} for _ in edges]
    bounds = []
    for i, (a, b) in enumerate(edges):
        x0, x1 = sorted([a[0], b[0]])
        y0, y1 = sorted([a[1], b[1]])
        bounds.append((x0, y0, x1, y1))
        for x in range(math.floor(x0 / cell), math.floor(x1 / cell) + 1):
            for y in range(math.floor(y0 / cell), math.floor(y1 / cell) + 1):
                key = (x, y)
                for j in buckets[key]:
                    pairs.add((j, i))
                buckets[key].append(i)
                if len(pairs) > 2000000:
                    raise ValueError(
                        "Çok yoğun üst üste çizgiler var. İlgili katı ayırın veya tekrar eden çizgileri temizleyin."
                    )

    def cross(a, b):
        return a[0] * b[1] - a[1] * b[0]

    for i, j in pairs:
        ai, bi, ci, di = bounds[i]
        aj, bj, cj, dj = bounds[j]
        if (
            ci < aj - tolerance * 1e-6
            or cj < ai - tolerance * 1e-6
            or di < bj - tolerance * 1e-6
            or dj < bi - tolerance * 1e-6
        ):
            continue
        a, b = edges[i]
        c, d = edges[j]
        r = (b[0] - a[0], b[1] - a[1])
        s = (d[0] - c[0], d[1] - c[1])
        ca = (c[0] - a[0], c[1] - a[1])
        den = cross(r, s)
        if abs(den) > tolerance * tolerance * 1e-7:
            t = cross(ca, s) / den
            u = cross(ca, r) / den
            if -1e-9 <= t <= 1 + 1e-9 and -1e-9 <= u <= 1 + 1e-9:
                splits[i].add(max(0.0, min(1.0, t)))
                splits[j].add(max(0.0, min(1.0, u)))
        elif abs(cross(ca, r)) < tolerance * tolerance * 1e-4:
            rr = r[0] ** 2 + r[1] ** 2
            ss = s[0] ** 2 + s[1] ** 2
            for point in (c, d):
                t = ((point[0] - a[0]) * r[0] + (point[1] - a[1]) * r[1]) / rr
                if 0 < t < 1:
                    splits[i].add(t)
            for point in (a, b):
                u = ((point[0] - c[0]) * s[0] + (point[1] - c[1]) * s[1]) / ss
                if 0 < u < 1:
                    splits[j].add(u)
    adj = defaultdict(set)
    for (a, b), positions in zip(edges, splits):
        pts = [snap((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))) for t in sorted(positions)]
        for u, v in zip(pts, pts[1:]):
            if u != v:
                adj[u].add(v)
                adj[v].add(u)
    queue = deque(p for p, n in adj.items() if len(n) < 2)
    dangles = 0
    while queue:
        p = queue.popleft()
        for q in list(adj[p]):
            adj[q].discard(p)
            dangles += 1
            if len(adj[q]) == 1:
                queue.append(q)
        adj[p].clear()
    ordered = {p: sorted(n, key=lambda q: math.atan2(q[1] - p[1], q[0] - p[0])) for p, n in adj.items() if n}
    position = {p: {q: i for i, q in enumerate(n)} for p, n in ordered.items()}
    used = set()
    faces = []
    directed_edges = sum(map(len, ordered.values()))
    for a, neighbors in ordered.items():
        for b in neighbors:
            if (a, b) in used:
                continue
            u, v = a, b
            ring = []
            for _ in range(directed_edges + 1):
                if (u, v) in used:
                    break
                used.add((u, v))
                ring.append(u)
                n = ordered[v]
                w = n[(position[v][u] - 1) % len(n)]
                u, v = v, w
                if (u, v) == (a, b):
                    signed = sum(x * t - z * y for (x, y), (z, t) in zip(ring, ring[1:] + ring[:1]))
                    if signed > tolerance * tolerance and len(ring) == len(set(ring)):
                        # Remove only collinear points; retain real recesses and corners.
                        clean = []
                        for k, p in enumerate(ring):
                            prev, nxt = ring[k - 1], ring[(k + 1) % len(ring)]
                            if (
                                abs(cross((p[0] - prev[0], p[1] - prev[1]), (nxt[0] - p[0], nxt[1] - p[1])))
                                > tolerance * tolerance * 0.01
                            ):
                                clean.append(list(p))
                        if len(clean) >= 3:
                            faces.append(clean)
                    break
    return faces, {
        "segments": len(edges),
        "duplicates_removed": len(lines) - len(edges),
        "dangles": dangles,
        "faces": len(faces),
        "precision": tolerance,
    }
