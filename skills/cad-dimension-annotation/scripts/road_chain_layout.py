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
