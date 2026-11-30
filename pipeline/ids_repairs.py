"""Recover right-angled corners in a repeated dashed-outline construction.

Matching is based on contour geometry and repetition, not character identity.
"""

from collections import Counter

from shapely.geometry import LinearRing, Polygon, box


def _bounds(points):
    return (min(p[0] for p in points), min(p[1] for p in points),
            max(p[0] for p in points), max(p[1] for p in points))


def _rectangle(ring):
    if len(ring) != 4:
        return None
    x0, y0, x1, y1 = _bounds(ring)
    return (x0, y0, x1, y1) if set(ring) == {(x0,y0), (x0,y1), (x1,y0), (x1,y1)} else None


def repair(rings, source_contours):
    """Return modified rings and the number of repaired corner dashes.

    Require a repeated motif with horizontal and vertical rectangular dashes
    of the same thickness.  A matching source contour must contain a short
    diagonal outer corner, share one side with a vertical dash column and
    one side with a horizontal dash row, and have unambiguous bounds.  Each
    replacement is a single L-shaped contour with those same stroke widths.
    """
    result = [list(r) for r in rings]
    rectangles = [q for r in result if (q := _rectangle(r))]
    vertical = [q for q in rectangles if 1.4 * (q[2]-q[0]) <= q[3]-q[1] <= 3 * (q[2]-q[0])]
    horizontal = [q for q in rectangles if 1.4 * (q[3]-q[1]) <= q[2]-q[0] <= 3 * (q[3]-q[1])]
    if len(vertical) < 2 or len(horizontal) < 2:
        return result, 0
    thicknesses = Counter(q[2]-q[0] for q in vertical)
    thicknesses &= Counter(q[3]-q[1] for q in horizontal)
    if not thicknesses:
        return result, 0
    thickness, repetitions = thicknesses.most_common(1)[0]
    if repetitions < 2:
        return result, 0
    vertical = [q for q in vertical if q[2]-q[0] == thickness]
    horizontal = [q for q in horizontal if q[3]-q[1] == thickness]
    count, used = 0, set()
    for contour in source_contours:
        coords = [p for segment in contour for p in segment[1:]]
        if not coords:
            continue
        x0, y0, x1, y1 = _bounds(coords)
        if not (1.4*thickness <= x1-x0 <= 2.5*thickness and
                1.4*thickness <= y1-y0 <= 2.5*thickness):
            continue
        if not any(s[0] == 'L' and 0.2*thickness <= abs(s[2][0]-s[1][0]) <= thickness
                   and abs(abs(s[2][0]-s[1][0])-abs(s[2][1]-s[1][1])) <= 2
                   for s in contour):
            continue
        xs = {(v[0],v[2]) for v in vertical if x0 <= v[0] < v[2] <= x1 and (v[0] == x0 or v[2] == x1)}
        ys = {(h[1],h[3]) for h in horizontal if y0 <= h[1] < h[3] <= y1 and (h[1] == y0 or h[3] == y1)}
        if len(xs) != 1 or len(ys) != 1:
            continue
        vx0,vx1 = next(iter(xs)); hy0,hy1 = next(iter(ys))
        # The two rectangles meet at precisely one corner of the source box.
        if not ((vx0 == x0) ^ (vx1 == x1)) or not ((hy0 == y0) ^ (hy1 == y1)):
            continue
        candidate = box(vx0,y0,vx1,y1).union(box(x0,hy0,x1,hy1))
        if candidate.geom_type != 'Polygon' or len(candidate.interiors):
            continue
        # The old ring must be the unique significant overlap with this source
        # corner.  Requiring bounding-box containment also avoids picking a
        # neighbouring dash where source contours are close together.
        matches = []
        for i, ring in enumerate(result):
            if i in used or len(ring) < 3:
                continue
            poly = Polygon(ring)
            if not poly.is_valid or not poly.area:
                continue
            overlap = poly.intersection(candidate).area
            if overlap >= min(poly.area, candidate.area) * .4:
                matches.append(i)
        if len(matches) != 1:
            continue
        index = matches[0]
        if Polygon(result[index]).equals(candidate):
            continue
        replacement = [(round(x),round(y)) for x,y in list(candidate.exterior.coords)[:-1]]
        # Union operations can leave harmless collinear nodes; keep the six
        # semantic corners of the L shape.
        changed = True
        while changed and len(replacement) > 6:
            changed = False
            for k in range(len(replacement)):
                a,b,c = replacement[k-1],replacement[k],replacement[(k+1)%len(replacement)]
                if (a[0] == b[0] == c[0]) or (a[1] == b[1] == c[1]):
                    del replacement[k]; changed = True; break
        if len(replacement) != 6:
            continue
        if LinearRing(replacement).is_ccw != LinearRing(result[index]).is_ccw:
            replacement.reverse()
        if any(Polygon(replacement).intersects(Polygon(other)) for i,other in enumerate(result)
               if i != index and len(other) >= 3 and Polygon(other).is_valid):
            continue
        result[index] = replacement
        used.add(index)
        count += 1
    return result, count
