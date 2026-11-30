"""WD-XL JIS90 corner experiment: one pass from the source font to a candidate.

    python build.py [--only=文字列] [--out=path] [--jobs=N]

Stages (all in this process, nothing read back from earlier outputs):
 1. Outline conversion. Every source contour is split into real straight lines
    and curve runs. Each run gets exactly one class (logged per glyph):
      corner        rounded corner -> sharp vertex at the lines' intersection
      concave       inner fillet (any radius) -> sharp inner vertex
      cap           U-turn (slot end, round stroke end) -> flat H or V cut at
                    the run's extreme
      chamfer       large convex lower-right corner -> 45° edge
      step          S-bend -> split at the inflection with a horizontal or
                    vertical line (a jog becomes a right-angle step)
      straight      lines nearly parallel -> joined by the chord
    Diagonals therefore only come from straight source lines and the chamfer.
    Contours without any straight line: slot -> rectangle, dot -> diamond from
    the source sides, anything else is reported.
 2. Snap vertices to the heights/positions of the source's horizontal and
    vertical lines; clip to the source glyph's bounding box (spikes that leave
    the frame are cut flat at the frame).
 3. Slanted strokes: the edge pieces on each side become one straight line,
    both sides parallel.
 4. Hand-designed glyphs (designs.py) replace the result.
 5. Metrics: lsb = xMin, tsb keeps tsb + yMax of the source.
 6. Validation report.
"""
from __future__ import annotations
import copy, json, math, os, sys, time
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from fontTools.pens.basePen import BasePen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from shapely.geometry import LinearRing, Point, Polygon, box
from shapely.validation import make_valid
from kana_repairs import repair as repair_local_geometry
from shape_repairs import repair as repair_shapes
from diagonal_repairs import repair as repair_diagonal_transitions
from chamfer_repairs import repair as repair_source_chamfers
from top_stem_repairs import repair as repair_top_stems
from parallel_repairs import repair as repair_collapsed_parallel_edges
from diacritic_curves import CurvedMarks, sample as sample_curved_mark, wave_contour
from circumflex_repairs import repair as repair_circumflex
from ids_repairs import repair as repair_dashed_corners
from punctuation_repairs import repair as repair_punctuation
from symbol_curves import SymbolCurves

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
UPSTREAM = Path(os.environ.get('GRIPFONT_UPSTREAM_DIR', ROOT / '.upstream-cache/fonts'))
SOURCE = UPSTREAM / 'TTF/WD-XLLubrifontJPS-Regular.ttf'
sys.path.insert(0, str(HERE))
from designs import DESIGNS, COMPONENTS  # noqa: E402

OVERSHOOT = 20.0      # convex vertex may pass the source curve by this much
CHAMFER_CHORD = 60.0  # lower-right corners at least this large become 45°
SNAP = 2.5            # snap to source horizontal/vertical line positions
AXIS_TOL = 2.0        # degrees: a line this close to H/V counts as H/V
NOISE = 0.25          # degrees of turning ignored when finding inflections
MIN_PHASE = 12.0      # degrees: smaller turning phases merge into neighbours


# ---------------------------------------------------------------- geometry
def sub(a, b): return (a[0] - b[0], a[1] - b[1])
def add(a, b): return (a[0] + b[0], a[1] + b[1])
def mul(a, k): return (a[0] * k, a[1] * k)
def cross(a, b): return a[0] * b[1] - a[1] * b[0]
def dot(a, b): return a[0] * b[0] + a[1] * b[1]
def norm(a):
    l = math.hypot(*a)
    return (a[0] / l, a[1] / l) if l else (0.0, 0.0)
def angle(v): return math.degrees(math.atan2(v[1], v[0]))
def wrap(a): return (a + 180.0) % 360.0 - 180.0
def axis_of(v, tol=AXIS_TOL):
    a = angle(v) % 180
    if min(a, 180 - a) <= tol: return 'H'
    if abs(a - 90) <= tol: return 'V'
    return None
def is45(v, tol=3.0):
    a = angle(v) % 90
    return abs(a - 45) <= tol


def intersect(p, u, q, v):
    """Intersection of lines p + t u and q + s v (None when parallel)."""
    d = cross(u, v)
    if abs(d) < 1e-9: return None
    t = cross(sub(q, p), v) / d
    return add(p, mul(u, t))


class Line:
    """A straight line: a real source line or a virtual one through a point."""
    __slots__ = ('p', 'q', 'u', 'virtual')
    def __init__(self, p, q=None, u=None, virtual=False):
        self.p = p
        self.q = q if q is not None else p
        self.u = norm(u if u is not None else sub(self.q, p))
        self.virtual = virtual


# --------------------------------------------------------------- source read
class Segments(BasePen):
    def __init__(self, gs):
        super().__init__(gs)
        self.contours = []
    def _moveTo(self, p):
        self.contours.append([]); self.start = p
    def _lineTo(self, p):
        a = self._getCurrentPoint()
        if a != p: self.contours[-1].append(('L', a, p))
    def _qCurveToOne(self, c, p):
        self.contours[-1].append(('Q', self._getCurrentPoint(), c, p))
    def _closePath(self):
        c = self.contours[-1]
        if c and c[-1][-1] != self.start: c.append(('L', c[-1][-1], self.start))
    _endPath = _closePath


def clean_source(segs):
    """Remove flaws of the source outline before conversion: segments shorter
    than 3.5 units (tiny loops, as at the corner of ブ) and curves that turn
    back on themselves (the spike in 陝) become straight."""
    out = []
    for sg in segs:
        a, b = sg[1], sg[-1]
        if math.dist(a, b) < 3.5:
            continue
        if out and out[-1][-1] != a:
            sg = (sg[0], out[-1][-1]) + sg[2:]
        if sg[0] == 'Q':
            a, c, b = sg[1], sg[2], sg[3]
            t0, t1 = sub(c, a), sub(b, c)
            if math.hypot(*t0) and math.hypot(*t1) and dot(norm(t0), norm(t1)) < -0.5:
                sg = ('L', a, b)
            else:
                dx, dy = b[0] - a[0], b[1] - a[1]
                length = math.hypot(dx, dy)
                if (length >= 50 and abs(dx) >= 5 and abs(dy) >= 5
                        and abs(dx * (c[1] - a[1]) - dy * (c[0] - a[0])) / length <= 1.5):
                    sg = ('L', a, b)
        out.append(sg)
    if len(out) < 2: return []
    if out[0][1] != out[-1][-1]:
        out[0] = (out[0][0], out[-1][-1]) + out[0][2:]
    return out


def sample(seg, n=16):
    """Points and tangent angles along a segment (excluding its start)."""
    if seg[0] == 'L':
        a, b = seg[1], seg[2]
        k = max(1, int(math.dist(a, b) / 4))
        th = angle(sub(b, a))
        return [(add(a, mul(sub(b, a), i / k)), th) for i in range(1, k + 1)]
    a, c, b = seg[1], seg[2], seg[3]
    out = []
    for i in range(1, n + 1):
        t = i / n
        p = tuple((1 - t) ** 2 * a[j] + 2 * (1 - t) * t * c[j] + t * t * b[j] for j in (0, 1))
        d = tuple(2 * (1 - t) * (c[j] - a[j]) + 2 * t * (b[j] - c[j]) for j in (0, 1))
        if d == (0, 0): d = sub(b, a)
        out.append((p, angle(d)))
    return out


def real_line(seg, small=False):
    if seg[0] != 'L': return False
    v = sub(seg[2], seg[1]); l = math.hypot(*v)
    if l < 2: return False
    if small and l >= 5 and is45(v, 15.0):
        return True  # dots: short near-45° lines are their 45° cuts
    return axis_of(v) is not None or (is45(v) and l >= 5) or l >= 12


def snapped45(v):
    """Unit vector of v turned to the nearest exact 45° direction."""
    a = round((angle(v) - 45) / 90) * 90 + 45
    return (math.cos(math.radians(a)), math.sin(math.radians(a)))


# ------------------------------------------------------------ run handling
def run_samples(start, run):
    pts, ths = [start], []
    for seg in run:
        for p, th in sample(seg):
            pts.append(p); ths.append(th)
    return pts, ths


def phases(A, B, ths):
    """Split the turning of a run into same-sign phases.
    Returns [(turn, index_of_split_after)] with indices into ths."""
    dirs = [angle(A.u)] + ths + [angle(B.u)]
    d = [wrap(b - a) for a, b in zip(dirs, dirs[1:])]
    out = []  # [sign, total, start, end]
    for i, x in enumerate(d):
        if abs(x) < NOISE: continue
        s = 1 if x > 0 else -1
        if out and out[-1][0] == s:
            out[-1][1] += x; out[-1][3] = i
        else:
            out.append([s, x, i, i])
    # merge small phases into neighbours
    changed = True
    while changed and len(out) > 1:
        changed = False
        for k, ph in enumerate(out):
            if abs(ph[1]) < MIN_PHASE:
                j = k - 1 if k else 1
                out[j][1] += ph[1]; out[j][2] = min(out[j][2], ph[2]); out[j][3] = max(out[j][3], ph[3])
                out[j][0] = 1 if out[j][1] > 0 else -1
                del out[k]
                # re-merge equal signs
                m = []
                for q in out:
                    if m and m[-1][0] == q[0]:
                        m[-1][1] += q[1]; m[-1][3] = q[3]
                    else: m.append(q)
                out = m; changed = True
                break
    return out, d


def split_line(prev_u, next_u, point, tangent, jog45=False):
    """Virtual line through an inflection. A jog between parallel horizontal
    or vertical lines becomes a right-angle step; otherwise an H/V line is used
    only when the source runs within 30° of that axis at the inflection, and
    the source's own (slanted) direction is kept when it really runs slanted
    (curved diagonal strokes such as 又 or 女)."""
    t = (math.cos(math.radians(tangent)), math.sin(math.radians(tangent)))
    both_axis = axis_of(prev_u) and axis_of(next_u)
    if jog45:
        # a short tab joining a stem (勿's top-left): the jog is a 45° slope
        return Line(point, u=snapped45(t), virtual=True)
    off = min(abs(wrap(tangent - a)) for a in (0, 90, 180, -90))
    if not both_axis and off > 30:
        return Line(point, u=t, virtual=True)
    return split_axis_line(prev_u, next_u, point, tangent)


def split_axis_line(prev_u, next_u, point, tangent):
    """Horizontal or vertical virtual line through a split point."""
    cands = []
    for ax, u in (('H', (1.0, 0.0)), ('V', (0.0, 1.0))):
        bad = any(abs(cross(u, w)) < math.sin(math.radians(15)) for w in (prev_u, next_u))
        closeness = abs(dot(u, (math.cos(math.radians(tangent)), math.sin(math.radians(tangent)))))
        cands.append((bad, -closeness, ax, u))
    cands.sort()
    u = cands[0][3]
    # keep the direction of travel
    t = (math.cos(math.radians(tangent)), math.sin(math.radians(tangent)))
    if dot(u, t) < 0: u = mul(u, -1)
    return Line(point, u=u, virtual=True)


def area_error(poly_pts, src_region):
    try:
        p = make_valid(Polygon(poly_pts))
        return p.symmetric_difference(src_region).area
    except Exception:
        return float('inf')


def flat_cut(A, B, pts, local, axis_pref=None):
    """Cut a turn flat with a horizontal or vertical line at the run's extreme."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    best = None
    for ax in ('H', 'V'):
        if axis_pref and ax != axis_pref: continue
        u = (1.0, 0.0) if ax == 'H' else (0.0, 1.0)
        # the extreme lies in the direction the run travels away from A
        k = 1 if ax == 'H' else 0
        lead = A.u[k] - B.u[k]
        if abs(lead) < 1e-6:
            continue
        level = max(ys if ax == 'H' else xs) if lead > 0 else min(ys if ax == 'H' else xs)
        p = (0.0, level) if ax == 'H' else (level, 0.0)
        v1 = intersect(A.p, A.u, p, u); v2 = intersect(p, u, B.p, B.u)
        if v1 is None or v2 is None: continue
        if math.dist(v1, pts[0]) > 400 or math.dist(v2, pts[-1]) > 400: continue
        # area between the cut outline and the source run
        try:
            err = make_valid(Polygon([pts[0], v1, v2, pts[-1]] + pts[::-1][1:-1])).area
        except Exception:
            err = float('inf')
        if best is None or err < best[0]:
            best = (err, [v1, v2], ax)
    return best


def corner_run(A, B, pts, ths, total, local, contour_filled_left=True):
    """Vertices for one monotone run; a vertex far from the source curve
    (nearly parallel lines) falls back to the chord."""
    verts, cls = corner_run_raw(A, B, pts, ths, total, local)
    if len(pts) >= 2 and cls not in ('straight',):
        from shapely.geometry import LineString
        curve = LineString(pts)
        chord = math.dist(pts[0], pts[-1])
        limit = max(30.0, 0.8 * chord + 10)
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        m = OVERSHOOT
        outside = lambda v: v[0] < min(xs) - m or v[0] > max(xs) + m or v[1] < min(ys) - m or v[1] > max(ys) + m
        if any(curve.distance(Point(v)) > limit or outside(v) for v in verts):
            return [pts[0], pts[-1]], 'far-chord'
    return verts, cls


def corner_run_raw(A, B, pts, ths, total, local):
    """Vertices for one monotone run between lines A and B; returns (verts, cls)."""
    chord = math.dist(pts[0], pts[-1])
    if abs(total) < 5:
        return [pts[0], pts[-1]], 'straight'
    if abs(total) >= 160:
        res = flat_cut(A, B, pts, local)
        if res: return res[1], 'cap'
        return [pts[0], pts[-1]], 'straight'
    v = intersect(A.p, A.u, B.p, B.u)
    if v is None:
        return [pts[0], pts[-1]], 'straight'
    if total < 0:  # filled side on the left: right turn = inner corner
        return [v], 'concave'
    # convex
    outA = (A.u[1], -A.u[0]); outB = (B.u[1], -B.u[0])  # outward normals
    if (80 <= total <= 100 and axis_of(A.u) and axis_of(B.u) and chord >= CHAMFER_CHORD):
        n = norm(add(outA, outB))
        if n[0] > 0.5 and n[1] < -0.5:  # outer side faces down-right
            mid_dir = norm(add(A.u, B.u))
            j = int(np.argmax([dot(p, n) for p in pts]))
            c = pts[j]
            v1 = intersect(A.p, A.u, c, mid_dir); v2 = intersect(c, mid_dir, B.p, B.u)
            if v1 and v2: return [v1, v2], 'chamfer'
    # A vertex far beyond the source curve (a long spike from a rounded stroke
    # end) is cut flat at the curve's extreme.
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    over = max(v[0] - max(xs), min(xs) - v[0], v[1] - max(ys), min(ys) - v[1], 0)
    if over > OVERSHOOT:
        res = flat_cut(A, B, pts, local)
        if res: return res[1], 'cut'
    return [v], 'corner'


def handakuten_arc(A, B, pts, ths):
    """The part of a run that follows a handakuten at a constant distance (the
    space cut for it) stays a circular arc; the rest of the run is converted
    as usual around it."""
    for centre, radius in _circles:
        ds = [math.dist(p, centre) for p in pts]
        band = [radius + 2 <= d <= radius + 80 for d in ds]
        best, i = None, 0
        while i < len(ds):
            if not band[i]:
                i += 1
                continue
            j = i
            while j + 1 < len(ds) and band[j + 1]:
                j += 1
            if best is None or j - i > best[1] - best[0]:
                best = (i, j)
            i = j + 1
        if not best:
            continue
        i0, i1 = best
        med = sorted(ds[i0:i1 + 1])[(i1 - i0) // 2]
        while i0 < i1 and abs(ds[i0] - med) > 4:
            i0 += 1
        while i1 > i0 and abs(ds[i1] - med) > 4:
            i1 -= 1
        if math.dist(pts[i0], pts[i1]) < 15:
            continue
        verts = []

        def tangent(k):
            k = min(max(k - 1, 0), len(ths) - 1)
            return (math.cos(math.radians(ths[k])), math.sin(math.radians(ths[k])))
        if i0 > 0:
            L1 = Line(pts[i0], u=tangent(i0), virtual=True)
            seg = pts[:i0 + 1]
            sth = ths[:i0]
            dirs = [angle(A.u)] + sth + [angle(L1.u)]
            tot = sum(wrap(b - a) for a, b in zip(dirs, dirs[1:]))
            v, _ = corner_run(A, L1, seg, sth, tot, None)
            verts.extend(v)
        from shapely.geometry import LineString
        arc = list(LineString(pts[i0:i1 + 1]).simplify(0.8).coords)
        thin = [arc[0]]
        for q in arc[1:]:
            if math.dist(q, thin[-1]) >= 4: thin.append(q)
        if thin[-1] != arc[-1]:
            thin[-1] = arc[-1]
        verts.extend(thin)
        _protect.update(tuple(int(round(c)) for c in q) for q in thin)
        if i1 < len(pts) - 1:
            L2 = Line(pts[i1], u=tangent(i1 + 1), virtual=True)
            seg = pts[i1:]
            sth = ths[i1:]
            dirs = [angle(L2.u)] + sth + [angle(B.u)]
            tot = sum(wrap(b - a) for a, b in zip(dirs, dirs[1:]))
            v, _ = corner_run(L2, B, seg, sth, tot, None)
            verts.extend(v)
        return verts
    return None


def notched_cap(A, B, pts):
    """U-turn between antiparallel horizontal/vertical lines with a small
    bump in its middle (a dot fused to a bar by ink, as in 舟): a flat end
    with a 45° triangular notch, the dot read as a diamond."""
    if not (axis_of(A.u) and axis_of(B.u) and dot(A.u, B.u) < -0.99): return None
    u = A.u
    proj = [dot(p, u) for p in pts]
    L = max(proj)
    n = len(pts)
    w = (-u[1], u[0]) if dot(sub(B.p, A.q), (-u[1], u[0])) > 0 else (u[1], -u[0])  # across, A to B
    across = [dot(p, w) for p in pts]
    at = [i for i in range(n) if proj[i] >= L - 3]
    if len(at) < 2: return None
    mid = [i for i in range(at[0] + 1, at[-1]) if proj[i] < L - 8]
    if not mid: return None
    if any(at[0] < i < at[-1] and proj[i] >= L - 3 for i in range(mid[0], mid[-1] + 1)): return None
    j = min(mid, key=lambda i: proj[i])
    depth = L - proj[j]
    if depth > 45: return None
    c = across[j]
    half = depth
    lo, hi = min(across[at[0]], across[at[-1]]), max(across[at[0]], across[at[-1]])
    if not (lo < c - half and c + half < hi): return None
    capP = mul(u, L)
    v1 = intersect(A.p, A.u, capP, w); v2 = intersect(capP, w, B.p, B.u)
    if not v1 or not v2: return None
    base = lambda a: add(mul(u, L), mul(w, a))
    apex = add(mul(u, L - half), mul(w, c))
    return [v1, base(c - half), apex, base(c + half), v2]


def convert_run(A, B, run, local):
    """Return (vertices, [classes]) for the curve run between real lines A, B."""
    pts, ths = run_samples(A.q, run)
    arc = handakuten_arc(A, B, pts, ths)
    if arc:
        return arc, ['round']
    nc = notched_cap(A, B, pts)
    if nc:
        return nc, ['notch']
    phs, d = phases(A, B, ths)
    big = [ph for ph in phs if abs(ph[1]) >= 200]
    if len(phs) <= 1 and not big:
        total = sum(d)
        verts, cls = corner_run(A, B, pts, ths, total, local)
        return verts, [cls]
    # split points: inflections (S-bends) get an H/V line chosen by
    # split_line; phases turning 200° or more are also split wherever their
    # tangent is horizontal or vertical (the line follows that tangent).
    splits = []  # (index into ths, kind, axis direction or None)
    for k in range(len(phs) - 1):
        a_end, b_start = phs[k][3], phs[k + 1][2]
        # d[i] is the turn between dirs[i] and dirs[i+1]; dirs[i+1] = ths[i]
        idx = min(max((a_end + b_start) // 2, 0), len(ths) - 1)
        splits.append((idx, 'S', None))
    if big:
        un = list(np.degrees(np.unwrap(np.radians(ths))))
        for ph in big:
            lo, hi = max(ph[2] - 1, 0), min(ph[3], len(un) - 1)
            for i in range(lo, hi):
                a0, a1 = un[i], un[i + 1]
                for m in range(math.ceil(min(a0, a1) / 90), math.floor(max(a0, a1) / 90) + 1):
                    if min(a0, a1) < m * 90 <= max(a0, a1):
                        u = (round(math.cos(math.radians(m * 90))), round(math.sin(math.radians(m * 90))))
                        splits.append((i + 1 if i + 1 < len(ths) else i, 'W', u))
    splits.sort()
    dedup = []
    for sp in splits:
        if dedup and sp[0] - dedup[-1][0] < 2: continue
        if sp[0] <= 0 or sp[0] >= len(ths) - 1: continue
        dedup.append(sp)
    splits = [sp[0] for sp in dedup]
    lines = [A]
    for n, (idx, kind, u) in enumerate(dedup):
        if kind == 'W':
            lines.append(Line(pts[idx + 1], u=u, virtual=True))
        else:
            # parallel jog: 45° when the earlier side is a short tab starting
            # at the glyph's top or bottom (勿's top-left) and the jog runs as
            # long along the lines as it shifts across them
            jog45 = False
            prevL = lines[-1]
            if n == len(dedup) - 1 and _frame is not None and axis_of(prevL.u) and axis_of(B.u)                     and abs(cross(prevL.u, B.u)) < 0.05:
                k = 0 if axis_of(B.u) == 'V' else 1      # coordinate across the lines
                shift = abs(B.p[k] - prevL.p[k])
                along = abs(B.p[1 - k] - pts[idx + 1][1 - k])
                if prevL is A:
                    tab = math.dist(A.p, A.q); ends = (A.p, A.q)
                else:
                    tab = abs(pts[idx + 1][1 - k] - A.q[1 - k]); ends = (A.p, A.q)
                at_end = any(abs(pt[1 - k] - lim) <= 15 for pt in ends for lim in (_frame[1 - k], _frame[3 - k]))
                if tab <= 90 and shift >= 15 and along >= 0.8 * shift and at_end:
                    jog45 = True
            lines.append(split_line(lines[-1].u, B.u, pts[idx + 1], ths[idx], jog45))
    lines.append(B)
    if len(lines) == 2:
        verts, cls = corner_run(A, B, pts, ths, sum(d), local)
        return verts, [cls]
    verts, classes = [], []
    bounds = [0] + [s + 1 for s in splits] + [len(pts) - 1]
    for k in range(len(lines) - 1):
        seg_pts = pts[bounds[k]:bounds[k + 1] + 1]
        seg_ths = ths[max(bounds[k] - 1, 0):bounds[k + 1]]
        if len(seg_pts) < 2:
            continue
        L1, L2 = lines[k], lines[k + 1]
        dirs = [angle(L1.u)] + seg_ths + [angle(L2.u)]
        total = sum(wrap(b - a) for a, b in zip(dirs, dirs[1:]))
        v, cls = corner_run(L1, L2, seg_pts, seg_ths, total, None)
        verts.extend(v); classes.append(cls)
    if any(k == 'S' for _, k, _ in dedup): classes.append('step')
    if any(k == 'W' for _, k, _ in dedup): classes.append('wrap')
    return verts, classes


# --------------------------------------------------------- whole contours
def poly_of(segs):
    pts = [segs[0][1]]
    for s in segs:
        pts.extend(p for p, _ in sample(s, 8))
    return pts


def convert_curve_only(segs):
    """Contour without straight lines: support lines in the 8 directions
    (H, V, 45°) form an octagon; the shortest side is dropped while it is
    under 35 % of the longest. Slots end as rectangles, dots as diamonds and
    the small counters of 機 as triangles."""
    pts = poly_of(segs)
    poly = make_valid(Polygon(pts))
    bx0, by0, bx1, by1 = poly.bounds
    if poly.area / max((bx1 - bx0) * (by1 - by0), 1) >= 0.72:
        # ellipses, stadiums, rounded rectangles: narrow holes are rectangles
        return [(bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1)], 'slot'
    normals = [(math.cos(math.radians(a)), math.sin(math.radians(a))) for a in range(0, 360, 45)]
    lines = [(n, max(dot(p, n) for p in pts)) for n in normals]

    def vertices(ls):
        out = []
        for i in range(len(ls)):
            (n1, c1), (n2, c2) = ls[i - 1], ls[i]
            d = n1[0] * n2[1] - n1[1] * n2[0]
            if d <= 1e-9:  # neighbours parallel or turning the wrong way
                return None
            out.append(((c1 * n2[1] - c2 * n1[1]) / d, (n1[0] * c2 - n2[0] * c1) / d))
        return out

    while len(lines) > 3:
        vs = vertices(lines)
        if vs is None: break
        lens = [math.dist(vs[i], vs[(i + 1) % len(vs)]) for i in range(len(vs))]
        # lens[i] is the side on lines[i]
        # horizontal/vertical sides are kept in preference to 45° ones
        axis = [abs(n[0]) < 1e-9 or abs(n[1]) < 1e-9 for n, _ in lines]
        k = min(range(len(lens)), key=lambda i: lens[i] * (1.5 if axis[i] else 1.0))
        if lens[k] >= 0.35 * max(lens): break
        trial = lines[:k] + lines[k + 1:]
        if vertices(trial) is None: break
        lines = trial
    vs = vertices(lines)
    axis_only = all(abs(n[0]) < 1e-9 or abs(n[1]) < 1e-9 for n, _ in lines)
    cls = 'slot' if axis_only and len(lines) == 4 else 'dot' if len(lines) == 4 else \
        'triangle' if len(lines) == 3 else f'{len(lines)}-gon'
    q = make_valid(Polygon(vs)) if vs else None
    if not q or not q.area or q.intersection(poly).area / q.union(poly).area < 0.7:
        x0, y0, x1, y1 = poly.bounds
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], 'unclassified-rect'
    return vs, cls


def diamond(pts):
    """45° diamond from the four diagonal support lines of a dot."""
    ns = [(math.cos(math.radians(a)), math.sin(math.radians(a))) for a in (45, 135, 225, 315)]
    cs = [max(dot(p, n) for p in pts) for n in ns]
    vs = []
    for i in range(4):
        (n1, c1), (n2, c2) = (ns[i - 1], cs[i - 1]), (ns[i], cs[i])
        d = n1[0] * n2[1] - n1[1] * n2[0]
        vs.append(((c1 * n2[1] - c2 * n1[1]) / d, (n1[0] * c2 - n2[0] * c1) / d))
    q = make_valid(Polygon(vs)); src = make_valid(Polygon(pts))
    if not q.area or q.intersection(src).area / q.union(src).area < 0.65: return None
    return clean(vs)


def orient_like(points, src_pts):
    if len(points) < 3: return points
    if LinearRing(points).is_ccw != LinearRing(src_pts).is_ccw:
        return points[::-1]
    return points


def clean(points):
    pts = [tuple(int(round(v)) for v in p) for p in points]
    pts = [p for i, p in enumerate(pts) if p != pts[i - 1]]
    changed = True
    while changed and len(pts) > 3:
        changed = False
        for i in range(len(pts)):
            a, p, b = pts[i - 1], pts[i], pts[(i + 1) % len(pts)]
            if cross(sub(p, a), sub(b, p)) == 0 and dot(sub(p, a), sub(b, p)) >= 0:
                del pts[i]; changed = True; break
            if a == b:
                del pts[i]; changed = True; break
    return pts


def convert_contour(segs, src_region, force=frozenset()):
    """Returns (points, classes, mode). Small contours whose line-based
    conversion needed chords (hooks, commas) may use the support-polygon fit
    instead when it follows the source more closely."""
    # small dot-like shapes without any horizontal/vertical straight line (the
    # slanted teardrops of 氺, 灬, 丷) are fitted with H/V/45° sides directly
    if not force:
        # compact dots (禾, 氵, 丶) without horizontal/vertical lines: a diamond of
        # 45° sides touching the source. Elongated hooks (氺) keep their L-shape.
        sp = poly_of(segs)
        bx0, by0, bx1, by1 = make_valid(Polygon(sp)).bounds
        w, h = bx1 - bx0, by1 - by0
        axis_lines = [s for s in segs if s[0] == 'L' and math.dist(s[1], s[2]) >= 15 and axis_of(sub(s[2], s[1]))]
        if max(w, h) <= 130 and 0.75 <= w / max(h, 1) <= 1.33 and not axis_lines                 and LinearRing(sp).is_ccw:  # black dots only; round counters stay rectangles
            dia = diamond(sp)
            if dia:
                return orient_like(dia, sp), ['diamond'], 'dot-fit', {}
    pts, classes, mode, owners = convert_contour_lines(segs, force)
    if mode in ('partial-chord', 'chord', 'polyline'):
        src_pts = poly_of(segs)
        src = make_valid(Polygon(src_pts))
        x0, y0, x1, y1 = src.bounds
        convex = src.area / max(src.convex_hull.area, 1) >= 0.85
        if (max(x1 - x0, y1 - y0) <= 160 and convex) or mode == 'polyline':
            alt, cls = convert_curve_only(segs)
            if cls != 'unclassified-rect':
                alt = orient_like(clean(alt), src_pts)
                def err(p):
                    try: return make_valid(Polygon(p)).symmetric_difference(src).area
                    except Exception: return float('inf')
                if len(alt) >= 3 and LinearRing(alt).is_simple and (mode == 'polyline' or err(alt) < err(pts)):
                    return alt, [cls], 'support-fit', {}
    if mode == 'polyline':
        # last resort: the repaired source outline, simplified to a polygon
        from shapely.geometry import LineString
        src_pts = poly_of(segs)
        g = make_valid(Polygon(src_pts))
        polys = [g] if g.geom_type == 'Polygon' else [q for q in getattr(g, 'geoms', []) if q.geom_type == 'Polygon']
        if polys:
            big = max(polys, key=lambda q: q.area)
            simp = big.simplify(4, preserve_topology=True)
            if simp.geom_type == 'Polygon':
                ring = clean(list(simp.exterior.coords)[:-1])
                if len(ring) >= 3 and LinearRing(ring).is_simple:
                    want = LinearRing(src_pts).is_ccw if LinearRing(src_pts).is_simple else True
                    if LinearRing(ring).is_ccw != want: ring = ring[::-1]
                    return ring, ['simplified'], 'simplified', {}
    return pts, classes, mode, owners


def convert_contour_lines(segs, force=frozenset()):
    src_pts = poly_of(segs)
    bx0, by0, bx1, by1 = Polygon(src_pts).bounds
    # small filled shapes (dots); counters keep the ordinary rules
    small = max(bx1 - bx0, by1 - by0) <= 200 and (bx1 - bx0) * (by1 - by0) <= 30000         and LinearRing(src_pts).is_ccw
    real = lambda sg: real_line(sg, small)
    lines_idx = [i for i, s in enumerate(segs) if real(s)]
    if not lines_idx:
        pts, cls = convert_curve_only(segs)
        return orient_like(pts, src_pts), [cls], 'curve-only', {}
    first = lines_idx[0]
    segs = segs[first:] + segs[:first]
    items = []  # alternating Line / run
    i = 0
    while i < len(segs):
        if real(segs[i]):
            v = sub(segs[i][2], segs[i][1])
            u = snapped45(v) if small and not axis_of(v) and is45(v, 15.0) else None
            items.append(Line(segs[i][1], segs[i][2], u=u)); i += 1
        else:
            j = i
            while j < len(segs) and not real(segs[j]): j += 1
            items.append(segs[i:j]); i = j
    items = merge_concave_chamfers(items)
    # every line is followed by a run (an empty run = lines meet directly)
    seq = []
    for it in items:
        if isinstance(it, Line) and seq and isinstance(seq[-1], Line):
            seq.append([])
        seq.append(it)
    if isinstance(seq[-1], Line):
        seq.append([])
    items = seq
    lines = [k for k, it in enumerate(items) if isinstance(it, Line)]
    src_ccw = LinearRing(src_pts).is_ccw
    chord_runs = set(force)
    for attempt in range(8):
        verts, owner, classes = [], [], []
        for k in lines:
            A, run, B = items[k], items[(k + 1) % len(items)], items[(k + 2) % len(items)]
            if not run:
                v, cls = [A.q], []
            elif k in chord_runs:
                v, cls = [A.q, B.p], ['chord']
            else:
                v, cls = convert_run(A, B, run, None)
            verts.extend(v); owner.extend([k] * len(v)); classes.extend(cls)
        pts, own = clean_owned(verts, owner)
        bad = bad_runs(pts, own)
        if len(pts) >= 3 and not bad and LinearRing(pts).is_ccw == src_ccw:
            owners = dict(zip(pts, own))
            pts = clean(pts)
            if len(pts) >= 3 and LinearRing(pts).is_simple:
                return pts, classes, ('partial-chord' if chord_runs else 'full'), owners
        if not bad or bad <= chord_runs:
            break
        chord_runs |= bad
    verts = []
    for k in lines:
        A, B = items[k], items[(k + 2) % len(items)]
        verts.extend([A.q, B.p])
    pts = clean(verts)
    if len(pts) >= 3 and LinearRing(pts).is_simple and LinearRing(pts).is_ccw == src_ccw:
        return pts, ['chord'], 'chord', {}
    return clean(src_pts), ['failed'], 'polyline', {}


def merge_concave_chamfers(items, max_len=70):
    """A short slanted line between a horizontal and a vertical line at an inner
    (concave) corner is absorbed into the run: the inner corner becomes a right
    angle. Outer 45° corners stay."""
    while True:
        idx = [k for k, it in enumerate(items) if isinstance(it, Line)]
        if len(idx) < 3: return items
        hit = None
        for n, k in enumerate(idx):
            D = items[k]
            if axis_of(D.u) or math.dist(D.p, D.q) > max_len: continue
            A, Bl = items[idx[n - 1]], items[idx[(n + 1) % len(idx)]]
            if not (axis_of(A.u) and axis_of(Bl.u) and axis_of(A.u) != axis_of(Bl.u)): continue
            if cross(A.u, D.u) < 0 and cross(D.u, Bl.u) < 0:
                hit = k; break
        if hit is None: return items
        k = hit
        n = len(items)
        before = items[k - 1] if not isinstance(items[k - 1], Line) else None
        after = items[(k + 1) % n] if not isinstance(items[(k + 1) % n], Line) else None
        merged = list(before or []) + [('L', items[k].p, items[k].q)] + list(after or [])
        drop = {k}
        if before is not None: drop.add((k - 1) % n)
        if after is not None: drop.add((k + 1) % n)
        first = min(drop) if not (0 in drop and n - 1 in drop) else n - 1
        new = []
        for j, it in enumerate(items):
            if j in drop:
                if j == first: new.append(merged)
                continue
            new.append(it)
        if first == n - 1 and 0 in drop:
            # merged run wraps around the start: keep it at the end
            pass
        items = new


def clean_owned(verts, owner):
    pts, own = [], []
    for p, o in zip(verts, owner):
        p = tuple(int(round(v)) for v in p)
        if pts and pts[-1] == p: continue
        pts.append(p); own.append(o)
    while len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop(); own.pop()
    return pts, own


def seg_cross(a, b, c, d):
    def orient(p, q, r):
        v = cross(sub(q, p), sub(r, p))
        return (v > 0) - (v < 0)
    def on(p, q, r):
        return min(p[0], q[0]) <= r[0] <= max(p[0], q[0]) and min(p[1], q[1]) <= r[1] <= max(p[1], q[1])
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    if o1 != o2 and o3 != o4: return True
    return (o1 == 0 and on(a, b, c)) or (o2 == 0 and on(a, b, d)) or \
        (o3 == 0 and on(c, d, a)) or (o4 == 0 and on(c, d, b))


def bad_runs(pts, own):
    """Runs whose vertices take part in a self-intersection."""
    n = len(pts)
    if n < 3: return set(own)
    bad = set()
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1: continue
            if seg_cross(a, b, pts[j], pts[(j + 1) % n]):
                bad |= {own[i], own[(i + 1) % n], own[j], own[(j + 1) % n]}
    return bad


# --------------------------------------------------------- glyph stages
def snap(rings, levels_x, levels_y):
    out = []
    for r in rings:
        nr = []
        for x, y in r:
            if (int(round(x)), int(round(y))) in _protect:
                nr.append((x, y))
                continue
            if levels_x:
                lx = min(levels_x, key=lambda l: abs(l - x))
                if abs(lx - x) <= SNAP: x = lx
            if levels_y:
                ly = min(levels_y, key=lambda l: abs(l - y))
                if abs(ly - y) <= SNAP: y = ly
            nr.append((x, y))
        out.append(clean(nr))
    return out


def filled_angle(a, v, b):
    """Angle on the filled (left-hand) side of the path a -> v -> b."""
    u, w = sub(v, a), sub(b, v)
    return math.degrees(math.pi - math.atan2(cross(u, w), dot(u, w)))


def clip_frame(rings, frame, src_rings, max_angle=85.0, margin=3):
    """An acute point (filled side under max_angle) that leaves the source
    glyph's bounding box is cut flat at the box edge. Right-angled points
    (diamond dots) and acute points inside the box (ム, Λ) stay."""
    x0, y0, x1, y1 = frame
    out = []
    for r in rings:
        n = len(r)
        if n < 3: out.append(r); continue
        new = []
        for k, v in enumerate(r):
            a, b = r[k - 1], r[(k + 1) % n]
            beyond = []
            if v[0] > x1 + margin: beyond.append((0, x1))
            if v[0] < x0 - margin: beyond.append((0, x0))
            if v[1] > y1 + margin: beyond.append((1, y1))
            if v[1] < y0 - margin: beyond.append((1, y0))
            if not beyond or filled_angle(a, v, b) >= max_angle or tuple(v) in _protect:
                new.append(v); continue
            ax, level = max(beyond, key=lambda t: abs(v[t[0]] - t[1]))
            def hit(p, q):
                if (p[ax] - level) * (q[ax] - level) > 0 or p[ax] == q[ax]: return None
                t = (level - p[ax]) / (q[ax] - p[ax])
                pt = [0, 0]; pt[ax] = level; pt[1 - ax] = p[1 - ax] + t * (q[1 - ax] - p[1 - ax])
                return tuple(int(round(c)) for c in pt)
            h1, h2 = hit(a, v), hit(v, b)
            if h1 and h2:
                new.extend([h1, h2])
            else:
                new.append(v)
        new = clean(new)
        if len(new) >= 3 and LinearRing(new).is_simple and LinearRing(new).is_ccw == LinearRing(r).is_ccw:
            out.append(new)
        else:
            out.append(r)
    return out


def pointed_counter_ends(rings, src_rings):
    """A narrow vertical counter whose end faces slanted outer edges (the waist
    of 女偏, where the strokes cross) ends in a point instead of a flat cap.
    Both sides of the point run parallel to those outer edges, shifted inward
    by the wall thickness, so the black band around the counter stays even."""
    out = [list(r) for r in rings]
    polys = [Polygon(r) if len(r) >= 3 else None for r in rings]
    for i, r0 in enumerate(rings):
        r = list(r0)
        if len(r) < 4 or LinearRing(r).is_ccw: continue  # counters run clockwise
        x0, y0, x1, y1 = polys[i].bounds
        w, h = x1 - x0, y1 - y0
        if not (w <= 100 and h >= 2.5 * w): continue
        holder = [j for j, q in enumerate(polys) if q is not None and j != i
                  and LinearRing(rings[j]).is_ccw and q.contains(polys[i])]
        if not holder: continue
        outer = rings[holder[0]]
        oedges = [(outer[k], outer[(k + 1) % len(outer)]) for k in range(len(outer))]
        cx = (x0 + x1) / 2
        sy0 = min(p[1] for p in src_rings[i]); sy1 = max(p[1] for p in src_rings[i])
        for end in ('bottom', 'top'):
            ye = y0 if end == 'bottom' else y1
            into = 1 if end == 'bottom' else -1  # direction from the end into the counter
            n = len(r)
            flat = [k for k in range(n) if r[k][1] == ye and r[(k + 1) % n][1] == ye
                    and {r[k][0], r[(k + 1) % n][0]} == {x0, x1}]
            if not flat: continue
            probe = ye + into * 30
            lefts = [p[0] for p, q in oedges if p[0] == q[0] and p[0] < x0 and min(p[1], q[1]) <= probe <= max(p[1], q[1])]
            rights = [p[0] for p, q in oedges if p[0] == q[0] and p[0] > x1 and min(p[1], q[1]) <= probe <= max(p[1], q[1])]
            if not lefts or not rights: continue
            tl, tr = x0 - max(lefts), min(rights) - x1
            def slanted(left):
                best = None
                for p, q in oedges:
                    dx, dy = q[0] - p[0], q[1] - p[1]
                    if dy == 0 or dx == 0 or abs(dx) > 2.5 * abs(dy): continue
                    mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
                    if (left and mx >= cx) or (not left and mx <= cx): continue
                    if abs(my - ye) > 2 * w + 60: continue
                    if (my - ye) * into > 30: continue  # must lie at or beyond the end
                    s = dx / dy
                    # going beyond the end, the edge moves toward the centre
                    beyond_dir = -into
                    toward = (s * beyond_dir > 0) if left else (s * beyond_dir < 0)
                    if not toward: continue
                    d = abs(my - ye)
                    if best is None or d < best[0]: best = (d, p, s)
                return best
            L, R = slanted(True), slanted(False)
            if not L or not R or abs(L[2] - R[2]) < 1e-6: continue
            cl = L[1][0] - L[2] * L[1][1] + tl
            cr = R[1][0] - R[2] * R[1][1] - tr
            ya = (cr - cl) / (L[2] - R[2]); xa = L[2] * ya + cl
            yl = (x0 - cl) / L[2]; yr = (x1 - cr) / R[2]
            ok = y0 <= yl <= y1 and y0 <= yr <= y1 and x0 < xa < x1
            ok = ok and ((ya < min(yl, yr) and ya >= sy0 - 30) if end == 'bottom' else (ya > max(yl, yr) and ya <= sy1 + 30))
            if not ok: continue
            k = flat[0]
            a, b = r[k], r[(k + 1) % n]
            ya_ = lambda x: round(yl if x == x0 else yr)
            seq = [(a[0], ya_(a[0])), (round(xa), round(ya)), (b[0], ya_(b[0]))]
            new = r[:k] + seq + r[k + 2:] if k + 1 < n else seq[1:] + r[1:k] + seq[:1]
            new = clean(new)
            if len(new) >= 3 and LinearRing(new).is_simple and not LinearRing(new).is_ccw:
                r = new
        out[i] = r
    return out, 0


def parallel_chamfers(rings, max_width=160):
    """A stroke whose outer side turns through a 45° edge (the foot of 勿's
    left stroke) gets the same 45° on its inner right-angled corner, offset by
    the stroke width, so the bend keeps an even thickness. Only outline
    contours; corners of enclosed counters stay square."""
    out = []
    for r in rings:
        n = len(r)
        if n < 5 or not LinearRing(r).is_ccw:
            out.append(r); continue
        new = list(r)
        changed = False
        for k in range(n):
            a, v, b = new[k - 1], new[k], new[(k + 1) % len(new)]
            if len(new) != n: break
            u1, u2 = sub(v, a), sub(b, v)
            if not (axis_of(u1) and axis_of(u2) and axis_of(u1) != axis_of(u2)): continue
            if cross(u1, u2) >= 0: continue  # inner (concave) corners only
            d = norm(add(norm(u1), norm(u2)))  # 45° direction of a chamfer here
            best = None
            for j in range(n):
                p, q = r[j], r[(j + 1) % n]
                e = sub(q, p)
                if math.hypot(*e) < 20 or not is45(e, 2.0): continue
                if abs(cross(norm(e), d)) > 0.05: continue  # must be parallel to the chamfer
                nrm = norm((e[1], -e[0]))  # outward normal of that edge
                dist = dot(sub(v, p), nrm)
                if not (-max_width <= dist <= -30): continue  # v lies inside, across the stroke
                t = dot(sub(v, p), norm(e)) / math.hypot(*e)
                if not (-0.5 <= t <= 1.5): continue
                if best is None or dist > best[0]: best = (dist, p, e, nrm)
            if not best: continue
            dist, p, e, nrm = best
            # width of the straight stroke beside the corner: the edge a-v or v-b
            # that is parallel to a wall at distance w; use the axis offset of the
            # 45° edge's ends from v's edges
            w = None
            for p2, q2 in zip(r, r[1:] + r[:1]):
                if p2 == v or q2 == v: continue
                if axis_of(sub(q2, p2)) == axis_of(u1) and axis_of(u1) == 'V' and p2[0] != v[0]:
                    if min(p2[1], q2[1]) <= v[1] <= max(p2[1], q2[1]) or abs(p2[1] - v[1]) < 150:
                        ww = abs(p2[0] - v[0])
                        if 30 <= ww <= max_width and (w is None or ww < w): w = ww
            if w is None: continue
            off = w * math.sqrt(0.5) * 2 ** 0.5  # chamfer sits w (measured along the axis) inside
            c0 = add(p, mul(nrm, -abs(dist) + (abs(dist) - w / math.sqrt(2))))
            x1 = intersect(c0, norm(e), a, norm(u1)); x2 = intersect(c0, norm(e), v, norm(u2))
            if not x1 or not x2: continue
            if dot(sub(x1, a), u1) < 0 or dot(sub(b, x2), u2) < 0: continue
            trial = new[:k] + [tuple(round(c) for c in x1), tuple(round(c) for c in x2)] + new[k + 1:]
            trial = clean(trial)
            if len(trial) >= 3 and LinearRing(trial).is_simple and LinearRing(trial).is_ccw:
                new = trial; changed = True
                break
        out.append(new)
    return out, 0


def merge_overlaps(rings):
    """Union of filled contours that share area (not nested)."""
    rings = [list(r) for r in rings]
    merged = 0
    # a filled contour lying wholly inside another filled one, with no counter
    # between them, is redundant (a part already included in a design)
    filled = [i for i, r in enumerate(rings) if len(r) >= 3 and LinearRing(r).is_ccw]
    holes = [Polygon(r) for r in rings if len(r) >= 3 and not LinearRing(r).is_ccw]
    drop = set()
    for x in filled:
        for y in filled:
            if x == y or y in drop: continue
            px, py = Polygon(rings[x]), Polygon(rings[y])
            if px.area > py.area and px.buffer(0.5).contains(py) and                     not any(px.contains(h) and h.buffer(0.5).contains(py) for h in holes):
                drop.add(y)
    if drop:
        rings = [r for i, r in enumerate(rings) if i not in drop]
        merged += len(drop)
    changed = True
    while changed:
        changed = False
        filled = [i for i, r in enumerate(rings) if len(r) >= 3 and LinearRing(r).is_ccw]
        for x in filled:
            for y in filled:
                if x >= y: continue
                px, py = Polygon(rings[x]), Polygon(rings[y])
                if not px.intersects(py) or px.contains(py) or py.contains(px): continue
                if px.intersection(py).area <= 1: continue
                u = make_valid(px.union(py))
                if u.geom_type != 'Polygon': continue
                outer = clean(list(u.exterior.coords)[:-1])
                if len(outer) < 3 or not LinearRing(outer).is_simple: continue
                if not LinearRing(outer).is_ccw: outer = outer[::-1]
                holes = []
                for h in u.interiors:
                    hh = clean(list(h.coords)[:-1])
                    if LinearRing(hh).is_ccw: hh = hh[::-1]
                    holes.append(hh)
                rings[x] = outer
                rings[y] = None
                rings = [r for r in rings if r is not None] + holes
                merged += 1; changed = True
                break
            if changed: break
    return rings, merged


def handakuten(contours):
    """Rings of a handakuten (outer circle and its counter) stay round.
    Returns {contour index: (centre, radius) or None for the counter}."""
    polys = [make_valid(Polygon(poly_of(c))) for c in contours]
    found = {}
    for i, p in enumerate(polys):
        if not LinearRing(poly_of(contours[i])).is_ccw or p.area <= 0: continue
        x0, y0, x1, y1 = p.bounds
        w, h = x1 - x0, y1 - y0
        if not (50 <= max(w, h) <= 230 and 0.85 <= w / max(h, 1) <= 1.18): continue
        if not 0.72 <= p.area / (w * h) <= 0.84: continue
        inner = [j for j, q in enumerate(polys) if j != i and q.area > 0 and p.contains(q)]
        if len(inner) != 1: continue
        q = polys[inner[0]]
        qx0, qy0, qx1, qy1 = q.bounds
        qw, qh = qx1 - qx0, qy1 - qy0
        if not (0.8 <= qw / max(qh, 1) <= 1.25 and 0.70 <= q.area / max(qw * qh, 1) <= 0.84): continue
        found[i] = (((x0 + x1) / 2, (y0 + y1) / 2), (w + h) / 4)
        found[inner[0]] = None
    return found


def fused_dots(rings):
    """Two counters stacked with a thin band between them whose facing ends
    carry 45° notches (舟): the band is a dot fused to the walls by ink. The
    counters become one rectangle and the dot a separate 45° diamond."""
    polys = [Polygon(r) if len(r) >= 3 else None for r in rings]
    counters = [i for i, r in enumerate(rings) if len(r) >= 3 and not LinearRing(r).is_ccw]
    out = list(rings); extra = []; used = set()
    for a in counters:
        for b in counters:
            if a == b or a in used or b in used: continue
            ua, la = polys[a].bounds, polys[b].bounds  # a above b
            if ua[1] <= la[3]: continue
            gap = ua[1] - la[3]
            if gap > 60: continue
            x0, x1 = max(ua[0], la[0]), min(ua[2], la[2])
            if x1 - x0 < 0.8 * max(ua[2] - ua[0], la[2] - la[0]): continue
            # notch apexes: a's lowest edge has a point above its bottom; b's top a point below
            ra, rb = rings[a], rings[b]
            top_apex = [p for p in ra if ua[1] < p[1] < ua[1] + 60 and x0 < p[0] < x1
                        and all(q[1] >= p[1] for q in ra if abs(q[0] - p[0]) < 1 and q != p) is not None]
            # the apex is the vertex above the bottom edge between two bottom vertices
            def apex(r, bottom, sign):
                n = len(r)
                for k in range(n):
                    p0, p1, p2 = r[k - 1], r[k], r[(k + 1) % n]
                    if p0[1] == bottom and p2[1] == bottom and (p1[1] - bottom) * sign > 0 and x0 < p1[0] < x1:
                        return p1
                return None
            pa = apex(ra, ua[1], 1)    # notch of the upper counter points up
            pb = apex(rb, la[3], -1)   # notch of the lower counter points down
            if not pa or not pb or abs(pa[0] - pb[0]) > 4: continue
            cx = (pa[0] + pb[0]) / 2; cy = (pa[1] + pb[1]) / 2
            h = (pa[1] - pb[1]) / 2
            h = min(h, cx - x0 - 8, x1 - cx - 8)
            if h < 10: continue
            merged = [(x0, la[1]), (x0, ua[3]), (x1, ua[3]), (x1, la[1])]  # clockwise counter
            if (ua[0], ua[2]) != (la[0], la[2]): continue
            dia = [(round(cx), round(cy - h)), (round(cx + h), round(cy)), (round(cx), round(cy + h)), (round(cx - h), round(cy))]
            out[a] = merged; out[b] = None; extra.append(dia)
            used |= {a, b}
    out = [r for r in out if r is not None] + extra
    return out, len(extra)


def x_at(p, q, y):
    return p[0] + (q[0] - p[0]) * (y - p[1]) / (q[1] - p[1])


def parallel_strokes(rings, src_lines=(), MIN_LEN=30, MAX_SLANT=40.0, JOIN=20.0, MIN_W=40, MAX_W=170,
                     MAX_MOVE=22, MIN_SLANT=3.0):
    """Both sides of a slanted stroke: one straight line each, parallel.
    Vertical edges drawn as vertical straight lines in the source (酉's legs)
    are never pulled into a slanted stroke."""
    edges = []
    fixed = set()  # vertices of source-vertical edges: never moved
    for i, r in enumerate(rings):
        for k, p in enumerate(r):
            q = r[(k + 1) % len(r)]
            if p[0] == q[0] and along_source(p, q, src_lines):
                fixed.update({(i, k), (i, (k + 1) % len(r))})
    for i, r in enumerate(rings):
        for k, p in enumerate(r):
            q = r[(k + 1) % len(r)]
            dx, dy = q[0] - p[0], q[1] - p[1]
            if dy == 0 or math.hypot(dx, dy) < MIN_LEN: continue
            if dx == 0 and along_source(p, q, src_lines): continue
            if tuple(p) in _protect or tuple(q) in _protect: continue
            sl = math.degrees(math.atan(dx / dy))
            if abs(sl) > MAX_SLANT: continue
            edges.append((i, k, p, q, sl, 1 if dy > 0 else -1))
    n = len(edges)
    parent = list(range(n))
    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a
    for a in range(n):
        for b in range(a + 1, n):
            ea, eb = edges[a], edges[b]
            if ea[5] != eb[5] or abs(ea[4] - eb[4]) > 25: continue
            if all(abs(x_at(ea[2], ea[3], pt[1]) - pt[0]) <= JOIN for pt in (eb[2], eb[3])) and \
               all(abs(x_at(eb[2], eb[3], pt[1]) - pt[0]) <= JOIN for pt in (ea[2], ea[3])):
                parent[find(a)] = find(b)
    groups = {}
    for a in range(n): groups.setdefault(find(a), []).append(edges[a])
    sides = [g for g in groups.values() if any(abs(e[4]) >= MIN_SLANT for e in g)]
    moves, used, strokes = {}, set(), 0
    for x in range(len(sides)):
        for y in range(x + 1, len(sides)):
            A, B = sides[x], sides[y]
            if x in used or y in used or A[0][5] == B[0][5]: continue
            ya = (min(min(e[2][1], e[3][1]) for e in A), max(max(e[2][1], e[3][1]) for e in A))
            yb = (min(min(e[2][1], e[3][1]) for e in B), max(max(e[2][1], e[3][1]) for e in B))
            lo, hi = max(ya[0], yb[0]), min(ya[1], yb[1])
            if hi - lo < MIN_LEN: continue
            mid = (lo + hi) / 2
            def side_x(G):
                e = min(G, key=lambda e: abs((e[2][1] + e[3][1]) / 2 - mid))
                return x_at(e[2], e[3], mid)
            if not MIN_W <= abs(side_x(A) - side_x(B)) <= MAX_W: continue
            rows, rhs = [], []
            for col, G in enumerate((A, B)):
                for e in G:
                    for pt in (e[2], e[3]):
                        rows.append([pt[1], 1 - col, col]); rhs.append(pt[0])
            s, ca, cb = np.linalg.lstsq(np.array(rows, float), np.array(rhs, float), rcond=None)[0]
            if abs(math.degrees(math.atan(s))) < MIN_SLANT: continue
            local, ok = {}, True
            for c, G in ((ca, A), (cb, B)):
                for e in G:
                    for idx in (e[1], (e[1] + 1) % len(rings[e[0]])):
                        pt = rings[e[0]][idx]
                        nx = round(s * pt[1] + c)
                        if abs(nx - pt[0]) > MAX_MOVE: ok = False
                        if nx != pt[0] and (e[0], idx) in fixed: ok = False
                        local[(e[0], idx)] = (nx, pt[1])
            if ok:
                moves.update(local); used.update((x, y)); strokes += 1
    if not moves: return rings, 0
    new = [[moves.get((i, k), p) for k, p in enumerate(r)] for i, r in enumerate(rings)]
    new = [clean(r) for r in new]
    if any(len(r) < 3 or not LinearRing(r).is_simple or LinearRing(r).is_ccw != LinearRing(o).is_ccw
           for r, o in zip(new, rings)):
        return rings, 0
    return new, strokes


def rings_valid(rings):
    polys = []
    for r in rings:
        if len(r) < 3 or not LinearRing(r).is_simple: return False
        polys.append(Polygon(r))
    for a in range(len(polys)):
        for b in range(a + 1, len(polys)):
            if polys[a].boundary.intersects(polys[b].boundary): return False
    return True


# ------------------------------------------------------------ worker side
_font = None
_components = []
_frame = None  # source frame of the glyph being converted (x0, y0, x1, y1)
_circles = []  # (centre, outer radius) of handakuten rings in the current glyph
_protect = set()  # points of round shapes the later stages must not move


def reference_components(font):
    """Hand-designed components carried into other glyphs: the left part of
    離 (离 body and its ×)."""
    from components import Component
    gs = font.getGlyphSet()
    pen = Segments(gs); gs[font.getBestCmap()[ord('離')]].draw(pen)
    src = [c for c in pen.contours if c]
    polys = [Polygon(poly_of(c)) for c in src]
    left = [i for i, q in enumerate(polys) if q.bounds[2] <= 390]
    body = max(left, key=lambda i: polys[i].area)
    bx0, by0, bx1, by1 = polys[body].bounds
    cross = max((i for i in left if i != body and polys[body].envelope.buffer(5).contains(polys[i])),
                key=lambda i: polys[i].area)
    design = DESIGNS['離']
    dpolys = [Polygon(r) for r in design]
    dleft = [i for i, q in enumerate(dpolys) if q.bounds[2] <= 390 and q.bounds[1] < 0]
    dbody = max(dleft, key=lambda i: dpolys[i].area)
    dcross = max((i for i, q in enumerate(dpolys) if i != dbody and q.bounds[0] > 140 and q.bounds[2] < 300
                  and q.bounds[1] > 340), key=lambda i: dpolys[i].area)
    helpers = {'poly_of': poly_of, 'axis_of': axis_of, 'sub': sub}
    comps = [Component('离', src[body], design[dbody], inner=[(src[cross], design[dcross])], helpers=helpers)]
    for entry in COMPONENTS:
        pen = Segments(gs); gs[font.getBestCmap()[ord(entry['glyph'])]].draw(pen)
        csrc = [c for c in pen.contours if c]
        cpolys = [make_valid(Polygon(poly_of(c))) for c in csrc]
        def best(ring):
            d = Polygon(ring)
            return max(range(len(csrc)), key=lambda i: cpolys[i].intersection(d).area / cpolys[i].union(d).area)
        b = best(entry['body'])
        inner = [(csrc[best(r)], r) for r in entry.get('inner', [])]
        comps.append(Component(entry['name'], csrc[b], entry['body'], inner=inner, helpers=helpers,
                               side=entry.get('side'), match=entry.get('match', 0.80)))
    return comps


def _init():
    global _font, _components
    _font = TTFont(SOURCE)
    _components = reference_components(_font)


def repair_diagonal_stairs(rings, src_lines):
    """Join short orthogonal steps interrupting two aligned 45-degree edges."""
    updated = []
    changed = 0
    for ring in rings:
        points = list(ring)
        if len(points) < 5:
            updated.append(points)
            continue
        for reverse in (False, True):
            if reverse:
                points.reverse()
            for i in range(len(points)):
                cycle = points[i:] + points[:i]
                a,b,c,d,e = cycle[:5]
                first=(b[0]-a[0],b[1]-a[1]); last=(e[0]-d[0],e[1]-d[1])
                if not (min(abs(first[0]),abs(first[1]),abs(last[0]),abs(last[1])) >= 12
                        and abs(abs(first[0])-abs(first[1])) <= 3
                        and abs(abs(last[0])-abs(last[1])) <= 3
                        and first[0]*last[0] > 0 and first[1]*last[1] > 0
                        and b[0] == c[0] and c[1] == d[1]
                        and 3 <= abs(c[1]-b[1]) <= 35 and 3 <= abs(d[0]-c[0]) <= 35):
                    continue
                dx,dy=e[0]-a[0],e[1]-a[1]
                if abs(abs(dx)-abs(dy)) > 4:
                    continue
                end=(e[0],a[1]+(abs(dx) if dy>0 else -abs(dx)))
                candidate=[a,end]+cycle[5:]
                if len(candidate)>=3 and LinearRing(candidate).is_simple:
                    points=candidate;changed+=1;break
            if reverse:
                points.reverse()
        updated.append(points)
    return updated, changed


def repair_slanted_needle(rings, src_lines):
    """Replace a narrow vertical spike using a nearby source slanted edge."""
    updated=[]
    changed=0
    for ring in rings:
        points=list(ring)
        if len(points) < 6:
            updated.append(points)
            continue
        for reverse in (False,True):
            if reverse: points.reverse()
            for i in range(len(points)):
                cycle=points[i:]+points[:i]
                prev,a,b,c,d,next_point=cycle[:6]
                if not (a[1]==b[1] and b[0]==c[0] and c[1]==d[1]
                        and 8<=b[0]-a[0]<=25 and 100<=b[1]-c[1]<=220
                        and 70<=d[0]-c[0]<=180 and abs(prev[0]-a[0])<=12
                        and a[1]-prev[1]>=200 and next_point[0]==d[0] and next_point[1]>d[1]):
                    continue
                matches=[]
                for p,q in src_lines:
                    dx,dy=q[0]-p[0],q[1]-p[1]
                    if abs(dy)<180 or not .15<=abs(dx/dy)<=.40 or dx*dy>=0:
                        continue
                    if not min(p[1],q[1])<=a[1]<=max(p[1],q[1]):
                        continue
                    outer=p[0]+(a[1]-p[1])*dx/dy
                    if not 60<=outer-a[0]<=140:
                        continue
                    x=round(a[0]+(c[1]-a[1])*dx/dy)
                    if c[0]+8<=x<=d[0]-35:
                        matches.append(x)
                if len(matches)==1:
                    candidate=[prev,a,(matches[0],c[1])]+cycle[4:]
                    if len(candidate)>=3 and LinearRing(candidate).is_simple:
                        points=candidate;changed+=1;break
            if reverse:points.reverse()
        updated.append(points)
    return updated,changed


def repair_shoulder(rings, src_lines):
    """Recover a rectangular projection above a 45-degree shoulder."""
    updated = []
    changes = 0
    for ring in rings:
        result = list(ring)
        for swap in (False, True):
            for sx in (-1, 1):
                for sy in (-1, 1):
                    def transform(p):
                        x, y = (p[1], p[0]) if swap else p
                        return (sx*x, sy*y)
                    def restore(p):
                        x, y = sx*p[0], sy*p[1]
                        return (y, x) if swap else (x, y)
                    points = [transform(p) for p in result]
                    lines = [(transform(a), transform(b)) for a,b in src_lines]
                    for i in range(len(points)):
                        a,b,c,d,e,f = [points[(i+k)%len(points)] for k in range(6)]
                        if not (a[0] < c[0] < b[0] == e[0] == f[0]
                                and a[1] < b[1] == c[1] < d[1] == e[1] < f[1]
                                and 5 <= b[0]-c[0] <= 30 and 5 <= d[0]-c[0] <= 20
                                and 8 <= d[1]-c[1] <= 35 and 30 <= c[0]-a[0] <= 130
                                and abs((b[0]-a[0])-(b[1]-a[1])) <= 15):
                            continue
                        if not any(p[0] == q[0] == c[0] and abs(q[1]-p[1]) >= 30
                                   and min(abs(p[1]-f[1]),abs(q[1]-f[1])) <= 40 for p,q in lines):
                            continue
                        corner=(c[0],a[1]+c[0]-a[0])
                        if not a[1] < corner[1] < e[1]:
                            continue
                        cycle=points[i:]+points[:i]
                        candidate=[a,corner,(c[0],e[1]),e]+cycle[5:]
                        if LinearRing(candidate).is_simple:
                            result=[restore(p) for p in candidate]
                            changes += 1
                            break
        updated.append(result)
    return updated, changes


def convert_glyph(name):
    gs = _font.getGlyphSet()
    pen = Segments(gs)
    gs[name].draw(pen)
    contours = [clean_source(c) for c in pen.contours if c]
    contours = [c for c in contours if c and abs(Polygon(poly_of(c)).area) >= 20]
    raw_contours = pen.contours
    log = Counter()
    rings, src_rings = [], []
    levels_x, levels_y = set(), set()
    allpts = []
    for c in contours:
        for s in c:
            if s[0] == 'L':
                v = sub(s[2], s[1])
                if math.hypot(*v) >= 6:
                    if axis_of(v, 0.5) == 'H': levels_y.add(s[1][1])
                    if axis_of(v, 0.5) == 'V': levels_x.add(s[1][0])
    global _frame
    fp = [p for c in contours for p in poly_of(c)]
    _frame = (min(p[0] for p in fp), min(p[1] for p in fp), max(p[0] for p in fp), max(p[1] for p in fp)) if fp else None
    global _circles
    _protect.clear()
    round_idx = handakuten(contours)
    _circles = [round_idx[i] for i in round_idx if round_idx[i] is not None]
    results, forces = [], [set() for _ in contours]
    for i, c in enumerate(contours):
        sp = poly_of(c)
        allpts.extend(sp)
        if i in round_idx:
            dense = clean([c[0][1]] + [p for sg in c for p, _ in sample(sg, 16)])
            _protect.update(dense)
            results.append((dense, ['circle'], 'circle', {}))
        else:
            results.append(convert_contour(c, None))
        src_rings.append(sp)
    # contours that run into each other: the runs responsible switch to chords
    for attempt in range(4):
        polys = [Polygon(r[0]) if len(r[0]) >= 3 else None for r in results]
        redo = set()
        for a in range(len(polys)):
            for b in range(len(polys)):
                if a == b or polys[a] is None or polys[b] is None: continue
                pa, pb = polys[a], polys[b]
                if pa.contains(pb) or pb.contains(pa) or not pa.intersects(pb): continue
                if pa.intersection(pb).area <= 1: continue
                if results[a][2] == 'dot-fit' and -1 not in forces[a]:
                    forces[a].add(-1); redo.add(a); continue  # diamond too big here
                inside = [p for p in results[a][0] if pb.buffer(-0.5).contains(Point(p))]
                runs = {results[a][3][p] for p in inside if p in results[a][3]}
                if runs - forces[a]:
                    forces[a] |= runs; redo.add(a)
        if not redo: break
        for a in redo:
            results[a] = convert_contour(contours[a], None, frozenset(forces[a]))
            log['overlap-fix'] += 1
    for pts, classes, mode, owners in results:
        log.update(classes)
        log['mode:' + mode] += 1
        rings.append(pts)
    if not rings:
        return name, [], dict(log)
    xs = [p[0] for p in allpts]; ys = [p[1] for p in allpts]
    frame = (round(min(xs)), round(min(ys)), round(max(xs)), round(max(ys)))
    lx, ly = sorted(levels_x), sorted(levels_y)
    src_lines = [(s[1], s[2]) for c in contours for s in c if s[0] == 'L' and math.dist(s[1], s[2]) >= 6]
    state = overlap_state(rings)
    log['conversion-' + state] += 1 if state != 'ok' else 0
    # each later stage is kept only if it does not make the glyph worse
    stages = [
        ('snap', lambda r: (snap(r, lx, ly), 0)),
        ('axis', lambda r: (axis_align(r, lx, ly, src_lines), 0)),
        ('frame', lambda r: (clip_frame(r, frame, src_rings), 0)),
        ('parallel', lambda r: parallel_strokes(r, src_lines)),
        ('pointed', lambda r: pointed_counter_ends(r, src_rings)),
        ('axis2', lambda r: (axis_align(r, lx, ly, src_lines), 0)),
        ('shoulder', lambda r: repair_shoulder(r, src_lines)),
        ('diagonal-stairs', lambda r: repair_diagonal_stairs(r, src_lines)),
        ('slanted-needle', lambda r: repair_slanted_needle(r, src_lines)),
        ('local-geometry', lambda r: repair_local_geometry(r, src_lines)),
    ]
    rank = {'ok': 0, 'touch': 1, 'overlap': 2, 'invalid': 3}
    for tag, fn in stages:
        new, count = fn(rings)
        ns = overlap_state(new)
        if rank[ns] > rank[state]:
            log['reverted-' + tag] += 1
            continue
        rings, state = new, ns
        if tag == 'parallel' and count: log['parallel-stroke'] += count
        if tag == 'shoulder' and count: log['rectangular-shoulder'] += count
        if tag in ('diagonal-stairs', 'slanted-needle', 'local-geometry') and count: log[tag] += count
    new, counts = repair_shapes(rings, src_rings, contours)
    ns = overlap_state(new)
    if rank[ns] <= rank[state]:
        rings, state = new, ns
        for key, value in counts.items(): log[key] += value
    new, count = repair_diagonal_transitions(rings, contours)
    ns = overlap_state(new)
    if rank[ns] <= rank[state]:
        rings, state = new, ns
        if count: log['diagonal-transition'] += count
    new, count = repair_source_chamfers(rings, src_rings, contours)
    ns = overlap_state(new)
    if rank[ns] <= rank[state]:
        rings, state = new, ns
        if count: log['source-chamfer'] += count
    new, count = repair_top_stems(rings, contours)
    ns = overlap_state(new)
    if rank[ns] <= rank[state]:
        rings, state = new, ns
        if count: log['slanted-top-stem'] += count
    new, count = repair_collapsed_parallel_edges(rings, contours)
    ns = overlap_state(new)
    if rank[ns] <= rank[state]:
        rings, state = new, ns
        if count: log['collapsed-parallel-edge'] += count
    new, count = repair_circumflex(rings, contours)
    ns = overlap_state(new)
    if rank[ns] <= rank[state]:
        rings, state = new, ns
        if count: log['circumflex'] += count
    new, count = repair_dashed_corners(rings, contours)
    ns = overlap_state(new)
    if rank[ns] <= rank[state]:
        rings, state = new, ns
        if count: log['dashed-corner'] += count
    new, counts = repair_punctuation(rings, raw_contours)
    ns = overlap_state(new)
    if rank[ns] <= rank[state]:
        rings, state = new, ns
        for key, value in counts.items(): log[key] += value
    for comp in _components:
        new, n = comp.apply(contours, rings)
        if n:
            ns = overlap_state(new)
            if rank[ns] <= rank[state]:
                rings, state = new, ns
                log['component-' + comp.name] += n
            else:
                log['reverted-component-' + comp.name] += 1
    # filled contours that overlap (strokes fused by ink, 反) become one
    new, n = merge_overlaps(rings)
    if n:
        ns = overlap_state(new)
        if rank[ns] <= rank[state]:
            rings, state = new, ns; log['merged'] += n
    # fused dots last: they change the number of contours
    new, n = fused_dots(rings)
    if n:
        ns = overlap_state(new)
        if rank[ns] <= rank[state]:
            rings, state = new, ns; log['fused-dot'] += n
        else:
            log['reverted-fused-dot'] += 1
    if state in ('overlap', 'invalid', 'touch'):
        new = resolve_union(rings)
        if new:
            ns = overlap_state(new)
            if rank[ns] < rank[state]:
                rings, state = new, ns
                log['resolved'] += 1
    rings = normalise_orientation(rings)
    if state != 'ok':
        log['glyph-' + state] += 1
    return name, rings, dict(log)


def resolve_union(rings):
    """The filled region by non-zero filling (contours from the largest down:
    filled ones add, counters subtract), written back as simple contours.
    Contours that overlap, touch or cross themselves become one."""
    items = []
    for r in rings:
        if len(r) < 3:
            continue
        g = make_valid(Polygon(r))
        if g.is_empty:
            continue
        items.append((g.area, LinearRing(r).is_ccw, g))
    items.sort(key=lambda t: -t[0])
    region = None
    for _, filled, g in items:
        if region is None:
            region = g if filled else None
            continue
        region = region.union(g) if filled else region.difference(g)
    if region is None or region.is_empty:
        return None
    region = make_valid(region)
    polys = [region] if region.geom_type == 'Polygon' else \
        [g for g in getattr(region, 'geoms', []) if g.geom_type == 'Polygon']
    out = []
    for pg in polys:
        if pg.area < 5:
            continue
        ext = clean(list(pg.exterior.coords)[:-1])
        if len(ext) >= 3:
            out.append(ext if LinearRing(ext).is_ccw else ext[::-1])
        for h in pg.interiors:
            hh = clean(list(h.coords)[:-1])
            if len(hh) >= 3:
                out.append(hh[::-1] if LinearRing(hh).is_ccw else hh)
    return out or None


def normalise_orientation(rings):
    """Filled contours anticlockwise, counters clockwise, from nesting depth."""
    polys = [Polygon(r) if len(r) >= 3 else None for r in rings]
    out = []
    for i, r in enumerate(rings):
        if polys[i] is None: out.append(r); continue
        rp = polys[i].representative_point()
        depth = sum(1 for j, q in enumerate(polys) if j != i and q is not None
                    and q.area > polys[i].area and q.contains(rp))
        want_ccw = depth % 2 == 0
        out.append(r if LinearRing(r).is_ccw == want_ccw else r[::-1])
    return out


def overlap_state(rings):
    """'ok', 'touch' (contours meet at points/edges), 'overlap' (shared area)
    or 'invalid' (a contour crosses itself)."""
    polys = []
    for r in rings:
        if len(r) < 3 or not LinearRing(r).is_simple: return 'invalid'
        polys.append(Polygon(r))
    state = 'ok'
    for a in range(len(polys)):
        for b in range(a + 1, len(polys)):
            pa, pb = polys[a], polys[b]
            if not pa.boundary.intersects(pb.boundary): continue
            inter = pa.intersection(pb).area
            # nested contours (counter inside outline) share area legitimately
            if inter > 1 and not (pa.contains(pb) or pb.contains(pa)):
                return 'overlap'
            state = 'touch'
    return state


def along_source(p, q, src_lines):
    """True when edge p-q lies on a straight source line (same angle)."""
    a = angle(sub(q, p))
    for s, e in src_lines:
        w = sub(e, s)
        if abs(wrap(2 * (angle(w) - a)) / 2) > 0.8: continue
        n = norm((-w[1], w[0]))
        if abs(dot(sub(p, s), n)) <= 3 and abs(dot(sub(q, s), n)) <= 3:
            return True
    return False


def axis_align(rings, levels_x, levels_y, src_lines=(), max_deg=3.0):
    """Edges within max_deg of horizontal/vertical become exactly so, unless
    the source draws that slight slant as a straight line (小's strokes)."""
    out = []
    tan = math.tan(math.radians(max_deg))
    for r in rings:
        pts = [list(p) for p in r]
        n = len(pts)
        for _ in range(2):
            for i in range(n):
                p, q = pts[i], pts[(i + 1) % n]
                if tuple(p) in _protect or tuple(q) in _protect:
                    continue
                dx, dy = q[0] - p[0], q[1] - p[1]
                if (dy and abs(dy) <= tan * abs(dx) or dx and abs(dx) <= tan * abs(dy)) and                         along_source(tuple(p), tuple(q), src_lines):
                    continue
                if dy and abs(dy) <= tan * abs(dx) and abs(dx) >= 8:
                    cands = [l for l in levels_y if min(p[1], q[1]) <= l <= max(p[1], q[1])]
                    y = cands[0] if cands else round((p[1] + q[1]) / 2)
                    p[1] = q[1] = y
                elif dx and abs(dx) <= tan * abs(dy) and abs(dy) >= 8:
                    cands = [l for l in levels_x if min(p[0], q[0]) <= l <= max(p[0], q[0])]
                    x = cands[0] if cands else round((p[0] + q[0]) / 2)
                    p[0] = q[0] = x
        new = clean([tuple(p) for p in pts])
        if len(new) >= 3 and LinearRing(new).is_simple and LinearRing(new).is_ccw == LinearRing(r).is_ccw:
            out.append(new)
        else:
            out.append(r)
    return out


# ---------------------------------------------------------- report checks
def unsupported_diagonals(rings, src_lines):
    """Slanted edges (not H, V or 45°) at least 15 units long with no straight
    source line within 6 units of their midpoint: diagonals made up by the
    conversion."""
    return unsupported_edges(((p, q) for r in rings
                              for p, q in zip(r, r[1:] + r[:1])), src_lines)


def unsupported_edges(edges, src_lines):
    """Count unsupported straight edges, never sampled pieces of curves."""
    n = 0
    for p, q in edges:
        v = sub(q, p)
        if math.hypot(*v) < 15 or axis_of(v, 1.0) or is45(v, 2.0): continue
        mid = mul(add(p, q), 0.5)
        ok = False
        for (s, e) in src_lines:
            w = sub(e, s); L = math.hypot(*w)
            t = max(0, min(1, dot(sub(mid, s), w) / (L * L)))
            if math.dist(mid, add(s, mul(w, t))) <= 6:
                ok = True; break
        if not ok: n += 1
    return n


def main():
    args = dict(a[2:].split('=', 1) if '=' in a else (a[2:], True) for a in sys.argv[1:] if a.startswith('--'))
    only = args.get('only')
    out = Path(args.get('out', HERE / ('candidate-only.ttf' if only else 'candidate.ttf')))
    jobs = int(args.get('jobs', max(1, (os.cpu_count() or 2) - 1)))
    t0 = time.time()
    font = TTFont(SOURCE)
    glyf = font['glyf']
    cmap = font.getBestCmap()
    # U+301C is missing upstream.  It needs its own curved glyph because the
    # standalone fullwidth tilde intentionally keeps the angular treatment.
    wave_specs = []
    if 0x301C not in cmap and 0xFF5E in cmap:
        tilde_name = cmap[0xFF5E]
        vertical_lookups = {i for record in font['GSUB'].table.FeatureList.FeatureRecord
                            if record.FeatureTag in ('vert', 'vrt2')
                            for i in record.Feature.LookupListIndex}
        vertical_maps = []
        for index in vertical_lookups:
            lookup = font['GSUB'].table.LookupList.Lookup[index]
            for subtable in lookup.SubTable:
                mapping = getattr(subtable, 'mapping', None)
                if mapping and tilde_name in mapping:
                    vertical_maps.append(mapping)
        vertical_sources = {mapping[tilde_name] for mapping in vertical_maps}
        if len(vertical_sources) != 1:
            raise ValueError('Cannot determine a unique vertical wave source')
        wave_specs = [('uni301C', tilde_name, False),
                      ('uni301C.vert', next(iter(vertical_sources)), True)]
        if any(name in glyf for name, _, _ in wave_specs):
            raise ValueError('Wave dash glyph name already exists')
        original_order = list(font.getGlyphOrder())
        for name, source_name, _ in wave_specs:
            glyf[name] = copy.deepcopy(glyf[source_name])
            for table in ('hmtx', 'vmtx'):
                font[table][name] = font[table][source_name]
        font.setGlyphOrder(original_order + [name for name, _, _ in wave_specs])
        for table in font['cmap'].tables:
            if table.isUnicode() and table.format in (4, 12):
                table.cmap[0x301C] = wave_specs[0][0]
        for mapping in vertical_maps:
            mapping[wave_specs[0][0]] = wave_specs[1][0]
        cmap = font.getBestCmap()
    reverse = {}
    for code, n in cmap.items(): reverse.setdefault(n, code)
    added_names = {name for name, _, _ in wave_specs}
    names = [n for n in font.getGlyphOrder() if n not in added_names
             and not glyf[n].isComposite() and glyf[n].numberOfContours > 0]
    if only:
        wanted = {cmap[ord(c)] for c in only if ord(c) in cmap}
        wanted.update(source_name for _, source_name, _ in wave_specs)
        names = [n for n in names if n in wanted]
    designed = {cmap[ord(c)]: c for c in DESIGNS}
    names_auto = [n for n in names if n not in designed]
    results = {}
    if jobs > 1 and len(names_auto) > 50:
        with Pool(jobs, initializer=_init) as pool:
            for name, rings, log in pool.imap_unordered(convert_glyph, names_auto, chunksize=64):
                results[name] = (rings, log)
    else:
        _init()
        for n in names_auto:
            name, rings, log = convert_glyph(n)
            results[name] = (rings, log)
    # source vertical metrics reference
    src_vm = {}
    if 'vmtx' in font:
        for n in font.getGlyphOrder():
            g = glyf[n]
            if g.numberOfContours:
                g.recalcBounds(glyf); src_vm[n] = font['vmtx'][n][1] + g.yMax
    gs = font.getGlyphSet()
    # Keep a separate, unmodified source: some destination glyphs have already
    # been replaced by the time later glyphs are installed.
    source_font = TTFont(SOURCE)
    source_glyphs = source_font.getGlyphSet()
    curved_marks = CurvedMarks(source_font, Segments, clean_source)
    symbols = SymbolCurves(source_font, Segments, clean_source)
    source_cmap = source_font.getBestCmap()
    standalone_tildes = {source_cmap[c] for c in (0x007E, 0xFF5E) if c in source_cmap}
    state_rank = {'ok': 0, 'touch': 1, 'overlap': 2, 'invalid': 3}

    def install(name, rings, preserve_curves=True, source_name=None, wave_vertical=None):
        replacements = {}
        if preserve_curves and name not in standalone_tildes:
            source_pen = Segments(source_glyphs)
            source_glyphs[source_name or name].draw(source_pen)
            contours = [clean_source(c) for c in source_pen.contours if c]
            if wave_vertical is not None:
                if len(contours) != 1 or len(rings) != 1:
                    raise ValueError('Expected a single wave contour')
                preserved = wave_contour(contours[0], rings[0], vertical=wave_vertical)
                if preserved is None:
                    raise ValueError('Unable to restore a valid wave contour')
                replacements = {0: preserved}
            else:
                replacements = curved_marks.replacements(contours, rings)
                for i, segments in symbols.replacements(contours, rings).items():
                    replacements.setdefault(i, segments)
            trial = [sample_curved_mark(replacements[i]) if i in replacements else r
                     for i, r in enumerate(rings)]
            if state_rank[overlap_state(trial)] > state_rank[overlap_state(rings)]:
                replacements = {}

        def write_glyph(curves):
            pen = TTGlyphPen(gs)
            for i, r in enumerate(rings):
                if i in curves:
                    segments = curves[i]
                    pen.moveTo(segments[0][1])
                    for segment in segments:
                        if segment[0] == 'Q': pen.qCurveTo(segment[2], segment[3])
                        else: pen.lineTo(segment[-1])
                else:
                    pen.moveTo(r[0])
                    for point in r[1:]: pen.lineTo(point)
                pen.closePath()
            g = pen.glyph(); g.recalcBounds(glyf); glyf[name] = g

        write_glyph(replacements)
        if replacements:
            # Validate the actual rounded TrueType control points, not only the
            # floating-point trial used by the matcher.
            actual_pen = Segments(gs)
            gs[name].draw(actual_pen)
            actual = [poly_of(c) for c in actual_pen.contours if c]
            if state_rank[overlap_state(actual)] <= state_rank[overlap_state(rings)]:
                return actual, len(replacements)
            write_glyph({})
        return rings, 0

    for name, (rings, log) in results.items():
        if rings:
            actual, count = install(name, rings)
            if count:
                log['preserved-curved-mark'] = count
                results[name] = (actual, log)
    for wave_name, source_name, vertical in wave_specs:
        rings, _ = results[source_name]
        actual, count = install(wave_name, rings, source_name=source_name,
                                wave_vertical=vertical)
        if count != 1:
            raise ValueError('Wave curve failed topology validation')
        results[wave_name] = (actual, {'preserved-curved-mark': count,
                                      'added-wave-dash': 1})
    for name, ch in designed.items():
        if name not in names: continue
        contours = DESIGNS[ch]
        polys = [Polygon(c) for c in contours]
        fixed = []
        for i, c in enumerate(contours):
            depth = sum(1 for j, p in enumerate(polys) if j != i and p.contains(polys[i]))
            if LinearRing(c).is_ccw != (depth % 2 == 0): c = c[::-1]
            fixed.append(c)
        install(name, fixed, preserve_curves=False)
        results[name] = (fixed, {'designed': 1})
    # metrics
    for n in font.getGlyphOrder():
        g = glyf[n]
        if not g.numberOfContours: continue
        g.recalcBounds(glyf)
        adv, lsb = font['hmtx'][n]
        font['hmtx'][n] = (adv, g.xMin)
        if n in src_vm:
            vadv, tsb = font['vmtx'][n]
            font['vmtx'][n] = (vadv, src_vm[n] - g.yMax)
    replacements = {1: 'WD-XL Gripfont JP S', 2: 'Regular',
                    3: 'WD-XL Gripfont JP S Regular 0.1',
                    4: 'WD-XL Gripfont JP S', 6: 'WD-XLGripfontJPS-Regular',
                    16: 'WD-XL Gripfont JP S', 17: 'Regular'}
    for record in font['name'].names:
        if record.nameID in replacements:
            record.string = replacements[record.nameID].encode(record.getEncoding(), errors='replace')
    for lang_id, family in ((0x411, 'WD-XL 摩油字'), (0x404, 'WD-XL 摩油字'), (0xC04, 'WD-XL 摩油字'), (0x804, 'WD-XL 摩油字')):
        for name_id, value in {1: family+' JP S', 4: family+' JP S', 16: family+' JP S'}.items():
            font['name'].setName(value, name_id, 3, 1, lang_id)
    font.save(out)
    # ------------------------------------------------ validation report
    src = TTFont(SOURCE); new = TTFont(out)
    rep = {'glyphs_converted': len(results), 'seconds': round(time.time() - t0, 1)}
    rep['cmap_identical'] = new.getBestCmap() == src.getBestCmap()
    expected_cmap = dict(src.getBestCmap())
    if wave_specs:
        expected_cmap[0x301C] = wave_specs[0][0]
    rep['cmap_matches_expected'] = new.getBestCmap() == expected_cmap
    rep['glyph_order_identical'] = new.getGlyphOrder() == src.getGlyphOrder()
    rep['glyph_order_matches_expected'] = new.getGlyphOrder() == (
        src.getGlyphOrder() + [name for name, _, _ in wave_specs])
    rep['advances_identical'] = all(new['hmtx'][n][0] == src['hmtx'][n][0] for n in src.getGlyphOrder()) and \
        all(new['vmtx'][n][0] == src['vmtx'][n][0] for n in src.getGlyphOrder())
    rep['name_matches_project'] = new['name'].getDebugName(1) == 'WD-XL Gripfont JP S'
    rep['family_name'] = new['name'].getDebugName(1)
    rep['gsub_gpos_identical'] = all(new[t].compile(new) == src[t].compile(src) for t in ('GSUB', 'GPOS'))
    expected_gsub = copy.deepcopy(new['GSUB'])
    if wave_specs:
        for lookup in expected_gsub.table.LookupList.Lookup:
            for subtable in lookup.SubTable:
                mapping = getattr(subtable, 'mapping', None)
                if mapping and mapping.get(wave_specs[0][0]) == wave_specs[1][0]:
                    del mapping[wave_specs[0][0]]
    rep['gsub_gpos_matches_expected'] = (
        expected_gsub.compile(new) == src['GSUB'].compile(src)
        and new['GPOS'].compile(new) == src['GPOS'].compile(src))
    curves = sum(1 for n in names + [name for name, _, _ in wave_specs]
                 if any(not (f & 1) for f in new['glyf'][n].flags))
    rep['glyphs_with_curves'] = curves
    totals = Counter()
    per = {}
    invalid, overlap, touch, unsupported = [], [], [], Counter()
    sgs = src.getGlyphSet()
    ngs = new.getGlyphSet()
    wave_sources = {name: source_name for name, source_name, _ in wave_specs}
    for name, (rings, log) in results.items():
        totals.update(log)
        output_segments = None
        if log.get('preserved-curved-mark'):
            output_pen = Segments(ngs)
            ngs[name].draw(output_pen)
            output_segments = output_pen.contours
            rings = [poly_of(c) for c in output_segments if c]
        st = overlap_state(rings)
        {'invalid': invalid, 'overlap': overlap, 'touch': touch}.get(st, []).append(name)
        source_name = wave_sources.get(name, name)
        pen = Segments(sgs); sgs[source_name].draw(pen)
        src_lines = [(s[1], s[2]) for c in pen.contours for s in c if s[0] == 'L' and math.dist(s[1], s[2]) >= 4]
        if output_segments is not None:
            u = unsupported_edges(((s[1], s[-1]) for c in output_segments
                                   for s in c if s[0] == 'L'), src_lines)
        else:
            u = unsupported_diagonals(rings, src_lines)
        if u: unsupported[name] = u
        per[name] = {'char': chr(reverse[name]) if name in reverse else None, **log,
                     'unsupported_diagonals': u}
    rep['classes'] = dict(totals.most_common())
    rep['self_intersecting_glyphs'] = len(invalid)
    rep['overlapping_contour_glyphs'] = len(overlap)
    rep['touching_contour_glyphs'] = len(touch)
    rep['glyphs_with_unsupported_diagonals'] = len(unsupported)
    rep['unsupported_diagonal_edges'] = sum(unsupported.values())
    fails = [n for n, (r, l) in results.items() if l.get('failed') or l.get('mode:polyline')]
    rep['failed_contour_glyphs'] = len(fails)
    def chars(ns): return ''.join(chr(reverse[n]) for n in ns if n in reverse)
    rep['examples'] = {
        'self_intersecting': chars(invalid[:200]),
        'overlapping': chars(overlap[:200]),
        'touching': chars(touch[:100]),
        'failed': chars(fails[:200]),
        'unsupported_top': chars([n for n, _ in unsupported.most_common(200)]),
        'unclassified_curve_only': chars([n for n, (r, l) in results.items() if l.get('unclassified-rect')][:200]),
    }
    tag = args.get('report-tag', 'only' if only else 'full')
    (HERE / f'report-{tag}.json').write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding='utf-8')
    (HERE / f'glyph-log-{tag}.json').write_text(json.dumps(per, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(rep, ensure_ascii=True, indent=1))


if __name__ == '__main__':
    main()
