"""Restore axis transitions adjacent to source-supported diagonal strokes.

The conversion can connect the end of a horizontal source segment directly to
the start of a diagonal with an unsupported, almost vertical edge.  In an
orthogonal transition this edge should share the diagonal's x coordinate.
"""

import math

from shapely.geometry import LinearRing


def _parallel(a, b, c, d, tolerance=0.04):
    ux, uy = b[0] - a[0], b[1] - a[1]
    vx, vy = d[0] - c[0], d[1] - c[1]
    denom = math.hypot(ux, uy) * math.hypot(vx, vy)
    return bool(denom and abs(ux * vy - uy * vx) / denom <= tolerance)


def _restore_shoulder(points, source_contours):
    """Recover a sloped shoulder flattened between two near-vertical sides."""
    for reverse in (False, True):
        oriented = points[::-1] if reverse else points[:]
        for i in range(len(oriented)):
            p, a, b, c = (oriented[(i + k) % len(oriented)] for k in range(4))
            if not (p[0] == a[0] and p[1] < a[1] == b[1] < c[1]
                    and 100 <= a[0] - b[0] <= 300
                    and abs(c[0] - b[0]) <= 60):
                continue
            candidates = []
            for contour in source_contours:
                for j, segment in enumerate(contour):
                    if segment[0] != 'Q':
                        continue
                    u, control, v = segment[1:]
                    lo, hi = sorted((u, v), key=lambda q: q[0])
                    dx, dy = hi[0] - lo[0], hi[1] - lo[1]
                    length = math.hypot(dx, dy)
                    if not (80 <= dx <= 220 and .25 <= dy / dx <= .75 and
                            abs(dx * (control[1] - lo[1]) - dy * (control[0] - lo[0])) / length <= 3 and
                            math.dist(b, lo) <= 35 and
                            a[1] - 40 <= lo[1] < a[1] < hi[1] <= a[1] + 50):
                        continue
                    neighbour = contour[(j - 1) % len(contour)] if u == hi else contour[(j + 1) % len(contour)]
                    if neighbour[0] != 'Q':
                        continue
                    apex = neighbour[1] if neighbour[-1] == hi else neighbour[-1]
                    if not (hi[0] < apex[0] < a[0] and hi[1] <= apex[1] <= hi[1] + 20
                            and math.dist(apex, hi) <= 50):
                        continue
                    low_y = round(lo[1] + (b[0] - lo[0]) * dy / dx)
                    peak_y = round(lo[1] + (apex[0] - lo[0]) * dy / dx)
                    right_y = peak_y - (a[0] - apex[0])
                    if not (p[1] + 20 < right_y < a[1] and low_y < a[1]):
                        continue
                    candidates.append(((a[0], right_y), (round(apex[0]), peak_y), (b[0], low_y)))
            if len(candidates) != 1:
                continue
            q = oriented[i:] + oriented[:i]
            candidate = [q[0], *candidates[0], *q[3:]]
            result = LinearRing(candidate)
            if result.is_simple and result.is_ccw == LinearRing(oriented).is_ccw:
                return (candidate[::-1] if reverse else candidate), 1
    return points, 0


def repair(rings, source_contours):
    """Align near-vertical transitions when both adjoining edges have evidence.

    Restrict this to a short, unsupported connector between a horizontal edge
    and a source straight diagonal.  The source must start at both ends of the
    connector, with only a curved run between them.  The resulting ring must
    remain simple and retain its winding.
    """
    segments = [segment for contour in source_contours for segment in contour]
    lines = [s for s in segments if s[0] == 'L']
    curves = [s for s in segments if s[0] == 'Q']
    output, count = [], 0
    for ring in rings:
        points = list(ring)
        if len(points) < 4:
            output.append(points)
            continue
        ccw = LinearRing(points).is_ccw
        for reverse in (False, True):
            points = points[::-1] if reverse else points
            for index in range(len(points)):
                p, a, b, c = (points[(index + k) % len(points)] for k in range(4))
                dx, dy = b[0] - a[0], b[1] - a[1]
                if not (p[1] == a[1] and 3 <= abs(dx) <= 20 and
                        30 <= abs(dy) <= 110 and abs(dx) <= abs(dy) * .25 and
                        abs(c[0] - b[0]) >= 30 and abs(c[1] - b[1]) >= 30):
                    continue
                if not any(math.dist(a, endpoint) <= 3 for s in lines
                           if abs(s[1][1] - s[2][1]) <= .5
                           for endpoint in s[1:]):
                    continue
                if not any(min(math.dist(b, s[1]), math.dist(b, s[2])) <= 3
                           and _parallel(b, c, s[1], s[2]) for s in lines):
                    continue
                # A real near-vertical source line must never be squared off.
                if any(_parallel(a, b, s[1], s[2], .08) and
                       min(math.dist(a, q) for q in s[1:]) <= 5 for s in lines):
                    continue
                if not any(math.dist(a, q) <= 3 for s in curves for q in (s[1], s[-1])):
                    continue
                candidate = points[:]
                candidate[(index + 1) % len(points)] = (b[0], a[1])
                new_ring = LinearRing(candidate)
                if not new_ring.is_simple or new_ring.is_ccw != ccw:
                    continue
                points = candidate
                count += 1
                break
            if reverse:
                points.reverse()
        points, restored = _restore_shoulder(points, source_contours)
        count += restored
        output.append(points)
    return output, count
