"""Preserve source quadratic contours for recognisable curved marks.

Templates are source outlines, not target glyph names: matching is by the
complete sequence of translated control points.  The same component is thus
recognised in both combining marks and arbitrary composed glyphs.
"""

import math

from shapely.geometry import LinearRing, Polygon


def _bounds(contour):
    points = [p for segment in contour for p in segment[1:]]
    return (min(p[0] for p in points), min(p[1] for p in points),
            max(p[0] for p in points), max(p[1] for p in points))


def _same_shape(contour, template):
    if len(contour) != len(template):
        return False
    a, b = _bounds(contour), _bounds(template)
    if abs((a[2] - a[0]) - (b[2] - b[0])) > 3 or abs((a[3] - a[1]) - (b[3] - b[1])) > 3:
        return False
    # Cyclic starting points need not coincide in a TrueType contour.
    for offset, first in enumerate(template):
        if first[0] != contour[0][0]:
            continue
        ok = True
        for i, seg in enumerate(contour):
            ref = template[(offset + i) % len(template)]
            if seg[0] != ref[0] or len(seg) != len(ref):
                ok = False
                break
            if any(abs((p[0] - a[0]) - (q[0] - b[0])) > 3 or
                   abs((p[1] - a[1]) - (q[1] - b[1])) > 3
                   for p, q in zip(seg[1:], ref[1:])):
                ok = False
                break
        if ok:
            return True
    return False


def _point(seg, t):
    a, b = seg[1], seg[-1]
    if seg[0] == 'L':
        return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
    c = seg[2]
    return tuple((1-t)**2*a[i] + 2*(1-t)*t*c[i] + t*t*b[i] for i in (0, 1))


def _roots(seg, axis, bound):
    a, b = seg[1][axis], seg[-1][axis]
    if seg[0] == 'L':
        return [] if abs(b-a) < 1e-9 else [(bound-a)/(b-a)]
    c = seg[2][axis]
    aa, bb, cc = a - 2*c + b, 2*(c-a), a-bound
    if abs(aa) < 1e-9:
        return [] if abs(bb) < 1e-9 else [-cc/bb]
    disc = bb*bb - 4*aa*cc
    if disc < 0:
        return []
    root = math.sqrt(disc)
    return [(-bb-root)/(2*aa), (-bb+root)/(2*aa)]


def _subsegment(seg, lo, hi):
    p, q = _point(seg, lo), _point(seg, hi)
    if seg[0] == 'L':
        return ('L', p, q)
    a, c, b = seg[1:]
    control = tuple(p[i] + (hi-lo)*((1-lo)*(c[i]-a[i]) + lo*(b[i]-c[i]))
                    for i in (0, 1))
    return ('Q', p, control, q)


def _clip(contour, axis, bound, keep_greater):
    """Clip a closed L/Q contour and join each removed cap with a line."""
    pieces = []
    for seg in contour:
        cuts = sorted({0.0, 1.0, *(t for t in _roots(seg, axis, bound) if 1e-8 < t < 1-1e-8)})
        for lo, hi in zip(cuts, cuts[1:]):
            inside = _point(seg, (lo+hi)/2)[axis] >= bound if keep_greater else _point(seg, (lo+hi)/2)[axis] <= bound
            if inside:
                pieces.append(_subsegment(seg, lo, hi))
    if not pieces:
        return []
    rounded = []
    for seg in pieces:
        item = (seg[0], *(tuple(round(v) for v in p) for p in seg[1:]))
        if any(p != item[1] for p in item[2:]):
            rounded.append(item)
    if not rounded:
        return []
    result = []
    for i, item in enumerate(rounded):
        result.append(item)
        end, next_start = item[-1], rounded[(i+1) % len(rounded)][1]
        if end != next_start:
            result.append(('L', end, next_start))
    return result


def sample(contour, n=8):
    """Sample a retained quadratic contour for polygon/topology validation."""
    out = [contour[0][1]] if contour else []
    for seg in contour:
        steps = n if seg[0] == 'Q' else 1
        out.extend(_point(seg, k/steps) for k in range(1, steps+1))
    if len(out) > 1 and out[-1] == out[0]:
        out.pop()
    return out


def _reverse(contour):
    return [(s[0], *reversed(s[1:])) for s in reversed(contour)]


def _flatten_caps(contour, mode):
    x0, y0, x1, y1 = _bounds(contour)
    if mode == 'top':
        return _clip(contour, 1, y1 - min(30, (y1-y0)*.18), False)
    if mode == 'ends':
        margin = min(12, (x1-x0)*.025)
        return _clip(_clip(contour, 0, x0+margin, True), 0, x1-margin, False)
    if mode == 'vertical-ends':
        margin = min(12, (y1-y0)*.025)
        return _clip(_clip(contour, 1, y0+margin, True), 1, y1-margin, False)
    return contour


def wave_contour(contour, ring, vertical=False):
    """Preserve a wave's quadratic curves while flattening its two ends."""
    result = _flatten_caps(contour, 'vertical-ends' if vertical else 'ends')
    points = sample(result)
    if len(points) < 3 or not LinearRing(points).is_simple:
        return None
    if LinearRing(points).is_ccw != LinearRing(ring).is_ccw:
        result = _reverse(result)
    return result


class CurvedMarks:
    """Find source-based curved mark replacements for converted contours."""

    def __init__(self, font, pen_class, cleaner):
        cmap = font.getBestCmap()
        glyphs = font.getGlyphSet()
        # These are examples of shapes, not a restriction on destination
        # characters. Each source contour of a wave symbol is a template.
        references = ((0x02dc, 'ends'), (0x0306, 'top'), (0x007e, 'ends'),
                      (0x223d, 'ends'), (0xfe4b, 'ends'), (0xfe4c, 'ends'))
        self.templates = []
        for code, mode in references:
            if code not in cmap:
                continue
            pen = pen_class(glyphs)
            glyphs[cmap[code]].draw(pen)
            for contour in pen.contours:
                source = cleaner(contour)
                if source and any(s[0] == 'Q' for s in source):
                    self.templates.append((source, mode))
        self.ring_templates = []
        for code in (0x02da, 0x030a):
            if code not in cmap:
                continue
            pen = pen_class(glyphs)
            glyphs[cmap[code]].draw(pen)
            pair = [cleaner(c) for c in pen.contours]
            if len(pair) == 2 and all(pair):
                self.ring_templates.append(pair)

    def replacements(self, source_contours, rings):
        """Map converted ring indices to clipped, correctly wound L/Q runs."""
        output, used = {}, set()
        polys = [Polygon(r) if len(r) >= 3 else None for r in rings]
        for contour in source_contours:
            mode = next((mode for template, mode in self.templates
                         if _same_shape(contour, template)), None)
            if mode is None:
                continue
            source = Polygon(sample(contour))
            if not source.is_valid or not source.area:
                continue
            matches = []
            for i, poly in enumerate(polys):
                if i in used or poly is None or not poly.is_valid or not poly.area:
                    continue
                if not source.bounds[0] <= poly.centroid.x <= source.bounds[2]:
                    continue
                union = source.union(poly).area
                score = source.intersection(poly).area / union if union else 0
                if score >= .4:
                    matches.append((score, i))
            if not matches:
                continue
            _, i = max(matches)
            replacement = _flatten_caps(contour, mode)
            sampled = sample(replacement)
            if len(sampled) < 3:
                continue
            ring = LinearRing(sampled)
            poly = Polygon(sampled)
            if not ring.is_simple or not poly.is_valid or not poly.area:
                continue
            if source.intersection(poly).area / source.union(poly).area < .8:
                continue
            if ring.is_ccw != LinearRing(rings[i]).is_ccw:
                replacement = _reverse(replacement)
            output[i] = replacement
            used.add(i)
        # Circular marks have no terminals. Restore them only when both the
        # outer and inner source outlines match a reference pair at the same
        # translation, and when both can be mapped to distinct target rings.
        for templates in self.ring_templates:
            for outer in source_contours:
                if not _same_shape(outer, templates[0]):
                    continue
                ob, tb = _bounds(outer), _bounds(templates[0])
                offset = (ob[0]-tb[0], ob[1]-tb[1])
                for inner in source_contours:
                    if inner is outer or not _same_shape(inner, templates[1]):
                        continue
                    ib, itb = _bounds(inner), _bounds(templates[1])
                    if max(abs((ib[i]-itb[i])-offset[i]) for i in (0, 1)) > 3:
                        continue
                    original = [Polygon(sample(c)) for c in (outer, inner)]
                    if not all(p.is_valid and p.area for p in original) or not original[0].contains(original[1]):
                        continue
                    chosen = []
                    for src in original:
                        scores = []
                        for i, poly in enumerate(polys):
                            if i in used or i in chosen or poly is None or not poly.is_valid or not poly.area:
                                continue
                            union = src.union(poly).area
                            score = src.intersection(poly).area / union if union else 0
                            if score >= .4:
                                scores.append((score, i))
                        if not scores:
                            break
                        chosen.append(max(scores)[1])
                    if len(chosen) != 2:
                        continue
                    for i, contour in zip(chosen, (outer, inner)):
                        replacement = contour
                        if LinearRing(sample(contour)).is_ccw != LinearRing(rings[i]).is_ccw:
                            replacement = _reverse(contour)
                        output[i] = replacement
                        used.add(i)
                    break
        return output
