"""Retain editable source curves in round punctuation and enclosures.

Source contours are identified by geometry or by translated outline
templates.  The returned contour segments can be written with qCurveTo;
ordinary letters and numerals remain in the converted geometry.
"""

import math

from shapely.geometry import LinearRing, Polygon
from diacritic_curves import _same_shape, _reverse, sample


def _poly(contour):
    points = sample(contour)
    if len(points) < 3:
        return None
    poly = Polygon(points)
    return poly if poly.is_valid and poly.area else None


def _square_corners(contour):
    """Square a single rounded transition joining horizontal/vertical lines."""
    result = []
    for i, seg in enumerate(contour):
        prev, nxt = contour[i - 1], contour[(i + 1) % len(contour)]
        if seg[0] == 'Q' and prev[0] == nxt[0] == 'L':
            a, c, b = seg[1:]
            ph = abs(prev[1][1] - prev[-1][1]) < .5
            pv = abs(prev[1][0] - prev[-1][0]) < .5
            nh = abs(nxt[1][1] - nxt[-1][1]) < .5
            nv = abs(nxt[1][0] - nxt[-1][0]) < .5
            if (ph and nv) or (pv and nh):
                corner = (b[0], a[1]) if ph else (a[0], b[1])
                if max(math.dist(a, corner), math.dist(b, corner)) <= 65:
                    if a != corner: result.append(('L', a, corner))
                    if corner != b: result.append(('L', corner, b))
                    continue
        result.append(seg)
    return result


def _circle(poly, contour):
    if poly is None or sum(s[0] == 'Q' for s in contour) < 4:
        return False
    x0, y0, x1, y1 = poly.bounds
    w, h = x1 - x0, y1 - y0
    if min(w, h) < 60 or min(w, h) / max(w, h) < .94:
        return False
    return 4 * math.pi * poly.area / (poly.length * poly.length) >= .985


class SymbolCurves:
    def __init__(self, font, pen_class, cleaner):
        self.pen_class, self.cleaner = pen_class, cleaner
        self.glyphs = font.getGlyphSet(); cmap = font.getBestCmap()
        self.brackets = []
        # These are geometric reference components, not destination-name rules.
        for code in (0x0028, 0x0029, 0xFF08, 0xFF09, 0x3010, 0x3011,
                     0xFE35, 0xFE36, 0xFE3B, 0xFE3C):
            if code not in cmap: continue
            pen = pen_class(self.glyphs); self.glyphs[cmap[code]].draw(pen)
            for contour in pen.contours:
                contour = cleaner(contour)
                if contour:
                    self.brackets.append((contour, code in (0x3010, 0x3011, 0xFE3B, 0xFE3C)))
        self.oval = []
        if 0x3007 in cmap:
            pen = pen_class(self.glyphs); self.glyphs[cmap[0x3007]].draw(pen)
            self.oval = [cleaner(c) for c in pen.contours if c]

    def replacements(self, source_contours, rings):
        """Map target ring indices to Q/L contours with preserved curvature."""
        if not source_contours or not rings: return {}
        source_polys = [_poly(c) for c in source_contours]
        target_polys = [Polygon(r) if len(r) >= 3 else None for r in rings]
        output = {}; used = set()

        def match(source, threshold=.35):
            choices = []
            for i, poly in enumerate(target_polys):
                if i in used or poly is None or not poly.is_valid or not poly.area: continue
                intersection = source.intersection(poly).area
                union = source.area + poly.area - intersection
                score = intersection / union if union else 0
                if score >= threshold: choices.append((score, i))
            return max(choices)[1] if choices else None

        # Restore either actual circles or the source's oval ideographic zero.
        all_polys = [p for p in source_polys if p is not None]
        if all_polys:
            outer = max(all_polys, key=lambda p: p.area)
            overall = (min(p.bounds[0] for p in all_polys), min(p.bounds[1] for p in all_polys),
                       max(p.bounds[2] for p in all_polys), max(p.bounds[3] for p in all_polys))
            whole = all(abs(a-b) <= 5 for a, b in zip(outer.bounds, overall))
            groups = [(i, p) for i, (c, p) in enumerate(zip(source_contours, source_polys))
                      if _circle(p, c)]
            if whole and groups and any(p is outer for _, p in groups):
                centre = outer.centroid
                circles = [(i, p) for i, p in groups
                           if p.centroid.distance(centre) <= 5 and outer.covers(p)]
                # Single filled circles must be substantial, so punctuation
                # dots keep their separate angular treatment.
                if len(circles) >= 2 or min(outer.bounds[2]-outer.bounds[0],
                                            outer.bounds[3]-outer.bounds[1]) >= 220:
                    for si, poly in sorted(circles, key=lambda item: -item[1].area):
                        i = match(poly, .25)
                        if i is None: continue
                        segs = source_contours[si]
                        if LinearRing(sample(segs)).is_ccw != LinearRing(rings[i]).is_ccw:
                            segs = _reverse(segs)
                        output[i] = segs; used.add(i)
            # U+3007 is an oval, not a geometric circle; both its complete
            # source contours must match the source-shaped reference pair.
            if whole and len(self.oval) == 2:
                for si, contour in enumerate(source_contours):
                    if not any(_same_shape(contour, ref) for ref in self.oval): continue
                    i = match(source_polys[si], .25)
                    if i is None: continue
                    if LinearRing(sample(contour)).is_ccw != LinearRing(rings[i]).is_ccw:
                        contour = _reverse(contour)
                    output[i] = contour; used.add(i)

        for si, contour in enumerate(source_contours):
            if source_polys[si] is None: continue
            ref = next(((t, square) for t, square in self.brackets if _same_shape(contour, t)), None)
            if ref is not None:
                i = match(source_polys[si], .30)
                if i is None: continue
                segs = _square_corners(contour) if ref[1] else contour
                if LinearRing(sample(segs)).is_ccw != LinearRing(rings[i]).is_ccw:
                    segs = _reverse(segs)
                output[i] = segs; used.add(i)

        return output
