"""Recover large missing bevels from the source outline, without glyph names."""

import math

from shapely.geometry import LinearRing, LineString, Point, Polygon

from shape_repairs import filled_region


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _replacement(a, v, b, size):
    """Return points on a horizontal and a near-vertical edge, 45 degrees apart."""
    first = (a[0] - v[0], a[1] - v[1])
    second = (b[0] - v[0], b[1] - v[1])
    if abs(first[1]) <= .5 and abs(second[1]) >= 3 * abs(second[0]):
        horizontal, vertical, reverse = first, second, False
    elif abs(second[1]) <= .5 and abs(first[1]) >= 3 * abs(first[0]):
        horizontal, vertical, reverse = second, first, True
    else:
        return None
    if not vertical[1] or not horizontal[0]:
        return None
    sign = 1 if horizontal[0] > 0 else -1
    q = (v[0] + vertical[0] * size / abs(vertical[1]),
         v[1] + vertical[1] * size / abs(vertical[1]))
    p = (q[0] + sign * size, v[1])
    if not 0 < sign * (p[0] - v[0]) < abs(horizontal[0]):
        return None
    if size >= abs(vertical[1]):
        return None
    result = (tuple(round(x) for x in p), tuple(round(x) for x in q))
    return result[::-1] if reverse else result


def align_bevels(rings, src_segs):
    """Align a source-supported bevel between a horizontal and slanted edge."""
    lines = []
    for contour in src_segs:
        for seg in contour:
            if seg[0] != 'L':
                continue
            a, b = seg[1:]
            dx, dy = b[0] - a[0], b[1] - a[1]
            if (15 <= math.hypot(dx, dy) <= 100
                    and min(abs(dx), abs(dy)) >= .7 * max(abs(dx), abs(dy))):
                lines.append(LineString((a, b)))
    output, count = [], 0
    for ring in rings:
        points = list(ring)
        if len(points) < 5 or not LinearRing(points).is_ccw:
            output.append(points)
            continue
        for _ in range(3):
            changed = False
            for i in range(len(points)):
                # Reverse the local traversal where the horizontal side comes
                # after the bevel; the geometry is otherwise identical.
                for reverse in (False, True):
                    p = points[::-1] if reverse else points
                    a, b, c, d = (p[(i + k) % len(p)] for k in range(4))
                    if abs(a[1] - b[1]) > .5 or math.dist(a, b) < 40:
                        continue
                    dx, dy = c[0] - b[0], c[1] - b[1]
                    sx, sy = d[0] - c[0], d[1] - c[1]
                    if (min(abs(dx), abs(dy)) < 20
                            or abs(abs(dx) - abs(dy)) < 5
                            or min(abs(dx), abs(dy)) < .65 * max(abs(dx), abs(dy))
                            or abs(sy) < 3 * abs(sx) or abs(sy) < 100):
                        continue
                    segment = LineString((b, c))
                    if not any((line.coords[-1][0] - line.coords[0][0]) *
                               (line.coords[-1][1] - line.coords[0][1]) * dx * dy > 0 and
                               segment.distance(line) < 8 and
                               segment.buffer(15).intersection(line).length >= 12
                               for line in lines):
                        continue
                    sign = 1 if dx * dy > 0 else -1
                    denominator = sx - sign * sy
                    if not denominator:
                        continue
                    t = (sign * (c[1] - b[1]) - (c[0] - b[0])) / denominator
                    if not -.08 <= t <= .08:
                        continue
                    q = (round(c[0] + t * sx), round(c[1] + t * sy))
                    if math.dist(c, q) < 5 or math.dist(c, q) > 35:
                        continue
                    candidate = p[:]
                    candidate[(i + 2) % len(p)] = q
                    if not LinearRing(candidate).is_simple:
                        continue
                    points = candidate[::-1] if reverse else candidate
                    count += 1
                    changed = True
                    break
                if changed:
                    break
            if not changed:
                break
        output.append(points)
    return output, count


def _matching_bevel_pair(before, after):
    """Identify two similarly directed bevel adjustments on one outline."""
    moved = []
    for ring_no, (a, b) in enumerate(zip(before, after)):
        if len(a) != len(b):
            return False
        moved.extend((ring_no, p, q) for p, q in zip(a, b) if p != q)
    if len(moved) != 2 or moved[0][0] != moved[1][0]:
        return False
    _, a, ap = moved[0]
    _, b, bp = moved[1]
    da = (ap[0] - a[0], ap[1] - a[1])
    db = (bp[0] - b[0], bp[1] - b[1])
    if da[0] * db[0] <= 0 or da[1] * db[1] <= 0:
        return False
    if min(math.hypot(*da), math.hypot(*db)) < .5 * max(math.hypot(*da), math.hypot(*db)):
        return False
    pts = [p for ring in before for p in ring]
    width = max(p[0] for p in pts) - min(p[0] for p in pts)
    height = max(p[1] for p in pts) - min(p[1] for p in pts)
    return abs(a[0] - b[0]) >= .3 * width and abs(a[1] - b[1]) >= .3 * height


def repair(rings, src_rings, src_segs=None):
    """Cut only corners whose missing ink is supported by the source shape.

    A candidate has to be a large convex corner outside the original filled
    region. The cut size is selected by the source symmetric-difference gain,
    and both incident edges must continue well beyond the proposed bevel.
    """
    source = filled_region(src_rings)
    if source is None:
        return rings, 0
    output, count = [], 0
    for ring in rings:
        points = list(ring)
        if len(points) < 4:
            output.append(points)
            continue
        ccw = LinearRing(points).is_ccw
        # In this pipeline clockwise rings are counters. Cutting their polygon
        # would add ink, invalidating the source-area comparison below.
        if not ccw:
            output.append(points)
            continue
        # At most one candidate per ring in a pass, keeping interactions local.
        best = None
        for i, v in enumerate(points):
            a, b = points[i - 1], points[(i + 1) % len(points)]
            incoming = (v[0] - a[0], v[1] - a[1])
            outgoing = (b[0] - v[0], b[1] - v[1])
            if (_cross(incoming, outgoing) > 0) != ccw:
                continue
            if min(math.dist(a, v), math.dist(v, b)) < 75:
                continue
            if source.contains(Point(v)):
                continue
            gap = source.boundary.distance(Point(v))
            if not 30 <= gap <= 70:
                continue
            alternatives = []
            for size in range(35, 111, 5):
                replacement = _replacement(a, v, b, size)
                if replacement is None:
                    continue
                p, q = replacement
                # Do not consume the adjacent corners or their straight edges.
                if min(math.dist(a, p), math.dist(q, b)) < 20:
                    continue
                removed = Polygon((v, p, q))
                if not removed.is_valid or removed.area < 500:
                    continue
                gain = removed.area - 2 * removed.intersection(source).area
                if gain < 400:
                    continue
                candidate = points[:i] + [p, q] + points[i + 1:]
                if not LinearRing(candidate).is_simple:
                    continue
                alternatives.append((gain, candidate, size))
            if alternatives:
                local_best = max(alternatives, key=lambda item: item[0])
                # On a slanted stem, preserve a chamfer comparable to the
                # neighbouring terminal's stroke thickness where the source
                # still supports most of the improvement. This matters for
                # the intended corner nodes even when the original round is
                # asymmetric and its minimum-area cut is shorter.
                before_a = points[(i - 2) % len(points)]
                after_b = points[(i + 2) % len(points)]
                stem = None
                if abs(a[1] - v[1]) <= .5 and abs(b[0] - v[0]) > 3:
                    if abs(before_a[0] - a[0]) <= .5:
                        stem = abs(before_a[1] - a[1])
                elif abs(b[1] - v[1]) <= .5 and abs(a[0] - v[0]) > 3:
                    if abs(after_b[0] - b[0]) <= .5:
                        stem = abs(after_b[1] - b[1])
                if stem and 50 <= stem <= 130:
                    supported = [item for item in alternatives
                                 if item[0] >= .6 * local_best[0]
                                 and item[2] <= stem]
                    if supported:
                        local_best = max(supported, key=lambda item: item[2])
                if best is None or local_best[0] > best[0]:
                    best = local_best
        if best is not None:
            points = best[1]
            count += 1
        output.append(points)
    if src_segs is not None:
        candidate, aligned = align_bevels(output, src_segs)
        if aligned:
            before = filled_region(output)
            after = filled_region(candidate)
            if before is not None and after is not None:
                delta = (after.symmetric_difference(source).area -
                         before.symmetric_difference(source).area)
                if (delta <= .01 or
                        (delta <= .005 * source.area and aligned == 2 and
                         _matching_bevel_pair(output, candidate))):
                    output = candidate
                    count += aligned
    return output, count
