"""Experimental local geometric repairs; no character-specific conditions."""
import math
from shapely.geometry import LinearRing, Polygon


def _edge(a,b): return b[0]-a[0],b[1]-a[1]
def _source_match(a,b,src):
    dx,dy=_edge(a,b)
    for p,q in src:
        ux,uy=_edge(p,q)
        if math.hypot(ux,uy)<75 or not ux or not uy: continue
        if abs(dx*uy-dy*ux) / (math.hypot(dx,dy)*math.hypot(ux,uy)) < .05:
            if min(math.dist(a,p),math.dist(a,q),math.dist(b,p),math.dist(b,q))<110: return True
    return False


def repair(rings,src):
    rings=[list(r) for r in rings]
    changed=0
    for ri, ring in enumerate(rings):
        if len(ring)<5: continue
        for rev in (False,True):
            pts=ring[::-1] if rev else ring[:]
            for i in range(len(pts)):
                q=pts[i:]+pts[:i]
                a,b,c,d,e=q[:5]
                dx,dy=_edge(a,b)
                # Diagonal, tiny horizontal/vertical stair, horizontal.
                if (abs(dx)>45 and abs(dy)>45 and 0<abs(c[0]-b[0])<50 and c[1]==b[1]
                    and c[0]==d[0] and 5<abs(d[1]-c[1])<35 and d[1]==e[1]
                    and abs(e[0]-d[0])>45 and _source_match(a,b,src)):
                    x=round(a[0]+(d[1]-a[1])*dx/dy)
                    if min(a[0],e[0])<x<max(a[0],e[0]):
                        candidate=[a,(x,d[1])]+q[4:]
                        if LinearRing(candidate).is_simple:
                            ring=candidate[::-1] if rev else candidate;changed+=1;break
                # Steep diagonal interrupted by slightly sloped ledge at a vertical.
                if (abs(dx)>100 and abs(dy)>100 and 30<abs(c[0]-b[0])<150
                    and 0<abs(c[1]-b[1])<=12 and c[0]==d[0] and abs(c[1]-d[1])>100
                    and _source_match(a,b,src)):
                    x=round(a[0]+(c[1]-a[1])*dx/dy)
                    candidate=[a,(x,c[1])]+q[2:]
                    if min(a[0],c[0])<x<max(a[0],c[0]) and LinearRing(candidate).is_simple:
                        ring=candidate[::-1] if rev else candidate;changed+=1;break
            else: continue
            break
        rings[ri]=ring
    # A rectangular counter next to a straight oblique boundary can share
    # its slope when the opposite side of the counter was flattened.
    for ri,ring in enumerate(rings):
        if len(ring)!=4: continue
        for i in range(4):
            a,b,c,d=(ring[(i+j)%4] for j in range(4))
            if not (a[1]==b[1] and b[0]==c[0] and c[1]==d[1] and d[0]==a[0] and b[1]>c[1] and b[0]>a[0]): continue
            for oi,outer in enumerate(rings):
                if oi==ri: continue
                for j,p in enumerate(outer):
                    q=outer[(j+1)%len(outer)];dx,dy=_edge(p,q)
                    if abs(dy)<250 or not .10<abs(dx/dy)<.30 or dx*dy<=0 or not _source_match(p,q,src): continue
                    outer_x=p[0]+(b[1]-p[1])*dx/dy
                    new_x=round(b[0]+(c[1]-b[1])*dx/dy)
                    if 65<outer_x-b[0]<115 and a[0]+45<new_x<b[0]-35 and min(p[1],q[1])<=b[1]<=max(p[1],q[1]):
                        candidate=ring[:];candidate[(i+2)%4]=(new_x,c[1])
                        if LinearRing(candidate).is_simple:
                            rings[ri]=candidate;changed+=1
                        break
                else: continue
                break
            break
    # A vertical and a horizontal ledge at a diagonal stroke's inner side:
    # extend the ledge as a diagonal parallel to its source-supported edge.
    for ri,ring in enumerate(rings):
        if len(ring)<6: continue
        done=False
        for rev in (False,True):
            pts=ring[::-1] if rev else ring[:]
            for i in range(len(pts)):
                q=pts[i:]+pts[:i];a,b,c,d=q[:4]
                if not(a[0]==b[0] and 100<b[1]-a[1]<300 and b[1]==c[1] and 35<c[0]-b[0]<85 and c[0]==d[0] and d[1]<c[1]-100): continue
                for j,p in enumerate(q):
                    t=q[(j+1)%len(q)]
                    lo,hi=sorted((p,t),key=lambda z:z[1]);dx,dy=_edge(lo,hi)
                    if not (hi[0]==c[0] and 1<dy/abs(dx or 1)<1.6 and lo[0]<b[0] and dy>120 and _source_match(lo,hi,src)): continue
                    y=round(c[1]-(c[0]-b[0])*dy/dx)
                    if a[1]+35<y<b[1]-35:
                        candidate=[a,(b[0],y),c]+q[3:]
                        if LinearRing(candidate).is_simple:
                            rings[ri]=candidate[::-1] if rev else candidate;changed+=1;done=True
                    break
                if done: break
            if done: break
    # Align an exterior lower ledge to the adjacent counter's top, while
    # retaining the continuation's diagonal direction.
    for ri,ring in enumerate(rings):
        if len(ring)<6: continue
        for rev in (False,True):
            pts=ring[::-1] if rev else ring[:];done=False
            for i in range(len(pts)):
                q=pts[i:]+pts[:i];prev,a,b,c=q[:4]
                if not(prev[0]==a[0] and a[1]==b[1] and 40<b[0]-a[0]<130 and c[0]>b[0] and c[1]<b[1]-100): continue
                for oi,hole in enumerate(rings):
                    if oi==ri or len(hole)!=4: continue
                    xs=[p[0] for p in hole];ys=[p[1] for p in hole];y=max(ys)
                    if not(15<y-a[1]<45 and 60<a[0]-max(xs)<120 and min(xs)<max(xs)<a[0] and abs(prev[1]-y)>25):continue
                    x=round(c[0]+(y-c[1])*(c[0]-b[0])/(c[1]-b[1]))
                    candidate=[prev,(a[0],y),(x,y)]+q[3:]
                    if a[0]+30<x<c[0] and LinearRing(candidate).is_simple:
                        rings[ri]=candidate[::-1] if rev else candidate;changed+=1;done=True
                    break
                if done: break
            if done:break
    return rings,changed
