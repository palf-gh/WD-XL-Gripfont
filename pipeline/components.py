"""Carry hand-designed components into every glyph that contains them.

A reference component is a source contour of a designed glyph together with
its designed outline. In another glyph, a source contour with the same shape
(overlap ratio after normalising both bounding boxes) is the same component,
possibly stretched. The source positions of horizontal and vertical lines are
matched in order (dynamic programming on their relative positions); the
matched pairs define a piecewise-linear map for x and for y, and the designed
outline is mapped through it. The result is used only when it still follows
the target source closely and stays simple.
"""
from __future__ import annotations
import math
import numpy as np
from shapely import affinity
from shapely.geometry import LinearRing, Polygon
from shapely.validation import make_valid

MATCH_IOU = 0.80     # shape match of the source contours (normalised)
RESULT_IOU = 0.80    # mapped design against the target source contour
SKIP_COST = 0.06     # DP cost of leaving a line position unmatched


def line_levels(segs, axis_of, sub, axis):
    """Positions of the horizontal ('H': y) or vertical ('V': x) source lines."""
    k = 1 if axis == 'H' else 0
    vals = set()
    for s in segs:
        if s[0] == 'L' and math.dist(s[1], s[2]) >= 10 and axis_of(sub(s[2], s[1]), 0.5) == axis:
            vals.add(round(s[1][k]))
    return sorted(vals)


def align(ref, tgt, rlo, rhi, tlo, thi):
    """Order-preserving match of two sorted coordinate lists by relative
    position inside their extents. Returns matched pairs."""
    r = [(v - rlo) / max(rhi - rlo, 1) for v in ref]
    t = [(v - tlo) / max(thi - tlo, 1) for v in tgt]
    n, m = len(r), len(t)
    INF = float('inf')
    cost = [[INF] * (m + 1) for _ in range(n + 1)]
    back = [[None] * (m + 1) for _ in range(n + 1)]
    cost[0][0] = 0
    for i in range(n + 1):
        for j in range(m + 1):
            c = cost[i][j]
            if c == INF: continue
            if i < n and j < m:
                nc = c + abs(r[i] - t[j])
                if nc < cost[i + 1][j + 1]: cost[i + 1][j + 1] = nc; back[i + 1][j + 1] = (i, j, True)
            if i < n and c + SKIP_COST < cost[i + 1][j]:
                cost[i + 1][j] = c + SKIP_COST; back[i + 1][j] = (i, j, False)
            if j < m and c + SKIP_COST < cost[i][j + 1]:
                cost[i][j + 1] = c + SKIP_COST; back[i][j + 1] = (i, j, False)
    pairs, i, j = [], n, m
    while (i, j) != (0, 0):
        pi, pj, matched = back[i][j]
        if matched: pairs.append((ref[pi], tgt[pj]))
        i, j = pi, pj
    pairs.reverse()
    pairs = [(rlo, tlo)] + [p for p in pairs if rlo < p[0] < rhi and tlo < p[1] < thi] + [(rhi, thi)]
    # keep strictly increasing pairs only
    out = []
    for p in pairs:
        if not out or (p[0] > out[-1][0] and p[1] > out[-1][1]): out.append(p)
    return out


def normalised(poly):
    x0, y0, x1, y1 = poly.bounds
    return affinity.scale(affinity.translate(poly, -x0, -y0), 1 / max(x1 - x0, 1), 1 / max(y1 - y0, 1), origin=(0, 0))


def iou(a, b):
    u = a.union(b).area
    return a.intersection(b).area / u if u else 0


class Component:
    def __init__(self, name, src_segs, design_rings, inner=(), helpers=None, side=None, match=MATCH_IOU):
        """src_segs: the reference source contour (segments); design_rings:
        designed outline(s) replacing it; inner: [(src_segs, design_ring)] for
        contours inside it (the × of 离) carried with the same map."""
        self.name = name
        self.side = side  # 'left': the component must touch the glyph's left edge (偏)
        self.match = match  # shape match needed to recognise the anchor contour
        self.h = helpers
        self.src = src_segs
        self.poly = make_valid(Polygon(helpers['poly_of'](src_segs)))
        self.norm = normalised(self.poly)
        self.design = design_rings
        self.inner = []
        for segs, d in inner:
            ip = make_valid(Polygon(helpers['poly_of'](segs)))
            self.inner.append((ip, normalised(ip), d, segs))
        self.levels = {ax: line_levels(src_segs, helpers['axis_of'], helpers['sub'], ax) for ax in 'HV'}

    def mapping(self, ref_segs, tgt_segs, rbox, tbox):
        """Piecewise-linear x and y maps from matched line positions, extended
        linearly beyond the matched extent (for parts outside the anchor)."""
        def levels(segs_list, ax):
            vals = set()
            for segs in segs_list:
                vals.update(line_levels(segs, self.h['axis_of'], self.h['sub'], ax))
            return sorted(vals)
        rx0, ry0, rx1, ry1 = rbox
        tx0, ty0, tx1, ty1 = tbox
        px = align(levels(ref_segs, 'V'), levels(tgt_segs, 'V'), rx0, rx1, tx0, tx1)
        py = align(levels(ref_segs, 'H'), levels(tgt_segs, 'H'), ry0, ry1, ty0, ty1)
        def interp(v, pairs):
            a = [q[0] for q in pairs]; b = [q[1] for q in pairs]
            if v <= a[0]:
                k = (b[-1] - b[0]) / max(a[-1] - a[0], 1)
                return b[0] + (v - a[0]) * k
            if v >= a[-1]:
                k = (b[-1] - b[0]) / max(a[-1] - a[0], 1)
                return b[-1] + (v - a[-1]) * k
            return float(np.interp(v, a, b))
        return lambda p: (int(round(interp(p[0], px))), int(round(interp(p[1], py))))

    def apply(self, src_contours, rings):
        """Replace matching contours (and their parts) in rings; returns (rings, count)."""
        polys = [make_valid(Polygon(self.h['poly_of'](c))) if len(c) else None for c in src_contours]
        count = 0
        rings = list(rings)
        rx0, ry0, rx1, ry1 = self.poly.bounds
        ra = (rx1 - rx0) / max(ry1 - ry0, 1)
        used = set()
        gx0 = min(q.bounds[0] for q in polys if q is not None and q.area > 0)
        for i, (c, p) in enumerate(zip(src_contours, polys)):
            if p is None or p.area <= 0 or i in used: continue
            x0, y0, x1, y1 = p.bounds
            if self.side == 'left' and x0 > gx0 + 30: continue
            aspect = (x1 - x0) / max(y1 - y0, 1)
            if not 0.6 <= aspect / ra <= 1.7: continue
            sx, sy = (x1 - x0) / max(rx1 - rx0, 1), (y1 - y0) / max(ry1 - ry0, 1)
            if not (0.6 <= sx <= 1.6 and 0.6 <= sy <= 1.6): continue
            if iou(normalised(p), self.norm) < self.match: continue
            f0 = self.mapping([self.src], [c], self.poly.bounds, p.bounds)
            # parts: predicted place from the anchor map, then shape
            found = []
            for ip, inorm, idesign, isegs in self.inner:
                bx0, by0, bx1, by1 = ip.bounds
                a, b = f0((bx0, by0)), f0((bx1, by1))
                pred = Polygon([(a[0], a[1]), (b[0], a[1]), (b[0], b[1]), (a[0], b[1])])
                best = None
                for j, q in enumerate(polys):
                    if q is None or j == i or j in used or q.area <= 0: continue
                    qb = q.envelope
                    if iou(qb, pred) < 0.4: continue
                    sc = iou(normalised(q), inorm)
                    if sc >= 0.7 and (best is None or sc > best[0]): best = (sc, j)
                if best: found.append((best[1], ip, idesign, isegs))
            # the component is only recognised when every part is present
            if len(found) != len(self.inner): continue
            rbox = self.poly.bounds; tbox = p.bounds
            for j, ip, _, _ in found:
                rbox = (min(rbox[0], ip.bounds[0]), min(rbox[1], ip.bounds[1]), max(rbox[2], ip.bounds[2]), max(rbox[3], ip.bounds[3]))
                q = polys[j].bounds
                tbox = (min(tbox[0], q[0]), min(tbox[1], q[1]), max(tbox[2], q[2]), max(tbox[3], q[3]))
            f = self.mapping([self.src] + [x[3] for x in found], [c] + [src_contours[x[0]] for x in found], rbox, tbox)
            new = [f(q) for q in self.design]
            if len(set(new)) < 3 or not LinearRing(new).is_simple: continue
            if iou(make_valid(Polygon(new)), p) < RESULT_IOU: continue
            if LinearRing(new).is_ccw != LinearRing(rings[i]).is_ccw: new = new[::-1]
            trial = list(rings)
            trial[i] = new
            ok = True
            for j, ip, idesign, _ in found:
                inew = [f(q) for q in idesign]
                if len(set(inew)) < 3 or not LinearRing(inew).is_simple: ok = False; break
                if iou(make_valid(Polygon(inew)), polys[j]) < 0.6: ok = False; break
                if LinearRing(inew).is_ccw != LinearRing(rings[j]).is_ccw: inew = inew[::-1]
                trial[j] = inew
            if not ok: continue
            used.update(j for j, *_ in found)
            used.add(i)
            rings = trial
            count += 1
        return rings, count
