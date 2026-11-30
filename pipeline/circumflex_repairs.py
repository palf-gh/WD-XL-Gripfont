"""Rebuild a source-matched circumflex as a balanced, angular outline.

The match is geometric: no glyph names or Unicode values are used. The
reference shape represents the source's detached, rounded accent component;
its reconstruction extends its two pairs of diagonal edges to level ends.
"""

from shapely import affinity
from shapely.geometry import LinearRing, Polygon


# Source-outline coordinates relative to its lower-left bound, 196 by 162.
# Quadratic entries contain (start, control, end); lines contain both ends.
_REFERENCE = (
    ('Q', (0, 19), (0, 0), (20, 0)),
    ('Q', (20, 0), (53, 0), (68, 28)),
    ('L', (68, 28), (75, 41)),
    ('Q', (75, 41), (84, 56), (95, 56)),
    ('Q', (95, 56), (112, 56), (125, 32)),
    ('L', (125, 32), (128, 27)),
    ('Q', (128, 27), (145, 0), (176, 0)),
    ('L', (176, 0), (180, 0)),
    ('Q', (180, 0), (196, 0), (196, 16)),
    ('Q', (196, 16), (196, 31), (185, 48)),
    ('L', (185, 48), (125, 142)),
    ('Q', (125, 142), (113, 162), (97, 162)),
    ('Q', (97, 162), (81, 162), (69, 142)),
    ('L', (69, 142), (10, 48)),
    ('Q', (10, 48), (0, 32), (0, 19)),
)


def _polygon(contour):
    points = [contour[0][1]]
    for segment in contour:
        if segment[0] == 'L':
            points.append(segment[-1])
        elif segment[0] == 'Q':
            a, c, b = segment[1:]
            for i in range(1, 9):
                t = i / 8
                points.append(((1-t)**2*a[0] + 2*t*(1-t)*c[0] + t*t*b[0],
                               (1-t)**2*a[1] + 2*t*(1-t)*c[1] + t*t*b[1]))
        else:
            return None
    polygon = Polygon(points)
    return polygon if polygon.is_valid and polygon.area else None


def _normalised(polygon):
    x0, y0, x1, y1 = polygon.bounds
    if x0 == x1 or y0 == y1:
        return None
    shifted = affinity.translate(polygon, xoff=-x0, yoff=-y0)
    return affinity.scale(shifted, xfact=1/(x1-x0), yfact=1/(y1-y0), origin=(0, 0))


_TEMPLATE = _normalised(_polygon(_REFERENCE))


def repair(rings, source_contours):
    """Replace a detached source-matching accent; keep topology safeguards."""
    if not source_contours:
        return rings, 0
    source = [_polygon(contour) for contour in source_contours]
    output = [list(ring) for ring in rings]
    count = 0
    used = set()
    for accent in source:
        if accent is None:
            continue
        x0, y0, x1, y1 = accent.bounds
        width, height = x1-x0, y1-y0
        if not (140 <= width <= 230 and 110 <= height <= 195):
            continue
        # The mark must be detached above a substantially larger component.
        if len(source) > 1 and not any(other is not None and other is not accent and
                                      other.area >= 2 * accent.area and other.bounds[3] <= y0 + 10
                                      for other in source):
            continue
        norm = _normalised(accent)
        union = norm.union(_TEMPLATE).area
        threshold = .995 if len(source) == 1 else .97
        if not union or norm.intersection(_TEMPLATE).area / union < threshold:
            continue
        overlaps = []
        for i, ring in enumerate(output):
            if i in used or len(ring) < 3:
                continue
            poly = Polygon(ring)
            if not poly.is_valid or not poly.area:
                continue
            overlap = poly.intersection(accent).area
            if overlap >= .5 * accent.area:
                overlaps.append((overlap, i, poly))
        if not overlaps:
            continue
        _, i, old = max(overlaps)
        # The four slopes are extrapolated from the source's inner and outer
        # diagonal portions. Limit extension beyond the original side bounds.
        design = [(-10, 0), (53, 0), (97, 80), (142, 0), (206, 0),
                  (112, 162), (82, 162)]
        candidate = [(round(x0 + x * width / 196), round(y0 + y * height / 162))
                     for x, y in design]
        # Do not extend the complete glyph beyond its original horizontal
        # bounds, particularly for zero-advance combining marks and narrow i.
        glyph_left = min(p.bounds[0] for p in source if p is not None)
        glyph_right = max(p.bounds[2] for p in source if p is not None)
        candidate[0] = (max(candidate[0][0], round(glyph_left)), candidate[0][1])
        candidate[4] = (min(candidate[4][0], round(glyph_right)), candidate[4][1])
        new = Polygon(candidate)
        if not new.is_valid or not LinearRing(candidate).is_simple:
            continue
        # A bounded area increase is acceptable when clamping a standalone
        # mark to its source side bearings; the repair restores symmetry.
        if new.symmetric_difference(accent).area > old.symmetric_difference(accent).area + 200:
            continue
        if LinearRing(candidate).is_ccw != LinearRing(output[i]).is_ccw:
            candidate.reverse()
        # Do not introduce intersections with any other output contour.
        if any(j != i and Polygon(other).is_valid and new.intersects(Polygon(other))
               for j, other in enumerate(output) if len(other) >= 3):
            continue
        output[i] = candidate
        used.add(i)
        count += 1
    return output, count
