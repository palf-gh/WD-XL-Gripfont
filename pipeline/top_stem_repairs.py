"""Recover a flattened side of a slanted stem from its source outline."""

import math

from shapely.geometry import LinearRing


def repair(rings, source_contours):
    """Make a short stem edge parallel to its supported opposite side.

    A straight vertical edge between two horizontal edges can be an artefact
    when the original inner stem was represented by several short curves.
    Require a nearby long straight opposite edge and several ordered source
    points that independently confirm the same slant before moving the top
    corner.  Restrict the move to no more than half the stem width.
    """
    output, count = [], 0
    for ring in rings:
        points = list(ring)
        if len(points) < 5:
            output.append(points)
            continue
        for reverse in (False, True):
            base = points[::-1] if reverse else points[:]
            changed = False
            for i in range(len(base)):
                p, a, b, c, d = (base[(i + k) % len(base)] for k in range(5))
                height = b[1] - a[1]
                if not (p[1] == a[1] and a[0] == b[0] and b[1] == c[1]
                        and 70 <= height <= 180 and d[1] < a[1]
                        and c[1] - d[1] >= 200 and c[0] < b[0]
                        and c[0] > d[0] and 40 <= b[0] - c[0] <= 140):
                    continue
                slope = (c[0] - d[0]) / (c[1] - d[1])
                move = round(height * slope)
                if not (.08 <= slope <= .35 and 8 <= move <= 40
                        and move <= (b[0] - c[0]) * .5):
                    continue
                # The opposite side must correspond to an actual long line.
                src_lines = [s for contour in source_contours for s in contour if s[0] == 'L']
                if not any(min(math.dist(c, s[1]), math.dist(c, s[2])) < 50
                           and abs((s[2][0] - s[1][0]) - slope * (s[2][1] - s[1][1])) <= 8
                           and abs(s[2][1] - s[1][1]) >= 200 for s in src_lines):
                    continue
                # A connected curved run must rise and move right, near the
                # proposed side.  Consecutive curves avoid matching unrelated
                # contours or arbitrary points from elsewhere in the glyph.
                supported = False
                for contour in source_contours:
                    for j, seg in enumerate(contour):
                        run = [contour[(j + k) % len(contour)] for k in range(3)]
                        if any(s[0] != 'Q' for s in run):
                            continue
                        path = [run[0][1]] + [s[-1] for s in run]
                        if path[0][1] > path[-1][1]:
                            path.reverse()
                        if not (path[-1][1] - path[0][1] >= 40
                                and path[-1][0] - path[0][0] >= 6):
                            continue
                        if all(a[1] <= q[1] <= b[1] and
                               abs(q[0] - (a[0] + slope * (q[1] - a[1]))) <= 12
                               for q in path):
                            supported = True
                            break
                    if supported:
                        break
                if not supported:
                    continue
                candidate = base[:]
                candidate[(i + 2) % len(base)] = (b[0] + move, b[1])
                result = LinearRing(candidate)
                if not result.is_simple or result.is_ccw != LinearRing(base).is_ccw:
                    continue
                points = candidate[::-1] if reverse else candidate
                count += 1
                changed = True
                break
            if changed:
                break
        output.append(points)
    return output, count
