"""Recover a flattened stroke edge only when both source sides support it."""

from shapely.geometry import LinearRing


def _source_slopes(contours, top, bottom):
    """Find outer source lines corroborated by a near-straight inner curve."""
    height = top[1] - bottom[1]
    matches = []
    for contour in contours:
        for segment in contour:
            if segment[0] != 'L':
                continue
            a, b = segment[1:]
            dx, dy = b[0] - a[0], b[1] - a[1]
            if abs(dy) < 200 or not .12 <= dx / dy <= .4:
                continue
            slope = dx / dy
            if not (min(a[1], b[1]) - 50 <= bottom[1]
                    and max(a[1], b[1]) + 50 >= top[1]):
                continue
            outer = a[0] + (top[1] - a[1]) * slope
            if not 60 <= outer - top[0] <= 160:
                continue
            for curve in contour:
                if curve[0] != 'Q':
                    continue
                start, control, end = curve[1:]
                cx, cy = end[0] - start[0], end[1] - start[1]
                if abs(cy) < max(100, height * .55) or abs(cx / cy - slope) > .08:
                    continue
                if not (bottom[1] - 30 <= min(start[1], end[1])
                        and max(start[1], end[1]) <= top[1] + 30):
                    continue
                # The source chord and its control point must be close to the
                # proposed edge, excluding unrelated strokes in the contour.
                if any(abs(p[0] - (top[0] + (p[1] - top[1]) * slope)) > 16
                       for p in (start, control, end)):
                    continue
                matches.append(slope)
    return matches


def repair(rings, source_contours):
    """Restore a collapsed vertical edge opposite a slanted source edge."""
    output, count = [], 0
    for ring in rings:
        points = list(ring)
        if len(points) < 6:
            output.append(points)
            continue
        for reverse in (False, True):
            base = points[::-1] if reverse else points[:]
            changed = False
            for i in range(len(base)):
                before, top, bottom, after = (base[(i + j) % len(base)] for j in range(4))
                height = top[1] - bottom[1]
                if not (before[1] == top[1] and before[0] < top[0]
                        and top[0] == bottom[0] and 180 <= height <= 400
                        and bottom[1] == after[1] and 70 <= bottom[0] - after[0] <= 180):
                    continue
                slopes = _source_slopes(source_contours, top, bottom)
                if not slopes or max(slopes) - min(slopes) > .03:
                    continue
                x = round(top[0] - height * (sum(slopes) / len(slopes)))
                if not after[0] + 20 <= x <= bottom[0] - 20:
                    continue
                candidate = base[:]
                candidate[(i + 2) % len(base)] = (x, bottom[1])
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
