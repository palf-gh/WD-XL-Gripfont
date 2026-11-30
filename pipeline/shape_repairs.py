"""Geometric repairs shared by every glyph; no character-specific conditions.

Each rule looks only at the converted polygon and the source outline, and is
applied only when the source actually shows the shape being restored.
"""
import math

from shapely.geometry import LinearRing, Point, Polygon
from shapely.ops import unary_union
from shapely.validation import make_valid


def _sub(a, b): return (a[0] - b[0], a[1] - b[1])
def _add(a, b): return (a[0] + b[0], a[1] + b[1])
def _mul(a, k): return (a[0] * k, a[1] * k)
def _cross(a, b): return a[0] * b[1] - a[1] * b[0]
def _dot(a, b): return a[0] * b[0] + a[1] * b[1]
def _len(a): return math.hypot(*a)


def _axis(v):
    if abs(v[1]) <= 0.5 and abs(v[0]) > 0.5: return 'H'
    if abs(v[0]) <= 0.5 and abs(v[1]) > 0.5: return 'V'
    return None


def _unit(v):
    l = _len(v)
    return (v[0] / l, v[1] / l) if l else (0.0, 0.0)


def _clean(points):
    pts = [tuple(int(round(v)) for v in p) for p in points]
    pts = [p for i, p in enumerate(pts) if p != pts[i - 1]]
    changed = True
    while changed and len(pts) > 3:
        changed = False
        for i in range(len(pts)):
            a, p, b = pts[i - 1], pts[i], pts[(i + 1) % len(pts)]
            if _cross(_sub(p, a), _sub(b, p)) == 0 and _dot(_sub(p, a), _sub(b, p)) >= 0:
                del pts[i]; changed = True; break
            if a == b:
                del pts[i]; changed = True; break
    return pts


def filled_region(src_rings):
    """The glyph's filled area from its contour nesting (outers add, counters
    subtract)."""
    polys = []
    for r in src_rings:
        if len(r) < 3: continue
        try:
            polys.append(make_valid(Polygon(r)))
        except Exception:
            continue
    if not polys: return None
    filled = None
    for i, p in enumerate(polys):
        if not p.area: continue
        rp = p.representative_point()
        depth = sum(1 for j, q in enumerate(polys) if j != i and q.area > p.area and q.contains(rp))
        if depth % 2 == 0:
            filled = p if filled is None else unary_union([filled, p])
        elif filled is not None:
            filled = filled.difference(p)
    return filled


def big_arc_points(src_segs, min_turn=50.0, min_chord=25.0):
    """Points of the source's large arcs: quadratic turns of at least min_turn
    degrees over a chord of at least min_chord units. A vertex one of these
    touches is a rounded turn the conversion sharpened."""
    out = []
    for c in src_segs:
        for sg in c:
            if sg[0] != 'Q': continue
            a, ctl, b = sg[1], sg[2], sg[3]
            t0, t1 = _sub(ctl, a), _sub(b, ctl)
            if not _len(t0) or not _len(t1): continue
            turn = abs(((math.degrees(math.atan2(t1[1], t1[0])) -
                         math.degrees(math.atan2(t0[1], t0[0]))) + 180.0) % 360.0 - 180.0)
            if turn < min_turn or _len(_sub(b, a)) < min_chord: continue
            pts = []
            for i in range(1, 13):
                t = i / 12
                pts.append(((1 - t) ** 2 * a[0] + 2 * (1 - t) * t * ctl[0] + t * t * b[0],
                            (1 - t) ** 2 * a[1] + 2 * (1 - t) * t * ctl[1] + t * t * b[1]))
            out.append(pts)
    return out


def chamfer_cut_corners(rings, src_rings, src_segs, min_gap=10.0, max_gap=70.0,
                        min_edge=12, reach=45.0):
    """A convex corner the source rounds with a large arc is cut across, keeping
    the arc's own bevel (a 45° edge at a right angle). Corners the source draws
    with straight lines keep their vertex."""
    filled = filled_region(src_rings)
    if filled is None: return rings, 0
    arcs = big_arc_points(src_segs)
    if not arcs: return rings, 0
    out = []
    count = 0
    for ring in rings:
        pts = list(ring)
        n = len(pts)
        if n < 4:
            out.append(pts); continue
        ccw = LinearRing(ring).is_ccw
        changed = False
        for rev in (False, True):
            if changed: break
            base = pts[::-1] if rev else pts[:]
            n = len(base)
            for k in range(n):
                a, v, b = base[k - 1], base[k], base[(k + 1) % n]
                u1, u2 = _sub(v, a), _sub(b, v)
                if not _axis(u1) and not _axis(u2): continue
                # outer corners only: on a filled (anticlockwise) ring a left
                # turn is convex, on a counter (clockwise) a right turn is
                if (_cross(u1, u2) < 0) != ccw: continue
                la, lb = _len(u1), _len(u2)
                if min(la, lb) < min_edge: continue
                if not any(min(math.dist(v, p) for p in arc) <= reach for arc in arcs):
                    continue
                gap = filled.boundary.distance(Point(v))
                if not (min_gap <= gap <= max_gap): continue
                if filled.contains(Point(v)): continue
                # a 45° cut tangent to the source's round meets each edge at
                # about 1.41 times the distance the round stands off the corner
                size = int(min(max(round(gap * 1.414), min_edge), la, lb))
                p1 = _sub(v, _mul(_unit(u1), size))
                p2 = _add(v, _mul(_unit(u2), size))
                if _len(_sub(p1, p2)) < 8: continue
                trial = base[:k] + [tuple(int(round(c)) for c in p1),
                                     tuple(int(round(c)) for c in p2)] + base[k + 1:]
                trial = _clean(trial)
                if len(trial) < 3 or not LinearRing(trial).is_simple: continue
                if LinearRing(trial).is_ccw != ccw: continue
                pts = trial[::-1] if rev else trial
                count += 1; changed = True
                break
        out.append(pts)
    return out, count


def repair(rings, src_rings, src_segs):
    logs = {}
    rings, n = chamfer_cut_corners(rings, src_rings, src_segs)
    if n: logs['chamfer-cut'] = n
    return rings, logs
