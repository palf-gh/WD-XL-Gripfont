"""Recover source-supported chamfers and flattened curved terminals."""

import math

from shapely.geometry import LinearRing, Polygon

from shape_repairs import filled_region


def _samples(contour):
    points = [contour[0][1]]
    for s in contour:
        if s[0] == 'L':
            points.append(s[-1])
        else:
            a, c, b = s[1:]
            for i in range(1, 13):
                t = i / 12
                points.append(tuple((1-t)**2*a[j] + 2*t*(1-t)*c[j] + t*t*b[j]
                                    for j in (0, 1)))
    return points


def _gain(before, after, source):
    """Accept a modification only when it better matches the source ink."""
    a, b = filled_region(before), filled_region(after)
    if a is None or b is None or source is None:
        return False
    return b.symmetric_difference(source).area + 10 < a.symmetric_difference(source).area


def _same_direction(a, b, c, d):
    ux, uy = b[0] - a[0], b[1] - a[1]
    vx, vy = d[0] - c[0], d[1] - c[1]
    size = math.hypot(ux, uy) * math.hypot(vx, vy)
    return bool(size and abs(ux * vy - uy * vx) / size < .04)


def _quadratic_minimum(a, c, b):
    denom = a[1] - 2 * c[1] + b[1]
    if denom <= 0:
        return None
    t = (a[1] - c[1]) / denom
    if not 0 < t < 1:
        return None
    return (1-t)**2*a[1] + 2*t*(1-t)*c[1] + t*t*b[1]


def _flatten_downward_cap(rings, source_contours, source):
    """Flatten a curved low terminal between an oblique and a vertical side."""
    output = [list(r) for r in rings]
    for ri, ring in enumerate(output):
        if len(ring) < 6:
            continue
        for reverse in (False, True):
            base = ring[::-1] if reverse else ring[:]
            for i in range(len(base)):
                p, a, b, q = (base[(i + j) % len(base)] for j in range(4))
                dx, dy = a[0] - p[0], a[1] - p[1]
                if not (dx >= 10 and dy <= -10 and .4 <= abs(dx / dy) <= 3
                        and 10 <= b[0] - a[0] <= 35
                        and 0 < b[1] - a[1] <= 15
                        and q[0] == b[0] and q[1] - b[1] >= 40):
                    continue
                for contour in source_contours:
                    for j, seg in enumerate(contour):
                        if seg[0] != 'Q' or math.dist(seg[1], a) > 2 or math.dist(seg[-1], b) > 2:
                            continue
                        prior, following = contour[j - 1], contour[(j + 1) % len(contour)]
                        if (prior[0] != 'L' or following[0] != 'L'
                                or not _same_direction(p, a, prior[1], prior[-1])
                                or abs(following[1][0] - following[-1][0]) > 1):
                            continue
                        y = _quadratic_minimum(seg[1], seg[2], seg[3])
                        if y is None or not 3 <= min(a[1], b[1]) - y <= 25:
                            continue
                        y = round(y)
                        x = round(a[0] + (y - a[1]) * dx / dy)
                        if not a[0] < x < b[0] - 7:
                            continue
                        trial = base[:]
                        trial[(i + 1) % len(trial)] = (x, y)
                        trial[(i + 2) % len(trial)] = (b[0], y)
                        if not LinearRing(trial).is_simple or LinearRing(trial).is_ccw != LinearRing(base).is_ccw:
                            continue
                        candidate = output[:]
                        candidate[ri] = trial[::-1] if reverse else trial
                        if _gain(output, candidate, source):
                            return candidate, 1
    return output, 0


def _restore_lower_right_chamfer(rings, source_contours, source):
    """Restore a 45-degree lower-right cut evidenced by a source line."""
    output = [list(r) for r in rings]
    for ri, ring in enumerate(output):
        if len(ring) != 4:
            continue
        poly = Polygon(ring)
        if not poly.is_valid or not poly.area:
            continue
        x0, y0, x1, y1 = poly.bounds
        width, height = x1-x0, y1-y0
        if not (80 <= width <= 200 and 100 <= height <= 220):
            continue
        # A hollow mark, not a generic rectangle or a solid terminal.
        holes = [Polygon(r) for j, r in enumerate(output)
                 if j != ri and len(r) >= 3 and Polygon(r).is_valid and poly.contains(Polygon(r))]
        if not holes:
            continue
        try:
            k = ring.index((x1, y0))
        except ValueError:
            continue
        before, corner, after = ring[k - 1], ring[k], ring[(k + 1) % len(ring)]
        if not ((before[1] == y0 and after[0] == x1) or
                (before[0] == x1 and after[1] == y0)):
            continue
        for contour in source_contours:
            sp = Polygon(_samples(contour))
            if not sp.is_valid or any(abs(u-v) > 2 for u, v in zip(sp.bounds, poly.bounds)):
                continue
            for s in contour:
                if s[0] != 'L':
                    continue
                a, b = s[1:]
                dx, dy = b[0]-a[0], b[1]-a[1]
                if not (dx * dy > 0 and min(abs(dx), abs(dy)) >= 4
                        and .7 <= abs(dx / dy) <= 1.4 and math.dist(a, b) <= 40
                        and min(a[0], b[0]) > (x0+x1)/2 and max(a[1], b[1]) < (y0+y1)/2):
                    continue
                intercept = round(((a[0]-a[1]) + (b[0]-b[1])) / 2)
                cut = round(x1 - y0 - intercept)
                if not 10 <= cut <= .45 * min(width, height):
                    continue
                horizontal, vertical = (round(x1-cut), round(y0)), (round(x1), round(y0+cut))
                new_points = [horizontal, vertical] if before[1] == y0 else [vertical, horizontal]
                trial = ring[:k] + new_points + ring[k+1:]
                revised = Polygon(trial)
                if (not revised.is_valid or LinearRing(trial).is_ccw != LinearRing(ring).is_ccw
                        or not all(revised.contains(h) for h in holes)):
                    continue
                candidate = output[:]
                candidate[ri] = trial
                if _gain(output, candidate, source):
                    return candidate, 1
    return output, 0


def repair(rings, source_contours):
    """Repair geometric features only where raw source contours support them."""
    if not rings or not source_contours:
        return rings, {}
    source = filled_region([_samples(c) for c in source_contours if c])
    rings, terminal = _flatten_downward_cap(rings, source_contours, source)
    rings, chamfer = _restore_lower_right_chamfer(rings, source_contours, source)
    counts = {}
    if terminal: counts['flat-curve-terminal'] = terminal
    if chamfer: counts['source-lower-right-chamfer'] = chamfer
    return rings, counts
