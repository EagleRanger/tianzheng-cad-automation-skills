"""Shared paper-space clearance and bounded joint placement for native CAD annotations."""
from dataclasses import dataclass
import math


KINDS = {"text", "symbol", "anchor_symbol", "leader", "dimension_line", "boundary", "planting_exclusion", "crown", "background"}
INK = {"text", "symbol", "anchor_symbol"}
STROKES = {"leader", "dimension_line", "boundary"}
PLANTS = {"tree", "groundcover"}
CONTINUOUS_DIMENSIONS = {"angle", "length", "width", "included_angle_deg", "linear",
                         "cross_width", "arc_length", "station_length"}


@dataclass(frozen=True)
class Part:
    kind: str
    points: tuple
    circle: tuple | None
    bounds: tuple
    stroke: float
    family: str
    holes: tuple = ()
    ink_segments: tuple = ()


def _point(p):
    if len(p) < 2 or not all(math.isfinite(n) for n in p[:2]):
        raise ValueError("Nonfinite paper point")
    return tuple(p[:2])


def _bounds(points):
    x, y = zip(*points)
    return min(x), min(y), max(x), max(y)


def part(raw, family=""):
    kind = raw["kind"]
    if kind not in KINDS:
        raise ValueError("Unknown drawing role: " + str(kind))
    if kind=="background":
        return Part(kind,(),None,(0,0,0,0),0,family)
    width = raw.get("stroke", 0)
    if not math.isfinite(width) or width < 0:
        raise ValueError("Invalid paper stroke width")
    holes = ()
    if "circle" in raw:
        circle = tuple(raw["circle"])
        if kind not in {"symbol","anchor_symbol"} or len(circle) != 3 or not all(map(math.isfinite,circle)) or circle[2] <= 0:
            raise ValueError("Invalid native circle")
        x,y,r = circle
        bounds = (x-r,y-r,x+r,y+r)
        points = ()
    else:
        circle = None
        points = tuple(map(_point,raw["points"]))
        if len(points) < (2 if kind in STROKES else 3):
            raise ValueError("Missing native paper geometry")
        bounds = _bounds(points)
        if kind in STROKES:
            if any(a == b for a,b in zip(points,points[1:])):
                raise ValueError("Zero-length native stroke")
        elif bounds[0] == bounds[2] or bounds[1] == bounds[3]:
            raise ValueError("Empty native paper polygon")
        holes = tuple(tuple(map(_point,ring)) for ring in raw.get("holes", ()))
        if any(len(ring) < 3 for ring in holes) or holes and kind != "planting_exclusion":
            raise ValueError("Unenrolled island geometry")
    ink=()
    if "paths_mm" in raw:
        if (kind!="text" or raw.get("ink_source") not in {"plotted_strokes","native_display_strokes"}
                or not raw.get("handle") or not raw.get("view") or raw.get("ink_complete") is not True):
            raise ValueError("字形笔画须绑定完整同幅原生显示或实印对象")
        paths=[tuple(_point(p) for p in path) for path in raw["paths_mm"]]
        if not paths or any(len(path)<2 for path in paths):
            raise ValueError("完整字形缺笔画")
        ink=tuple((p,q) for path in paths for p,q in zip(path,path[1:]))
        extent=_bounds(tuple(p for path in paths for p in path))
        if any(lo < original-1e-7 for lo,original in zip(extent[:2],bounds[:2])) or any(
                hi > original+1e-7 for hi,original in zip(extent[2:],bounds[2:])):
            raise ValueError("字形笔画与本幅字框坐标不符")
        width=raw["stroke_width_mm"]
        if not math.isfinite(width) or width<0:raise ValueError("字形笔宽无效")
    return Part(kind,points,circle,bounds,width,raw.get("family",family),holes,ink)


def rectangle(kind,b):
    x,y,X,Y=b
    if not all(map(math.isfinite,(x,y,X,Y))) or not x<X or not y<Y:
        raise ValueError("Invalid paper rectangle")
    return dict(kind=kind,points=((x,y),(X,y),(X,Y),(x,Y)))


def near_bounds(a,b,gap=0):
    return not (a[2]+gap<b[0] or b[2]+gap<a[0] or a[3]+gap<b[1] or b[3]+gap<a[1])


def _clip_polygon(points,bounds):
    for axis,edge,sign in ((0,bounds[0],1),(0,bounds[2],-1),(1,bounds[1],1),(1,bounds[3],-1)):
        if not points:break
        result=[]
        for a,b in zip(points[-1:]+points[:-1],points):
            aa=sign*(a[axis]-edge)>=0
            bb=sign*(b[axis]-edge)>=0
            if aa!=bb:
                t=(edge-a[axis])/(b[axis]-a[axis])
                result.append(tuple(x+(y-x)*t for x,y in zip(a,b)))
            if bb:result.append(b)
        points=tuple(result)
    if len(points)<3:return ()
    bx,by=points[0]
    area=sum((a[0]-bx)*(b[1]-by)-(b[0]-bx)*(a[1]-by) for a,b in zip(points,points[1:]+points[:1]))
    return points if abs(area)>1e-12 else ()


def _clip_segment(a,b,bounds):
    x,y=a
    dx,dy=b[0]-x,b[1]-y
    lo,hi=0.,1.
    for direction,offset in ((-dx,x-bounds[0]),(dx,bounds[2]-x),(-dy,y-bounds[1]),(dy,bounds[3]-y)):
        if direction==0:
            if offset<0:return ()
        elif direction<0:lo=max(lo,offset/direction)
        else:hi=min(hi,offset/direction)
        if lo>=hi:return ()
    return ((x+lo*dx,y+lo*dy),(x+hi*dx,y+hi*dy))


def clip_visible(raw,bounds):
    """Clip measured obstacles to exactly the responsibility viewport's paper window."""
    p=part(raw)
    if p.kind=="background" or not near_bounds(p.bounds,bounds):
        return []
    if p.bounds[0]>=bounds[0] and p.bounds[1]>=bounds[1] and p.bounds[2]<=bounds[2] and p.bounds[3]<=bounds[3]:
        return [raw]
    if p.kind in STROKES:
        return [dict(raw,points=seg) for a,b in _segments(p) if (seg:=_clip_segment(a,b,bounds))]
    if p.circle:
        x,y,r=p.circle
        # Circumscribed polygon, with outer paper error below .02 mm.
        count=max(16,math.ceil(math.pi/math.sqrt(max(1e-12,2*.019/r))))
        er=r/math.cos(math.pi/count)
        polygon=tuple((x+er*math.cos(2*math.pi*i/count),y+er*math.sin(2*math.pi*i/count)) for i in range(count))
        points=_clip_polygon(polygon,bounds)
        return [dict(kind=p.kind,points=points,stroke=p.stroke,family=p.family)] if points else []
    points=_clip_polygon(p.points,bounds)
    if not points:return []
    clipped_raw=dict(raw,points=points,holes=[clipped for h in p.holes if (clipped:=_clip_polygon(h,bounds))])
    if p.ink_segments:
        paths=[line for a,b in p.ink_segments if (line:=_clip_segment(a,b,bounds))]
        if not paths:return []
        clipped_raw["paths_mm"]=paths
    return [clipped_raw]


def _area(ring):
    x,y=ring[0]
    return abs(sum((a[0]-x)*(b[1]-y)-(b[0]-x)*(a[1]-y)
                   for a,b in zip(ring,ring[1:]+ring[:1])))/2


def _closed_stroke_components(segments):
    graph={}
    points={}
    for raw in segments:
        a,b=map(_point,raw)
        u,v=(tuple(round(q,4) for q in p) for p in (a,b))
        if u==v:continue
        points.setdefault(u,a)
        points.setdefault(v,b)
        graph.setdefault(u,set()).add(v)
        graph.setdefault(v,set()).add(u)
    unseen=set(graph)
    while unseen:
        head=min(unseen)
        cluster=[head]
        unseen.remove(head)
        for h in cluster:
            peers=sorted(graph[h] & unseen)
            cluster.extend(peers)
            unseen.difference_update(peers)
        if len(cluster)<3 or any(len(graph[h])!=2 for h in cluster):
            continue
        cycle=[head]
        prev,cur=head,min(graph[head])
        while cur!=head:
            cycle.append(cur)
            prev,cur=cur,next(x for x in graph[cur] if x!=prev)
        yield tuple(points[h] for h in cycle)


def native_crown_outline(display):
    """Accept only a proved closed exterior from the visible native tree block."""
    if not display.get("complete") or not display.get("segments"):
        raise ValueError("PENDING_NATIVE_CROWN_GEOMETRY")
    error=max(.001,display.get("stroke_error",0))
    extent=_bounds(tuple(_point(p) for line in display["segments"] for p in line))
    direct=[tuple(map(_point,ring)) for ring in display.get("closed_outlines",())]
    connected=() if direct else _closed_stroke_components(display["segments"])
    candidates=[(basis,ps) for basis,seq in (("native_closed_polyline",direct),("closed_native_curve_chain",connected))
                for ps in seq if len(ps)>=3 and max(abs(a-b) for a,b in zip(extent,_bounds(ps)))<=error]
    if len(candidates)!=1 or _area(candidates[0][1])<=0:
        raise ValueError("PENDING_UNVERIFIED_CROWN_EXTERIOR")
    basis,ring=candidates[0]
    return dict(kind="crown",points=ring,stroke=2*error),basis


def _inside(p,ring):
    x,y=p
    return sum((a[1]>y)!=(b[1]>y) and x < a[0]+(b[0]-a[0])*(y-a[1])/(b[1]-a[1])
               for a,b in zip(ring,ring[1:]+ring[:1])) % 2 == 1


def _filled(p,obj):
    return obj.kind not in STROKES and _inside(p,obj.points) and not any(_inside(p,hole) for hole in obj.holes)


def _segments(obj):
    if obj.kind in STROKES:
        return list(zip(obj.points,obj.points[1:]))
    return [(a,b) for ring in (obj.points,*obj.holes) for a,b in zip(ring,ring[1:]+ring[:1])]


def _point_segment(p,a,b):
    dx,dy = b[0]-a[0],b[1]-a[1]
    n = dx*dx+dy*dy
    t = min(1,max(0,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/n)) if n else 0
    return math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy)


def _segment_distance(a,b,c,d):
    def side(p,q,x):
        return (q[0]-p[0])*(x[1]-p[1])-(q[1]-p[1])*(x[0]-p[0])
    if side(a,b,c)*side(a,b,d)<0 and side(c,d,a)*side(c,d,b)<0:
        return 0
    return min(_point_segment(a,c,d),_point_segment(b,c,d),_point_segment(c,a,b),_point_segment(d,a,b))


def intersects(a,b,gap=0):
    gap += (a.stroke+b.stroke)/2
    if not near_bounds(a.bounds,b.bounds,gap):
        return False
    if a.ink_segments and b.ink_segments:
        return any(_segment_distance(p,q,r,s)<=gap for p,q in a.ink_segments for r,s in b.ink_segments)
    if a.ink_segments and b.kind in {"dimension_line","leader"}:
        return any(_segment_distance(p,q,r,s)<=gap for p,q in a.ink_segments for r,s in _segments(b))
    if b.ink_segments and a.kind in {"dimension_line","leader"}:
        return any(_segment_distance(p,q,r,s)<=gap for p,q in b.ink_segments for r,s in _segments(a))
    if a.circle and b.circle:
        return math.dist(a.circle[:2],b.circle[:2]) <= a.circle[2]+b.circle[2]+gap
    if a.circle or b.circle:
        disk,obj=(a,b) if a.circle else (b,a)
        center,radius=disk.circle[:2],disk.circle[2]
        return _filled(center,obj) or any(_point_segment(center,p,q)<=radius+gap for p,q in _segments(obj))
    if _filled(a.points[0],b) or _filled(b.points[0],a):
        return True
    return any(_segment_distance(x,y,p,q)<=gap for x,y in _segments(a) for p,q in _segments(b))


def blocked(a,b,gap=0,free_crossings=True):
    kinds={a.kind,b.kind}
    if "text" in kinds:
        text, other = (a,b) if a.kind=="text" else (b,a)
        radial_stroke = other.family=="radius" and other.kind in {"dimension_line","leader"}
        radial_arrow = other.family=="radius_arrow" and other.kind=="symbol"
        if text.family in CONTINUOUS_DIMENSIONS and (radial_stroke or radial_arrow):
            return False
    if "background" in kinds:
        return False
    if "crown" in kinds:
        if "text" not in kinds:
            return False
    elif "planting_exclusion" in kinds:
        ink=b if a.kind=="planting_exclusion" else a
        if ink.kind!="text" or ink.family not in PLANTS:
            return False
    elif "boundary" in kinds:
        if not kinds & INK:
            return False
    elif kinds=={"leader"} and all(t.family in {"coordinate","coord","TDbSymbCoord"} for t in (a,b)):
        # Unrestricted leader crossings in a view never apply between two coordinate groups.
        return intersects(a,b,gap)
    elif not kinds & INK and not (free_crossings and kinds=={"leader"}):
        return False
    return intersects(a,b,gap)


def contact(left,right,gap=0,free_crossings=True):
    return next(((a.kind,b.kind) for a in left for b in right if blocked(a,b,gap,free_crossings)),None)


def stroke_crossings(left,right):
    """Locate distinct X/T sites between two different annotations' finite strokes."""
    lines=tuple(sorted({(min(a,b),max(a,b)) for p in side if p.kind in {"leader","dimension_line"}
                        for a,b in _segments(p)}) for side in (left,right))
    sites=[]
    def cross(u,v):
        return u[0]*v[1]-u[1]*v[0]

    for a,b in lines[0]:
        for c,d in lines[1]:
            if not near_bounds(_bounds((a,b)),_bounds((c,d))):
                continue
            u=(b[0]-a[0],b[1]-a[1]); v=(d[0]-c[0],d[1]-c[1])
            w=(c[0]-a[0],c[1]-a[1]); det=cross(u,v)
            if det==0:
                continue
            s,t=cross(w,v)/det,cross(w,u)/det
            # These are arithmetic guards, independent of drawing or display tolerances.
            parameter_slack=math.ulp(1.0)*8
            if not (-parameter_slack<=s<=1+parameter_slack and -parameter_slack<=t<=1+parameter_slack):
                continue
            point=(a[0]+s*u[0],a[1]+s*u[1])
            position_slack=8*max(math.ulp(q) for p in (a,b,c,d) for q in p)
            if any(math.dist(point,seen)<=position_slack for seen in sites):
                continue
            if (parameter_slack<s<1-parameter_slack or parameter_slack<t<1-parameter_slack or
                any(sum(1 for p,q in segments
                        if min(math.dist(p,point),math.dist(q,point))<=position_slack)>1
                    for segments in lines)):
                sites.append(point)
    return sites


@dataclass(frozen=True)
class Choice:
    rank: tuple
    value: object
    views: dict


def choose(options, incompatible, limit=20000, *, interaction_rank=None):
    """Find one jointly feasible choice per object. A search limit never publishes a partial group."""
    ids=sorted(options,key=lambda h:(len(options[h]),h))
    if not ids or any(not options[h] for h in ids):
        return {},{"reason":"NO_LOCAL_CANDIDATE","choices_examined":0}
    if len(ids)>=900:
        return {},{"reason":"GROUP_TOO_LARGE","choices_examined":0}
    current={}
    visited=0
    best={}
    best_rank=None

    def search(i,rank):
        nonlocal visited,best,best_rank
        if i==len(ids):
            best=dict(current)
            best_rank=rank
            return
        handle=ids[i]
        for candidate in options[handle]:
            if visited>=limit:
                return
            visited+=1
            total=tuple(a+b for a,b in zip(rank,candidate.rank))
            if best_rank is not None and total>=best_rank:
                continue
            if any(incompatible(candidate,other) for other in current.values()):
                continue
            if interaction_rank is not None:
                for other in current.values():
                    total=tuple(a+b for a,b in zip(total,interaction_rank(candidate,other)))
                if best_rank is not None and total>=best_rank:
                    continue
            current[handle]=candidate
            search(i+1,total)
            del current[handle]

    search(0,(0,)*len(options[ids[0]][0].rank))
    return best,{"reason":"FEASIBLE" if best else "SEARCH_LIMIT" if visited>=limit else "NO_JOINT_SOLUTION",
                 "choices_examined":visited,"bounded_search":visited>=limit,"score":best_rank}


def components(options, originals, views):
    """Keep current and candidate positions in the same group before testing feasibility."""
    bounds={}
    for owner,choices in options.items():
        owner_bounds={}
        for observation in (originals.get(owner,{}),*(choice.views for choice in choices)):
            for view,parts in observation.items():
                for p in parts:
                    if p.kind=="background":continue
                    x,y,X,Y=p.bounds
                    w=p.stroke/2+views[view]["clearance"]
                    prev=owner_bounds.get(view,(x-w,y-w,X+w,Y+w))
                    owner_bounds[view]=(min(x-w,prev[0]),min(y-w,prev[1]),max(X+w,prev[2]),max(Y+w,prev[3]))
        bounds[owner]=owner_bounds
    remaining=set(options)
    while remaining:
        root=min(remaining)
        remaining.remove(root)
        group=[root]
        for owner in group:
            peers={peer for peer in remaining if any(near_bounds(bounds[owner][v],bounds[peer][v])
                                                     for v in bounds[owner].keys() & bounds[peer].keys())}
            remaining-=peers
            group.extend(sorted(peers))
        yield group
