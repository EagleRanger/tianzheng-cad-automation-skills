"""Locate complete printed dimensions and expose seam cuts to the sheet layout workflow."""
from collections import defaultdict
from functools import lru_cache
import math
from pathlib import Path
import runpy


@lru_cache(maxsize=1)
def _geometry():
    return runpy.run_path(str(Path(__file__).resolve().parents[2]/"cad-check-review/scripts/annotation_clearance.py"))


def _rect(b):
    x,y,X,Y = b
    if not all(math.isfinite(n) for n in b) or not x < X or not y < Y:
        raise ValueError("Invalid ink envelope")
    return [[x,y],[X,y],[X,Y],[x,Y]]


def paper_view(handle, camera, window, frozen_layers, *, plotted=None, model="model", mm_to_pt=72/25.4):
    """Adapter for the existing top/WCS rectangular native camera and paper plot window."""
    if (camera.get("NonRectClipOn") or camera.get("PerspectiveOn") or camera.get("TwistAngle") != 0
            or camera.get("direction") != [0,0,1]):
        raise ValueError("Supply this viewport's native world_to_pt and actual clip_pt polygon")
    if plotted is None:
        if camera.get("Number") == -1 or type(camera.get("On")) is not bool:
            raise ValueError("Inactive-layout On is not a plot result; use the issued viewport binding")
        plotted = camera["On"]
    x,y=camera["paper"][:2]; scale=camera["CustomScale"]*mm_to_pt
    dx=camera["center"][0]+camera["target"][0];dy=camera["center"][1]+camera["target"][1]
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("Invalid viewport scale")
    px=(x-window[0])*mm_to_pt;py=(window[3]-y)*mm_to_pt
    w=camera["Width"]*mm_to_pt/2;h=camera["Height"]*mm_to_pt/2
    return dict(id=handle,model=model,on=plotted,frozen_layers=list(frozen_layers),
                world_to_pt=[[scale,0,px-dx*scale],[0,-scale,py+dy*scale]],
                page_box_pt=[0,0,(window[2]-window[0])*mm_to_pt,(window[3]-window[1])*mm_to_pt],
                clip_pt=_rect([px-w,py-h,px+w,py+h]))


def project(points, mapping):
    a,b,c=mapping[0];d,e,f=mapping[1]
    if not all(map(math.isfinite,(a,b,c,d,e,f))) or abs(a*e-b*d) == 0:
        raise ValueError("Invalid affine viewport projection")
    return [(a*p[0]+b*p[1]+c,d*p[0]+e*p[1]+f) for p in points]


def relation(points, clip, *, stroke=False, width=0):
    """Boundary touches remain candidates. Concave clips never certify a chord across a notch."""
    g=_geometry()
    primitive=g["part"](dict(kind="dimension_line" if stroke else "text",points=points,stroke=width))
    if not g["intersects"](primitive,clip):
        return "outside"
    if all(g["_inside"](p,clip.points) for p in primitive.points):
        if all(g["_segment_distance"](a,b,c,d)>width/2+1e-8 for a,b in g["_segments"](primitive)
               for c,d in g["_segments"](clip)):
            return "inside"
    return "boundary"


def _candidate(obj, vp, clip, page_bounds=None, *, whole=False):
    if type(obj["printed"]) is not bool or type(vp["on"]) is not bool or not isinstance(vp["frozen_layers"],list):
        raise ValueError("Unresolved native plot or viewport layer state")
    if obj["model"]!=vp["model"] or not vp["on"] or not obj["printed"] or obj["layer"] in vp["frozen_layers"]:
        return "suppressed", None
    page_bounds=page_bounds if page_bounds is not None else vp.get("page_box_pt")
    page_clip=None
    if page_bounds is not None:
        l,t,r,b=page_bounds;left,top,right,bottom=clip.bounds
        if not (l<=left and t<=top and r>=right and b>=bottom):
            page_clip=_geometry()["part"](dict(kind="symbol",points=_rect(page_bounds)))
    def within(points, **options):
        result=relation(points,clip,**options)
        if result=="outside" or page_clip is None:return result
        paper=relation(points,page_clip,**options)
        if paper=="outside":return paper
        return "inside" if result==paper=="inside" else "boundary"
    trans=vp["world_to_pt"]
    # The overall box must include text, arrows and extension/leader lines. A glyph box alone
    # cannot prove there is no mark in a neighbouring viewport.
    corners=_rect(obj["entity_box"])
    glyph_shapes=obj.get("glyph_polygons") or [_rect(b) for b in obj["glyph_boxes"]]
    for shape in glyph_shapes:corners.extend(shape)
    strokes=[]
    for path in obj.get("line_paths",[]):
        points=path["points"] if isinstance(path,dict) else path
        width=path.get("width_pt",obj.get("linework_width_pt")) if isinstance(path,dict) else obj.get("linework_width_pt")
        if width is not None and (not math.isfinite(width) or width<0):
            raise ValueError("Invalid printed line width")
        corners.extend(points)
        strokes.append((points,width))
    max_width=max((width or 0 for _,width in strokes),default=0)
    all_x,all_y=zip(*[(p[0],p[1]) for p in corners])
    envelope=project(_rect([min(all_x),min(all_y),max(all_x),max(all_y)]),trans)
    envelope_relation = within(envelope,width=max_width)
    if envelope_relation=="outside":
        return "outside", None
    glyphs=[within(project(shape,trans)) for shape in glyph_shapes]
    if glyphs and all(s=="inside" for s in glyphs):
        state="glyph_inside"
        if whole:
            measured_strokes = (obj.get("linework_complete") is True and "line_paths" in obj
                                and all(width is not None for _,width in strokes))
            if envelope_relation == "inside" or (measured_strokes and all(
                    within(project(path,trans), stroke=True, width=width) == "inside" for path,width in strokes)):
                state = "annotation_inside"
    elif any(s!="outside" for s in glyphs):
        state="glyph_boundary"
    else:
        state="possible_line_only" if glyph_shapes or obj.get("no_glyph_evidence") else "unknown_native_glyphs"
        if (state=="possible_line_only" and "line_paths" in obj and obj.get("linework_complete") is True
                and all(width is not None for _,width in strokes)):
            if not any(within(project(path,trans),stroke=True,width=width)!="outside" for path,width in strokes):
                return "outside",None
    xs,ys=zip(*envelope);left,top,right,bottom=clip.bounds
    if page_clip is not None:
        l,t,r,b=page_clip.bounds
        left,top,right,bottom=max(left,l),max(top,t),min(right,r),min(bottom,b)
    pad=max_width/2
    return state,[max(left,min(xs)-pad),max(top,min(ys)-pad),min(right,max(xs)+pad),min(bottom,max(ys)+pad)]


def _annotation_shape(obj, viewport, clip, page, mark):
    """Verify one occurrence. One window must contain its text and the dimension graphic together."""
    import fitz

    if mark.get("ink_state", "full") != "full" or mark.get("annotation_complete") is False:
        return False
    state, _ = _candidate(obj, viewport, clip, tuple(page.rect), whole=True)
    if state not in ("annotation_inside", "glyph_inside"):
        return False
    text_outline = mark.get("ink_outline_pt") or _rect(mark["box_pt"])
    if relation(text_outline, clip) != "inside":
        return False
    if state == "annotation_inside":
        return True
    if obj.get("linework_complete") is True and "line_paths" in obj and all(
            (p.get("width_pt",obj.get("linework_width_pt")) if isinstance(p,dict)
             else obj.get("linework_width_pt")) is not None for p in obj["line_paths"]):
        # The measured printable graphic itself crosses the window. A smaller
        # post-clip text or review box cannot turn that occurrence into a complete one.
        return False
    # Native extents can include an unprinted construction centre. In that case the
    # independent plot reader can locate the entire visible dimension including both ends.
    outline = mark.get("annotation_outline_pt")
    if mark.get("annotation_complete") is not True or not outline or relation(outline, clip) != "inside":
        return False
    geom = _geometry()
    boundary = geom["part"](dict(kind="symbol",points=outline))
    return (page.rect.contains(fitz.Rect(boundary.bounds)) and
            all(geom["_inside"](p, boundary.points) or any(geom["_point_segment"](p,a,b) <= 1e-8
                for a,b in geom["_segments"](boundary)) for p in text_outline))


def _edge_stations(a, b, ring):
    """Parameters where a finite projected route segment meets the actual clip boundary."""
    dx, dy = b[0]-a[0], b[1]-a[1]
    length2 = dx*dx+dy*dy
    for c,d in zip(ring, ring[1:]+ring[:1]):
        sx, sy = d[0]-c[0], d[1]-c[1]
        px, py = c[0]-a[0], c[1]-a[1]
        det = dx*sy-dy*sx
        if det:
            t = (px*sy-py*sx)/det
            u = (px*dy-py*dx)/det
            if 0 < t < 1 and 0 <= u <= 1:
                yield t
        elif length2 and px*dy == py*dx:
            for p in (c,d):
                t = ((p[0]-a[0])*dx+(p[1]-a[1])*dy)/length2
                if 0 < t < 1:
                    yield t


def _route_joints(route, clips):
    points = [tuple(_geometry()["_point"](p)) for p in route["points"]]
    if len(points) < 2:
        raise ValueError("A layout route needs two or more source points")
    runs = []
    station = 0.
    for a,b in zip(points,points[1:]):
        length = math.dist(a,b)
        if not length:
            continue
        cuts = {0.,1.}
        projections = []
        for sheet,vp,clip in clips:
            if vp["model"] != route["model"] or not vp["on"]:
                continue
            u,v = project([a,b],vp["world_to_pt"])
            rings = [list(clip.points)]
            if vp.get("page_box_pt"):
                rings.append(_rect(vp["page_box_pt"]))
            for ring in rings:
                cuts.update(_edge_stations(u,v,ring))
            projections.append((sheet,u,v,rings))
        stops = sorted(cuts)
        for lo,hi in zip(stops,stops[1:]):
            if hi-lo <= 1e-12:
                continue
            visible = set()
            for sheet,u,v,rings in projections:
                t = (lo+hi)/2
                p = (u[0]+t*(v[0]-u[0]),u[1]+t*(v[1]-u[1]))
                if all(_geometry()["_inside"](p,ring) or any(_geometry()["_point_segment"](p,x,y)<=1e-8
                       for x,y in zip(ring,ring[1:]+ring[:1])) for ring in rings):
                    visible.add(sheet)
            views = sorted(visible)
            if runs and runs[-1]["views"] == views:
                runs[-1]["end"] = station+hi*length
            else:
                runs.append(dict(start=station+lo*length,end=station+hi*length,views=views))
        station += length
    if not station:
        raise ValueError("A layout route needs a finite extent")
    return dict(id=route["id"], length=station, gaps=[r for r in runs if not r["views"]],
                overlaps=[r for r in runs if len(r["views"])>1])


def _layout_projection(inventory):
    """Find cuts in the proposed viewports. These are layout observations."""
    clips = [(sheet, v, _geometry()["part"](dict(kind="symbol", points=v["clip_pt"])))
             for sheet, viewports in inventory["views"].items() for v in viewports]
    if not clips or not inventory.get("drawing_sha256"):
        raise ValueError("Need the current saved scope and named viewports")
    rows = []
    seams = defaultdict(list)
    no_complete = []
    for obj in inventory.get("objects", ()):
        full, glyphs, cuts = [], [], []
        for sheet, vp, clip in clips:
            state, region = _candidate(obj, vp, clip, whole=True)
            site = dict(view=sheet, viewport=vp["id"])
            if state in ("annotation_inside", "glyph_inside"):
                glyphs.append(site)
            if state == "annotation_inside":
                full.append(site)
            elif state not in ("outside","suppressed"):
                cuts.append(dict(**site, candidate=state, region_pt=region))
        identity = dict(handle=obj["handle"], component=obj.get("component",0), role=obj["role"])
        rows.append(dict(**identity, full_glyph_candidates=glyphs, full_annotation_candidates=full, inspect=cuts))
        if not full:
            no_complete.append(identity)
        for cut in cuts:
            # A broad native bounding box alone is insufficient to recommend moving a seam.
            if cut["candidate"] == "glyph_boundary":
                seams[cut["view"], cut["viewport"]].append(dict(**identity, region_pt=cut["region_pt"],
                                                                complete_elsewhere=full))
    layout = [dict(view=view,viewport=viewport,cut_count=len(items),cuts=items)
              for (view,viewport),items in sorted(seams.items(), key=lambda p:(-len(p[1]),p[0]))]
    features = []
    for feature in inventory.get("layout_features", ()):
        complete, cut = [], []
        for sheet, vp, clip in clips:
            if vp["model"] != feature["model"] or not vp["on"]:
                continue
            points = project(feature["outline"], vp["world_to_pt"])
            state = relation(points,clip)
            if vp.get("page_box_pt") and state != "outside":
                paper = _geometry()["part"](dict(kind="symbol",points=_rect(vp["page_box_pt"])))
                paper_state = relation(points,paper)
                state = "outside" if paper_state == "outside" else "inside" if state == paper_state == "inside" else "boundary"
            if state == "inside":
                complete.append(dict(view=sheet, viewport=vp["id"]))
            elif state == "boundary":
                cut.append(dict(view=sheet, viewport=vp["id"]))
        features.append(dict(id=feature["id"], kind=feature["kind"], complete_in=complete, cut_in=cut))
    routes = [_route_joints(route,clips) for route in inventory.get("layout_routes", ())]
    return dict(status="PROJECTED_CANDIDATES_ONLY", drawing_sha256=inventory["drawing_sha256"], objects=rows,
                no_complete_candidate=no_complete, layout_seams=layout,layout_features=features,route_joints=routes)


def preflight(inventory):
    current = _layout_projection(inventory)
    if inventory.get("layout_options"):
        def metrics(result):
            return dict(route_coverage_checked=bool(result["route_joints"]),
                        route_gaps=[dict(route=r["id"],**gap) for r in result["route_joints"] for gap in r["gaps"]],
                        route_overlaps=[dict(route=r["id"],**overlap) for r in result["route_joints"] for overlap in r["overlaps"]],
                        dimensions_without_complete_candidate=len(result["no_complete_candidate"]),
                        features_without_complete_view=[f["id"] for f in result["layout_features"] if not f["complete_in"]],
                        features_at_seams=[f["id"] for f in result["layout_features"] if f["cut_in"]],
                        glyph_boundary_contacts=sum(s["cut_count"] for s in result["layout_seams"]))
        current["layout_comparison"] = {"current":metrics(current), "options":[]}
        for option in inventory["layout_options"]:
            result = _layout_projection({**inventory, "views":option["views"]})
            current["layout_comparison"]["options"].append(dict(option=option["id"], **metrics(result)))
    return current


def evidence_view(inventory, declared, view, mark, obj, page, clip_cache=None):
    """Look up only the viewport bearing a proposed full print witness."""
    if not inventory or inventory.get("drawing_sha256") is None:
        return None
    registered = declared.get(view, ())
    viewport_id = mark.get("viewport") or (registered[0] if len(registered)==1 else None)
    if viewport_id is None or viewport_id not in registered:
        return None
    matches = [vp for vp in inventory["views"].get(view, ()) if vp.get("id")==viewport_id]
    if len(matches) != 1:
        return None
    vp = matches[0]
    cache = {} if clip_cache is None else clip_cache
    key = (view, viewport_id)
    if key not in cache:
        cache[key] = _geometry()["part"](dict(kind="symbol",points=vp["clip_pt"]))
    if not _annotation_shape(obj, vp, cache[key], page, mark):
        return None
    return vp


def local_text_box(row, view, vp, inventory, obj):
    """Carry the native text search window into the viewport being inspected."""
    field = row.get("ink_search_box_pt")
    previous = inventory["views"].get(str(row["view"]), ())
    source_id = row.get("viewport") or (previous[0]["id"] if len(previous)==1 else None)
    if field is not None and row["view"] == view and source_id == vp["id"]:
        return field
    source = next((v for v in previous if v["id"] == source_id), None)
    if field is not None and source is not None:
        a,b,c = source["world_to_pt"][0]
        d,e,f = source["world_to_pt"][1]
        det = a*e-b*d
        if not det or not math.isfinite(det):
            return None
        corners = [((e*(x-c)-b*(y-f))/det,(a*(y-f)-d*(x-c))/det) for x,y in _rect(field)]
    else:
        corners = [p for shape in (obj.get("glyph_polygons") or [_rect(b) for b in obj["glyph_boxes"]]) for p in shape]
    if not corners:
        return None
    xs,ys = zip(*project(corners,vp["world_to_pt"]))
    # Subtracting survey-scale translations and reprojecting can move equal paper
    # coordinates a few floating-point units. This margin is numerical only.
    magnitudes = [1., *map(abs,xs), *map(abs,ys)]
    for frame in (source, vp):
        if frame:
            magnitudes.extend(abs(line[2]) for line in frame["world_to_pt"])
    margin = 8*math.ulp(max(magnitudes))
    return [min(xs)-margin,min(ys)-margin,max(xs)+margin,max(ys)+margin]


def layout_observations(review, roles):
    """Previously reported cropped text/linework goes to the sheet designer, with its print location."""
    return [dict(handle=str(m["handle"]), component=m.get("component",0), viewport=m.get("viewport"),
                 state=m["state"], box_pt=m.get("box_pt"))
            for m in review.get("peer_ink", ())
            if m.get("handle") and (not m.get("role") or m["role"] in roles)
            and m.get("state") in ("glyph_fragment","line_fragment")]


def scope_problem(inventory,version,views,declared,model_handles,phase_roles):
    """Check an explicitly requested layout inventory. An optional peer is not needed to prove a full mark."""
    if not inventory or inventory.get("drawing_sha256") != version:
        return "missing_same_save_viewport_inventory"
    for view in views:
        ids = [v["id"] for v in inventory.get("views", {}).get(view, ())]
        if not ids or len(ids) != len(set(ids)) or set(ids) != set(declared.get(view, ())):
            return "incomplete_viewport_identity_scope"
    objects = [(str(o["handle"]),o.get("component",0)) for o in inventory["objects"] if o["role"] in phase_roles]
    if len(objects) != len(set(objects)) or not model_handles <= set(objects):
        return "incomplete_model_annotation_scope"
    return None


def page_visibility(inventory,view,page,review,owners,credited_marks,phase_roles,rechecks=()):
    """Compatibility reader for a single sheet. Final coverage is aggregated by issued_coverage."""
    declared = {view:[vp["id"] for vp in inventory["views"][view]]}
    objects = {(str(o["handle"]),o.get("component",0)):o for o in inventory["objects"] if o["role"] in phase_roles}
    found = set()
    locations = []
    for mark in review.get("marks", ()):
        obj = (str(mark["handle"]),mark.get("component",0))
        if obj in credited_marks and obj in objects:
            v = evidence_view(inventory,declared,view,mark,objects[obj],page)
            if v:
                locations.append(dict(handle=obj[0],component=obj[1],viewport=v["id"],state="full"))
                found.add(obj)
    missing = (set(credited_marks) | set(owners)) - found
    return {"verified":not missing, "locations":locations, "layout_observations":layout_observations(review,phase_roles),
            "issues":[dict(handle=h,component=c,state="no_full_witness_here") for h,c in sorted(missing)]},missing
