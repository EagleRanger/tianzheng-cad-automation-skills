"""Plan one physical side and one primary dimension band per connected road run."""
from collections import Counter, defaultdict
import math
from statistics import median
from functools import lru_cache
from pathlib import Path
from runpy import run_path

SIDES = ("left", "right")
@lru_cache(maxsize=1)
def _spacing_api():
    return run_path(str(Path(__file__).with_name("radius_text_spacing.py")))

ROLES = {"linear","included_angle_deg","arc_length","station_length","radius"}


def _band_options(item, side):
    values = item["bands"].get(side, ())
    if any(type(x) not in (float,int) or not math.isfinite(x) or x <= 0 for x in values):
        raise ValueError("Expected positive bands measured from the actual road edge, in H")
    return sorted(set(values))


def arc_station_point(start,end,sweep,fraction=0.5):
    """Point at a fraction of signed circular arc length, in oriented source coordinates."""
    if type(fraction) not in (float,int) or not 0<=fraction<=1:
        raise ValueError("Radius station must lie on the finite source arc")
    if type(sweep) not in (float,int) or not 0<abs(sweep)<360 or math.dist(start,end)==0:
        return None
    if fraction in (0,1):
        return tuple(start if fraction==0 else end)
    half=math.radians(sweep)/2
    scale=math.sin(fraction*half)/math.sin(half)
    turn=(fraction-1)*half
    dx,dy=end[0]-start[0],end[1]-start[1]
    return (start[0]+scale*(dx*math.cos(turn)-dy*math.sin(turn)),
            start[1]+scale*(dx*math.sin(turn)+dy*math.cos(turn)))


def arc_midpoint(start,end,sweep):
    return arc_station_point(start,end,sweep)


def nearest_arc_station(start,end,sweep,point):
    """Return nearest finite station and distance; an extension can only match an endpoint."""
    if arc_station_point(start,end,sweep) is None:
        return None,None
    dx,dy=end[0]-start[0],end[1]-start[1]
    angle=math.radians(sweep)
    offset=0.5/math.tan(angle/2)
    vx,vy=-dx/2+dy*offset,-dy/2-dx*offset
    px,py=point[0]-start[0],point[1]-start[1]
    turn=math.atan2(vx*py-vy*px,vx*vx+vy*vy+vx*px+vy*py)
    station=(turn*math.copysign(1,angle))%math.tau/abs(angle)
    candidates=[(0,math.dist(point,start)),(1,math.dist(point,end))]
    if 0<station<1:
        candidates.append((station,math.dist(point,arc_station_point(start,end,sweep,station))))
    return min(candidates,key=lambda item:item[1])


def choose_radius_station(row,radial,mode,rod_length_h=None):
    """Choose on the finite arc. All sampled points and lengths use its XY coordinate system."""
    if mode=="midpoint":
        return 0.5,"midpoint"
    if mode!="text_edge":
        raise ValueError("Choose midpoint or text_edge")
    sample=row.get("radius_edge_sample")
    if not sample or not radial:
        return 0.5,"edge_geometry_unavailable"
    text=sample.get("text_outline",[])
    lines=sample.get("extension_lines",[])
    if len(text)<3 or len(lines)!=2:
        return 0.5,"edge_geometry_unavailable"
    if any(len(p)!=2 or not all(map(math.isfinite,p)) for p in text):
        raise ValueError("Invalid angle text outline")
    for line in lines:
        if len(line)!=2 or any(len(p)!=2 or not all(map(math.isfinite,p)) for p in line) or math.dist(*line)==0:
            raise ValueError("Invalid angle extension segment")
    dims=[sample.get(k) for k in ("head_length","head_width","rod_length","clearance")]
    if any(v is None for v in dims):
        return 0.5,"edge_geometry_unavailable"
    if any(type(v) not in (int,float) or not math.isfinite(v) for v in dims):
        raise ValueError("Invalid radius style measurements")
    head,width,rod,gap=dims
    if min(head,width,rod)<=0 or gap<0 or rod<head:
        raise ValueError("Invalid radius head, rod or clearance")
    start,end,sweep=row["start"],row["end"],row["signed_sweep"]
    mid=arc_midpoint(start,end,sweep)
    if mid is None:
        return 0.5,"edge_geometry_unavailable"
    dx,dy=end[0]-start[0],end[1]-start[1]
    angle=math.radians(sweep)
    offset=0.5/math.tan(angle/2)
    cx,cy=start[0]+dx/2-dy*offset,start[1]+dy/2+dx*offset
    radius=math.hypot(mid[0]-cx,mid[1]-cy)
    mx,my=mid[0]-cx,mid[1]-cy
    def station(p):
        x,y=p[0]-cx,p[1]-cy
        return .5+math.atan2(mx*y-my*x,mx*x+my*y)/angle
    if rod_length_h is not None and row.get("source_radius_h"):
        rod=max(rod,rod_length_h*radius/row["source_radius_h"])
    low,high=min(map(station,text)),max(map(station,text))
    if low<=0 and high>=1:
        return .5,"text_spans_both_extensions"
    min_radius=min(radius, radius+radial*rod, *(math.hypot(x-cx,y-cy) for x,y in text))
    if min_radius<=width/2+gap:
        return .5,"insufficient_side_space"
    margin=math.asin((width/2+gap)/min_radius)/abs(angle)
    # Keep the chosen flank stable. When unspecified use the roomier side along the arc.
    edge=sample.get("edge","end" if 1-high>=low else "start")
    if edge not in ("start","end"):
        raise ValueError("Choose the start or end flank of the angle text")
    if high<0 or low>1:
        return .5,"text_outside_angle"
    fraction=high+margin if edge=="end" else low-margin
    if fraction<=margin or fraction>=1-margin:
        return .5,"insufficient_side_space"
    tip=arc_station_point(start,end,sweep,fraction)
    ux,uy=radial*(tip[0]-cx)/radius,radial*(tip[1]-cy)/radius
    bx,by=tip[0]+head*ux,tip[1]+head*uy
    left=(bx-uy*width/2,by+ux*width/2)
    right=(bx+uy*width/2,by-ux*width/2)
    free=(tip[0]+ux*rod,tip[1]+uy*rod)
    distance=_spacing_api()["segment_distance"]()
    def inside_head(p):
        verts=(tip,left,right,tip)
        cross=[(b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0]) for a,b in zip(verts,verts[1:])]
        return min(cross)>=0 or max(cross)<=0
    for a,b in lines:
        if inside_head(a) or inside_head(b) or any(distance(a,b,u,v)<=gap for u,v in
                ((tip,left),(left,right),(right,tip),(tip,free))):
            return .5,"head_or_rod_meets_extension"
    return fraction,"text_edge_"+edge


def _plan_run(view, chain, members, spacing=None, radius_mode="midpoint"):
    sides = {row.get("reference_side") for _,row,_ in members} - {None}
    if sides - set(SIDES):
        raise ValueError("Unknown reference side")
    options = {s:[_band_options(row,s) for _,row,_ in members] for s in SIDES}
    score = {s:(sum(bool(v) for v in options[s]),
                sum(row.get("existing_continuous_side")==s for _,row,_ in members),
                -sum(v[0] for v in options[s] if v)) for s in SIDES}
    side = None
    if len(sides)==1:
        side = next(iter(sides))
    elif not sides and score["left"] != score["right"]:
        side = max(SIDES,key=score.get)
    votes = Counter(v[0] for v in options[side] if v) if side else {}
    # An isolated large clearance must not push every other dimension farther out.
    band = min(votes, key=lambda v:(-votes[v],v)) if votes else None
    radius_members=[meta for _,meta,roles in members if "radius" in roles]
    existing=[r["existing_radius_length_h"] for r in radius_members if "existing_radius_length_h" in r]
    if any(not math.isfinite(x) or x<=0 for x in existing):
        raise ValueError("Invalid measured radius leader length")
    family_length=median(existing) if existing else None
    rows=[]
    for pos,(key,row,roles) in enumerate(members):
        bands=options[side][pos] if side else []
        picked=band if band in bands else (bands[0] if bands else None)
        observed=row.get("observed")
        if observed is not None and not isinstance(observed,dict):
            raise ValueError("Observed native roles must be mapped to their verified handles")
        missing=sorted(r for r in roles if not observed.get(r)) if observed is not None else None
        sweep=row.get("signed_sweep")
        radial=None
        fraction,placement=0.5,None
        arrow=arc_midpoint(row["start"],row["end"],sweep) if "radius" in roles else None
        if side and arrow is not None:
            # For a CCW arc, the left normal points toward the circle centre.
            radial=(1 if side=="right" else -1)*(1 if sweep>0 else -1)
        rod_length=family_length if "radius" in roles else None
        if rod_length is not None and "minimum_radius_length_h" in row:
            minimum=row["minimum_radius_length_h"]
            if not math.isfinite(minimum) or minimum<0:raise ValueError("Invalid native text support length")
            rod_length=max(rod_length,minimum)
        inner_limit=row.get("source_radius_h")
        if inner_limit is not None and (not math.isfinite(inner_limit) or inner_limit<=0):
            raise ValueError("Invalid finite source radius")
        short_inner=(radial==-1 and rod_length is not None and inner_limit is not None and rod_length>=inner_limit)
        if "radius" in roles:
            fraction,placement=choose_radius_station(row,radial,radius_mode,rod_length)
            arrow=arc_station_point(row["start"],row["end"],sweep,fraction)
        spacing_plan=None
        if spacing is not None and "radius" in roles:
            api=_spacing_api()
            sample=row.get("radius_spacing_sample")
            measured_fraction=(sample or {}).get("arrow_fraction")
            # A reopened grip may differ at native readback precision. Convert its drawing-unit
            # point tolerance to a fraction of this finite arc; never use a sheet-wide tolerance.
            tolerance=row.get("source_tip_tolerance",0)
            if not math.isfinite(tolerance) or tolerance<0:
                raise ValueError("Invalid native point tolerance")
            fraction_tolerance=0
            if arrow is not None and tolerance:
                angle=abs(math.radians(sweep))
                arc_length=math.dist(row["start"],row["end"])*angle/(2*math.sin(angle/2))
                fraction_tolerance=tolerance/arc_length
            if (sample is None or radial is None or sample.get("road_side")!=side or
                not api["matches_style"](spacing,row) or
                type(measured_fraction) not in (float,int) or not math.isclose(measured_fraction,fraction,rel_tol=0,abs_tol=fraction_tolerance) or
                (observed and observed.get("radius") and sample["radius"]["handle"]!=observed["radius"])):
                spacing_plan=dict(api["target"](spacing),action="measure_selected_side",verified_on_candidate=False)
                rod_length=None
            else:
                paper_h=row["paper_text_height_mm"]
                if not math.isfinite(paper_h) or paper_h<=0:raise ValueError("Invalid paper text height")
                spec=dict(sample,calibration=spacing)
                if rod_length is not None:spec["initial_rod_length_mm"]=rod_length*paper_h
                if radial==-1 and inner_limit is not None:
                    spec["max_rod_length_mm"]=min(spec["max_rod_length_mm"],inner_limit*paper_h)
                spacing_plan=api["evaluate"](spec,plan=True)
                rod_length=spacing_plan["required_rod_length_mm"]/paper_h if spacing_plan["verified_on_candidate"] else None
                short_inner=(radial==-1 and rod_length is not None and inner_limit is not None and rod_length>=inner_limit)
                if short_inner:
                    spacing_plan.update(action="review_same_arc_clearance",verified_on_candidate=False)
        if spacing_plan and rod_length is not None and placement.startswith("text_edge_"):
            final_fraction,final_placement=choose_radius_station(row,radial,radius_mode,rod_length)
            if final_fraction!=fraction:
                fraction,placement=final_fraction,final_placement
                arrow=arc_station_point(row["start"],row["end"],sweep,fraction)
                spacing_plan=dict(_spacing_api()["target"](spacing),action="measure_selected_side",verified_on_candidate=False)
                rod_length=None
        conflicts=[]
        if observed is not None:
            if any(observed.get(r) for r in roles if r!="radius"):
                actual=row.get("existing_continuous_side")
                if actual is not None and side is not None and actual!=side:conflicts.append("continuous_side")
                if "existing_edge_band_h" in row and picked is not None:
                    tol=row["band_tolerance_h"]
                    if not math.isfinite(tol) or tol<0 or not math.isfinite(row["existing_edge_band_h"]):
                        raise ValueError("Invalid measured band or tolerance")
                    if abs(row["existing_edge_band_h"]-picked)>tol:conflicts.append("continuous_band")
            if observed.get("radius") and row.get("existing_radius_side") and side and row["existing_radius_side"]!=side:
                conflicts.append("radius_side")
        rows.append(dict(source=key[0],segment=key[1],station=row["station"],required=sorted(roles),
                         missing_native=missing,road_side=side,edge_band_h=picked,radius_radial_sign=radial,
                         radius_length_h=None if short_inner else rod_length,radius_fraction=fraction if radial else None,
                         radius_arrow_point=arrow,radius_placement=placement,radius_text_spacing=spacing_plan,
                         local_review=(picked is None or picked!=band or ("radius" in roles and radial is None) or short_inner
                                       or bool(spacing_plan and not spacing_plan["verified_on_candidate"])),
                         readback_conflicts=conflicts,review_text_contact=row.get("text_contact"),flip_for_text=False))
    return dict(view=view,chain=chain,road_side=side,main_edge_band_h=band,reference_radius_length_h=family_length,rows=rows)


def group_guide_reviews(joins):
    """One geometry decision per physical join. Keep every sheet as evidence."""
    by_joint = {}
    for sheet,summary in joins.items():
        for row in summary["review"]:
            key = row["source"],row["vertex"]
            obj = by_joint.setdefault(key,dict(source=key[0],vertex=key[1],views=[]))
            obj["views"].append(dict(sheet=sheet,handles=row["handles"],gap_mm=row["gap_mm"]))
    return sorted(by_joint.values(),key=lambda obj:(obj["source"],obj["vertex"]))


def arc_readings(headings):
    """Orient an ordered tangent run in paper radians, independent of digitisation direction."""
    # The road tangent, not a label's old rotation, supplies the sign. A run
    # crossing vertical must not turn a single label upside down relative to
    # its neighbours. At a real hairpin keep horizontal text legible.
    dx = math.fsum(math.cos(a) for a in headings)
    dy = math.fsum(math.sin(a) for a in headings)
    reverse = (dx if abs(dx) > 1e-9 else dy) < 0
    result = []
    for a in headings:
        r = a + (math.pi if reverse else 0.)
        if math.cos(r) < -abs(math.sin(r)) - 1e-9:
            r += math.pi
        result.append(math.remainder(r, math.tau))
    return result


def arc_text_runs(native, pairs, twist):
    """Read back actual text sides/rotations. Only consecutive, same-band G1 arcs in one view."""
    notes = {r['h'].upper(): r for r in native['annotations'] if r.get('angle') and len(r.get('tt') or []) == 1
             and r.get('h') and r['tt'][0].get('b') and 'Rotation' in r['tt'][0]}
    lines = {r['h']: r['v'] for r in (native.get('model') or []) if isinstance(r,dict) and r.get('v') and r.get('h')}
    groups = []
    for pair in pairs:
        a, b = pair['handles']
        if (a not in notes or b not in notes or pair['check_alignment'] or pair['opposite_sides']
                or pair['source'] not in lines):
            continue
        src, i = pair['source'], pair['vertex']
        if groups and groups[-1][0] == src and groups[-1][1] + len(groups[-1][2]) == i and groups[-1][2][-1] == a:
            groups[-1][2].append(b)
        else:
            groups.append((src, i-1, [a,b]))
    for src, start, handles in groups:
        vertices = lines[src]
        headings = []
        for i in range(start, start + len(handles)):
            p, q = vertices[i]['p'], vertices[i+1]['p']
            headings.append(math.atan2(q[1]-p[1], q[0]-p[0]) + twist)
        out = []
        for h, preferred in zip(handles, arc_readings(headings)):
            g = notes[h]['angle']
            t = notes[h]['tt'][0]
            cx, cy = g['center'][:2]
            x,y,X,Y = t['b']
            dx,dy = (x+X)*.5-cx,(y+Y)*.5-cy
            dist = math.hypot(dx,dy)
            radius = math.dist(g['center'][:2],g['arc'][:2])
            theta = t['Rotation'] + twist
            cross = dy*math.cos(preferred-twist) - dx*math.sin(preferred-twist)
            out.append(dict(handle=h, text=t.get('s'), side=1 if cross*(dist-radius)>0 else -1,
                            reading=theta, preferred=preferred))
        yield src,out


def arc_text_review(native, pairs, twist, focus=()):
    """A review note is not authority to displace a neighbour or suppress an actual collision."""
    findings=[]
    for src, rows in arc_text_runs(native, pairs, twist):
        isolated={middle['handle'] for prev,middle,nxt in zip(rows,rows[1:],rows[2:])
                  if prev['side']==nxt['side']!=middle['side']}
        for a,b in zip(rows,rows[1:]):
            if focus and a['handle'] not in focus and b['handle'] not in focus:
                continue
            delta=abs(math.remainder(a['reading']-b['reading'], math.tau))
            # True angular separation of successive measurements may itself
            # exceed a right angle. Do not classify this as an upside-down word.
            reverse = delta > math.pi/2 + 1e-5 and math.cos(a['preferred']-b['preferred']) > 1e-5
            if reverse or a['side'] != b['side']:
                findings.append(dict(source=src, handles=[a['handle'],b['handle']],
                                     labels=[a['text'],b['text']], turn_deg=round(math.degrees(delta),3),
                                     reading_reversal=reverse, different_sides=a['side'] != b['side'],
                                     isolated_side=[r['handle'] for r in (a,b) if r['handle'] in isolated]))
    return findings


def native_guide_joints(native, visible, scale, *, focus=(), tolerance_mm=.05):
    """Compare ends of dimension bands on contiguous, G1 segments in ONE view.

    Match measured endpoints, centres and sweep to open native polylines.
    Never join two nearby road roots, intentional corners or different views.
    tolerance_mm is a print screening threshold, not a model snap distance.
    """
    if not math.isfinite(scale) or scale <= 0 or not math.isfinite(tolerance_mm) or tolerance_mm < 0:
        raise ValueError("Invalid viewport scale or paper tolerance")
    inventory = {o["h"].upper():o for o in native["annotations"] if o.get("h")}
    rows = [inventory[h] for h in visible if h in inventory]
    by_end = defaultdict(list)
    grid = lambda p: (round(p[0]*scale, 3),round(p[1]*scale, 3))
    for o in rows:
        m = o.get("angle") or o.get("linear")
        if m and "first" in m and "last" in m:
            for p in (m["first"],m["last"]):
                by_end[grid(p)].append(o)

    def along_band(a,b,bulge,idx):
        dx,dy = b[0]-a[0],b[1]-a[1]
        chord = math.hypot(dx,dy)
        if not chord:
            return []
        heading = math.atan2(dy,dx)
        swing = 4*math.atan(bulge)
        gx, gy = grid(a)
        near = {item["h"]:item for x in (-.001,0,.001) for y in (-.001,0,.001)
                for item in by_end.get((round(gx+x,3),round(gy+y,3)),())}.values()
        hits = []
        for obj in near:
            m = obj.get("angle") if abs(bulge)>1e-10 else obj.get("linear")
            if not m:
                continue
            src = (m["first"][:2],m["last"][:2])
            if min(max(math.dist(a,u),math.dist(b,v)) for u,v in (src,src[::-1]))*scale > .001:
                continue
            if obj.get("angle"):
                c = m["center"][:2]
                ratio = (1-bulge**2)/(4*bulge)
                center = ((a[0]+b[0])/2-dy*ratio,(a[1]+b[1])/2+dx*ratio)
                if math.dist(center,c)*scale > .001 or abs(abs(swing)-m["Measurement"]) > 1e-6:
                    continue
                offset = (math.dist(a,c)-math.dist(m["arc"][:2],c))*(1 if bulge>0 else -1)
            else:
                u,v = m["guide"][:2]
                offset = (dx*(v-a[1])-dy*(u-a[0]))/chord
            hits.append((obj["h"].upper(),idx,heading-swing/2,heading+swing/2,offset*scale))
        return hits

    result = []
    for line in native.get("model") or []:
        if not isinstance(line,dict) or line.get("Closed") is not False or not line.get("v"):
            continue
        previous = []
        for i,(pa,pb) in enumerate(zip(line["v"],line["v"][1:])):
            at = pa["p"][:2]
            current = along_band(at,pb["p"][:2],pa["b"],i)
            if len(previous)==len(current)==1:
                x,y = previous[0],current[0]
                if abs(math.remainder(x[3]-y[2],2*math.pi)) <= 1e-5:
                    gap = math.hypot(x[4]*math.sin(x[3])-y[4]*math.sin(y[2]),
                                     x[4]*math.cos(x[3])-y[4]*math.cos(y[2]))
                    result.append(dict(source=line["h"],vertex=i,handles=[x[0],y[0]],
                                       signed_offset_mm=[round(x[4],5),round(y[4],5)],
                                       gap_mm=round(gap,5),check_alignment=gap>tolerance_mm,
                                       opposite_sides=x[4]*y[4]<0))
            previous = current
    # A lone reversal between aligned neighbours has one natural trial.
    # The target is a guide point, never the dimension text or measured root.
    for p,q in zip(result,result[1:]):
        if (p["source"] != q["source"] or p["vertex"]+1 != q["vertex"]
                or p["handles"][1] != q["handles"][0] or not p["check_alignment"]
                or not q["check_alignment"]):
            continue
        d1,d2 = p["signed_offset_mm"][0],q["signed_offset_mm"][1]
        if abs(d1-d2) > tolerance_mm or d1*d2 <= 0:
            continue
        h = p["handles"][1]
        src = next(f for f in native["model"] if f.get("h")==p["source"])["v"]
        start,end = src[p["vertex"]],src[q["vertex"]]
        a,b = start["p"],end["p"]
        chord = math.dist(a[:2],b[:2])
        nx,ny = (a[1]-b[1])/chord,(b[0]-a[0])/chord
        shift = (d1+d2)/(2*scale)-chord*start["b"]/2
        offset = (d1+d2)/2
        if abs(start["b"])>1e-10 and offset*math.copysign(1,start["b"])/scale >= chord*(1+start["b"]**2)/(4*abs(start["b"])):
            continue
        p["trial"] = dict(handle=h, signed_offset_mm=offset, guide_xy=[(a[0]+b[0])/2+nx*shift,
                                                                      (a[1]+b[1])/2+ny*shift])
    return [pair for pair in result if not focus or any(h in focus for h in pair["handles"])]


def plan_road_chains(tasks, features, spacing_by_view=None, radius_mode="midpoint"):
    """Use source station and oriented end points. Never use handle or string segment order for layout."""
    required=defaultdict(set)
    for view,source,segment,role in tasks:
        if role in ROLES:
            required[view,source,segment].add(role)
    groups=defaultdict(list)
    assigned={}
    for feature in features:
        for view,row in feature.get("layout_by_view",{}).items():
            key=(view,str(feature["source"]),str(feature["segment"]))
            if view not in feature["views"] or key not in required:
                continue
            if key in assigned:
                raise ValueError("Duplicate road member in a sheet")
            assigned[key]=row
            if not row.get("chain") or not math.isfinite(row["station"]):
                raise ValueError("A bound chain and native station are required")
            for pt in (row["start"],row["end"]):
                if len(pt)!=2 or not all(map(math.isfinite,pt)):
                    raise ValueError("Expected finite oriented end points")
            if not math.isfinite(row["join_tolerance"]) or row["join_tolerance"]<0:
                raise ValueError("Invalid drawing join tolerance")
            groups[view,row["chain"]].append((key[1:],row,required[key]))
    plans=[]
    for (view,chain),group in sorted(groups.items()):
        ordered=sorted(group,key=lambda v:v[1]["station"])
        run=[]
        for member in ordered:
            row=member[1]
            if run:
                prev=run[-1][1]
                if prev["station"]==row["station"]:
                    raise ValueError("Ambiguous road station within a chain")
                if row.get("break_before") or math.dist(prev["end"],row["start"])>min(prev["join_tolerance"],row["join_tolerance"]):
                    plans.append(_plan_run(view,chain,run,(spacing_by_view or {}).get(view),radius_mode))
                    run=[]
            run.append(member)
        plans.append(_plan_run(view,chain,run,(spacing_by_view or {}).get(view),radius_mode))
    handles=defaultdict(set)
    for plan in plans:
        for row in plan["rows"]:
            meta=assigned[plan["view"],row["source"],row["segment"]]
            for role,handle in (meta.get("observed") or {}).items():
                if handle and role in row["required"]:
                    placement=row["radius_arrow_point"] if role=="radius" else row["edge_band_h"]
                    handles[handle].add((row["road_side"],placement))
    return dict(runs=plans,shared_handles_requiring_review=sorted(h for h,v in handles.items() if len(v)>1))
