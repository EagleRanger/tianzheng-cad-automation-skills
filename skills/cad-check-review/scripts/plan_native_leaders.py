"""Plan a bounded array of native leader edits from one inspect receipt.

This is placement math, not engineering-source inference. The caller supplies
qualified source identities and sheet-specific sizes. Unknowns remain pending.
No CAD calls, screenshots, DWG scans, or writes occur in this module.
"""
import argparse
import json
import math
from functools import lru_cache
import runpy
from pathlib import Path
from annotation_clearance import Choice, choose, clip_visible, components, contact, native_crown_outline, part, _segments, _segment_distance

ROLES = {"coord3-model": (0, 1, 2), "leader4-paper": (2, 0, 1), "leader4-model": (2, 0, 1), "index-paper": (2, 1, 0)}


def paper(p, vp):
    x, y = p[0] - vp["target"][0], p[1] - vp["target"][1]
    c, s = math.cos(vp["twist"]), math.sin(vp["twist"])
    return [vp["center"][0] + vp["scale"] * (c*x-s*y-vp["view_center"][0]),
            vp["center"][1] + vp["scale"] * (s*x+c*y-vp["view_center"][1]), 0]


@lru_cache(maxsize=1)
def _coordinate_checker():
    return runpy.run_path(str(Path(__file__).resolve().parents[2]/"tianzheng-coordinate-annotation/scripts/coordinate_controls.py"))


@lru_cache(maxsize=1)
def _elbow_checker():
    # The same projected-ray implementation is used by native readback.
    path = Path(__file__).resolve().parents[2] / "tianzheng-coordinate-annotation/scripts/check_leader_angle.py"
    return runpy.run_path(str(path))["check_leader_angle"]


def _elbow_result(anchor, elbow, bearing):
    first = math.dist(anchor[:2], elbow[:2])
    second = math.dist(bearing[:2], elbow[:2])
    if first * second < 1e-12 or not all(math.isfinite(n) for p in (anchor, elbow, bearing) for n in p):
        raise ValueError("DEGENERATE_OR_NONFINITE")
    return _elbow_checker()(anchor[:2], elbow[:2], bearing[:2])


def angle(anchor, elbow, bearing):
    """Compatibility entry for callers requesting the measured angle only."""
    return _elbow_result(anchor, elbow, bearing)["angle_degrees"]


def inside(p, box):
    return box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3]


def valid_box(box):
    return (len(box) == 4 and all(math.isfinite(n) for n in box)
            and box[0] <= box[2] and box[1] <= box[3])


def segment_hits_box(a, b, box):
    # Liang-Barsky, in sheet coordinates. Only explicit hard obstacles qualify.
    lo, hi = 0., 1.
    dx, dy = b[0]-a[0], b[1]-a[1]
    for p, q in ((-dx, a[0]-box[0]), (dx, box[2]-a[0]),
                 (-dy, a[1]-box[1]), (dy, box[3]-a[1])):
        if abs(p) < 1e-12:
            if q < 0: return False
        elif p < 0: lo = max(lo, q/p)
        else: hi = min(hi, q/p)
        if lo > hi: return False
    return True


def index_stem_hits(boxes,circles,anchor,elbow,gap=1.0):
    # The bearing and divider share their baseline by design. Only test the
    # incoming leg against captions and text outside the native index circle.
    for x0,y0,x1,y1 in boxes:
        if any(math.hypot((x0+x1)/2-cx,(y0+y1)/2-cy)<=radius for cx,cy,radius in circles):
            continue
        if segment_hits_box(anchor,elbow,(x0-gap,y0-gap,x1+gap,y1+gap)):
            return True
    return False


def _display_collision(boxes, circles, hard_boxes, hard_segments, bounds):
    """Use measured paper geometry. Boundary segments constrain text and circles."""
    for x0, y0, x1, y1 in boxes:
        box = (x0, y0, x1, y1)
        if bounds and not (inside(box[:2], bounds) and inside(box[2:], bounds)):
            return True
        if any(not (x1 < ox0 or ox1 < x0 or y1 < oy0 or oy1 < y0) for ox0, oy0, ox1, oy1 in hard_boxes):
            return True
        if any(segment_hits_box(a, b, box) for a, b in hard_segments):
            return True

    for x, y, radius in circles:
        if bounds and not (inside((x-radius, y-radius), bounds) and inside((x+radius, y+radius), bounds)):
            return True
        for x0,y0,x1,y1 in hard_boxes:
            if math.hypot(x-min(max(x, x0), x1), y-min(max(y, y0), y1)) <= radius:
                return True
        for a,b in hard_segments:
            dx, dy = b[0]-a[0], b[1]-a[1]
            t = min(1.0, max(0., ((x-a[0])*dx + (y-a[1])*dy)/(dx*dx+dy*dy)))
            if math.hypot(x-a[0]-t*dx, y-a[1]-t*dy) <= radius:
                return True
    return False


def _shift_display(boxes, circles, old_elbow, old_end, elbow, end):
    # Preserve offsets to the measured native end. For opposite-side candidates
    # reflect the envelope only. Native output supplies the actual post-move geometry.
    direction = 1 if (old_end[0]-old_elbow[0])*(end[0]-elbow[0]) >= 0 else -1
    dx = end[0] - direction*old_end[0]
    dy = end[1] - old_end[1]
    moved_boxes = []
    for x0, y0, x1, y1 in boxes:
        left, right = sorted((direction*x0+dx, direction*x1+dx))
        moved_boxes.append((left, y0+dy, right, y1+dy))
    return moved_boxes, [(direction*x+dx, y+dy, radius) for x,y,radius in circles]


def plan_elevation(native, request, donors):
    source = request.get("source", {})
    if source.get("state") != "active" or not source.get("feature_id") or not source.get("evidence"):
        return None, "PENDING_ELEVATION_SOURCE"
    donor = donors.get(str(request.get("donor_handle", "")).upper())
    if (not donor or native["rxclass"] != "TDbSymbElevation" or donor["rxclass"] != native["rxclass"]
            or donor["handle"] == native["handle"] or donor["owner"] != native["owner"]
            or donor["viewport"]["handle"] != native["viewport"]["handle"] or not request.get("donor_evidence")):
        return None, "PENDING_SAME_SPACE_APPROVED_DONOR"
    role = request.get("drawing_role", native.get("drawing_role"))
    donor_role = donor.get("drawing_role", request.get("donor_drawing_role"))
    if (role not in ("plan","section") or donor_role != role
            or native.get("drawing_role",role)!=role or request.get("donor_drawing_role",role)!=role):
        return None, "PENDING_SAME_DRAWING_ROLE_DONOR"
    reference = donor.get("elevation_attachment") or {}
    old = native.get("elevation_attachment") or {}
    if "vector_h" not in reference:
        return None, "PENDING_RENDERED_DONOR_TRIANGLE_AND_TEXT"
    limit = request["max_attachment_error_h"]
    tip = request["expected_tip"]
    tip_index = request["tip_index"]
    if not isinstance(tip_index, int) or not 0 <= tip_index < len(native["grips"]):
        return None, "PENDING_ELEVATION_TIP_ROLE"
    if (not math.isfinite(limit) or limit < 0 or len(tip)!=3 or not all(map(math.isfinite,tip))
            or math.dist(tip,native["grips"][tip_index]) > 1e-6
            or request["expected_value"] != native["properties"]["Text"]):
        return None, "PENDING_ELEVATION_SOURCE_CHANGED"
    if old.get("tip_index") == tip_index and "vector_h" in old and math.dist(old["vector_h"],reference["vector_h"]) <= limit:
        return None, "KEEP_ACCEPTED_GEOMETRY"
    if "vector_h" not in old and not request.get("detached_visual_evidence"):
        return None, "PENDING_DETACHED_TARGET_EVIDENCE"
    def baseline(obj):
        return dict(rxclass=obj["rxclass"],layer=obj["layer"],expected_grips=obj["grips"],expected_properties=obj["properties"])
    action = dict(baseline(native),handle=native["handle"],source=source,operation="restore_elevation",
                  viewport=native["viewport"]["handle"],donor_handle=donor["handle"],expected_donor=baseline(donor),
                  drawing_role=role,donor_drawing_role=donor_role,donor_evidence=request["donor_evidence"],donor_tip_index=reference["tip_index"],tip_index=tip_index,
                  expected_tip=tip,expected_value=request["expected_value"],max_attachment_error_h=limit)
    return action, None


def plan_one(native, request, alternatives=None):
    source = request.get("source", {})
    state = source.get("state")
    common = {k: native[k] for k in ("handle", "rxclass", "layer", "profile")}
    common.update(viewport=native["viewport"]["handle"], expected_grips=native["grips"],
                  expected_properties=native["properties"], source=source)
    if not source.get("feature_id") or not source.get("evidence"):
        return None, "SOURCE_EVIDENCE_REQUIRED"
    if state == "cancelled":
        if request.get("operation") != "delete_cancelled": return None, "CANCELLED_DELETE_INSTRUCTION_REQUIRED"
        common["operation"] = "delete_cancelled"
        return common, None
    if state != "active": return None, "SOURCE_PENDING_BEFORE_PLACEMENT"
    tolerance = source.get("tolerance")
    if (not source.get("handle") or not source.get("layer")
            or not isinstance(tolerance, (int, float))
            or not math.isfinite(tolerance) or not 0 <= tolerance <= .1):
        return None, "QUALIFIED_SOURCE_IDENTITY_REQUIRED"
    if native["profile"] not in ROLES or not native.get("joint", {}).get("native_segments_verified"):
        return None, "NATIVE_ROLE_NOT_VERIFIED"
    if native["profile"]=="coord3-model" and request.get("control_target") is not None:
        target=request["control_target"]
        checker=_coordinate_checker()
        if checker["qualify"](target)!="qualified" or target.get("view")!=native["viewport"]["handle"] or not target.get("point"):
            return None, "COORDINATE_CONFIRM_SETTING_OUT_CONTROL"
        cross=native["grips"][0][:2]
        order=request.get("axis_order")
        if order not in ("XY","YX"):
            return None, "COORDINATE_AXIS_ORDER_REQUIRED"
        target_xy=target["point"][:2]
        expected=target_xy if order=="XY" else target_xy[::-1]
        values=[native["properties"].get(k) for k in ("XValue","YValue")]
        if len(target_xy)!=2 or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in (*target_xy,*cross)):
            return None, "COORDINATE_SOURCE_OR_CROSS_UNREAD"
        try:
            actual=[float(v) for v in values]
        except (TypeError,ValueError):
            return None, "COORDINATE_NATIVE_VALUES_UNREAD"
        if (math.dist(cross,target_xy)>tolerance or not all(map(math.isfinite,actual))
                or max(abs(a-b) for a,b in zip(actual,expected))>tolerance):
            return None, "COORDINATE_VALUE_CHANGE_USE_TYPED_RECIPE"
    if request.get("mode", "elbow") != "elbow": return None, "STRAIGHT_OR_MULTI_SOURCE_USE_TYPED_RECIPE"
    roles, vp = ROLES[native["profile"]], native["viewport"]
    p, e, b = [native["grips"][i] for i in roles]
    if native["profile"].endswith("-model"): p, e, b = [paper(q, vp) for q in (p, e, b)]
    moved = False
    if request.get("target_world") is not None:
        target = paper(request["target_world"], vp)
        moved = math.dist(p, target) > 1e-6
        if moved and native["profile"] == "coord3-model":
            return None, "COORDINATE_VALUE_CHANGE_USE_TYPED_RECIPE"
        p = target
    index_circle = (native["profile"]=="index-paper" and len(native["grips"])==5 and
                    request.get("index_mark_inside_circle") is True and
                    (native.get("paper_collision") or {}).get("circles"))
    check_text = (native["rxclass"] == "TDbSymbCoord" or "text_rows" in request or
                  request.get("text_alignment") == "flush" or
                  not index_circle and native["properties"].get("AlignType") == "末端对齐")
    fit = native.get("text_fit")
    display = native.get("paper_display") or {}
    boxes = display.get("boxes") or (fit or {}).get("paper_boxes", [])
    circles = display.get("circles", [])
    obstacles = [o for o in request.get("obstacles", []) if o.get("role") == "hard"]
    if any("box" not in o and "segment" not in o for o in obstacles):
        return None, "PENDING_PROJECT_OBSTACLE_GEOMETRY"
    hard = [o["box"] for o in obstacles if "box" in o]
    segments = [o["segment"] for o in obstacles if "segment" in o]
    bounds = request.get("allowed_sheet_box")
    if (any(not valid_box(box) for box in hard + boxes) or bounds is not None and not valid_box(bounds)
            or any(len(pair) != 2 or any(len(point) != 2 or not all(map(math.isfinite,point)) for point in pair)
                   or math.dist(*pair) == 0 for pair in segments)
            or any(len(circle) != 3 or not all(map(math.isfinite,circle)) or circle[2] <= 0 for circle in circles)):
        return None, "INVALID_PROJECT_BOUNDS"
    if segments and (display.get("complete") is not True or not boxes
                     or native["profile"] == "index-paper" and not circles):
        return None, "PENDING_NATIVE_DISPLAY_GEOMETRY"
    if hard:
        common["hard_boxes"] = hard
    if segments:
        common["hard_segments"] = segments
    if bounds:
        common["allowed_sheet_box"] = bounds
    if check_text:
        if not isinstance(fit, dict) or not isinstance(fit.get("pass"), bool):
            return None, "PENDING_NATIVE_PAPER_TEXT_FIT"
        if "text_rows" in request and (request["text_rows"] != fit["groups"] or request.get("text_labels") != fit["labels"]):
            return None, "PENDING_TEXT_PART_IDENTITY_CHANGED"
        common.update(text_rows=fit["groups"], text_labels=fit["labels"])
        if not fit["pass"] and native["joint"].get("status") == "PASS" and not moved:
            old_length = math.dist(e[:2], b[:2])
            width = float(fit["widest"])
            tolerance = float(fit["tolerance"])
            if not math.isfinite(width) or not width > old_length + tolerance:
                return None, "PENDING_NATIVE_LINE_END_ALIGNMENT"
            # Extend only the free end. Source, elbow, text size, and side stay protected.
            sign = 1 if b[0] > e[0] else -1
            tip = [e[0] + sign * width, e[1], 0]
            if any(abs(row[2]) > tolerance for row in fit["rows"]):
                return None, "PENDING_NATIVE_LINE_END_ALIGNMENT"
            limit = request.get("max_bearing_paper", 0)
            max_leader = request.get("max_leader_paper", 0)
            if not math.isfinite(limit) or not math.isfinite(max_leader) or width > limit or math.dist(p[:2],e[:2]) > max_leader:
                return None, "NO_BOUNDED_EXTENSION"
            moved_boxes, moved_circles = _shift_display(boxes, circles, e, b, e, tip)
            if native["profile"]=="index-paper" and index_stem_hits(moved_boxes,moved_circles,p,e):
                return None,"INDEX_CAPTION_ON_OWN_LEG"
            if ((bounds and not inside(tip, bounds)) or any(segment_hits_box(e, tip, ob) for ob in hard)
                    or _display_collision(moved_boxes, moved_circles, hard, segments, bounds)):
                return None, "EXTENSION_CONFLICT_CHECK_LOCAL_LAYOUT"
            common.update(operation="extend_bearing", elbow_paper=e,bearing_paper=tip,max_anchor_move=0,
                          max_leader_paper=max_leader,max_bearing_paper=limit)
            return common, None
    index_profile=native["profile"]=="index-paper"
    self_gap=float(request.get("index_caption_gap_mm",1.0)) if index_profile else 0
    if not math.isfinite(self_gap) or self_gap<0:return None,"INVALID_INDEX_GAP"
    if (native["joint"].get("status") == "PASS" and not moved and not request.get("reposition")
            and not (index_profile and index_stem_hits(boxes,circles,p,e,self_gap))
            and not _display_collision(boxes, circles, hard, segments, bounds)):
        return None, "KEEP_ACCEPTED_GEOMETRY"
    if native["profile"]=="leader4-model":
        return None, "PENDING_VERIFIED_EXTENSION_ONLY"
    # Size and allowed extents are supplied from this project's actual sample.
    lengths = request.get("leader_lengths_paper", [])
    bar = request.get("bar_length_paper", 0)
    if check_text:
        bar = max(bar, fit["widest"])
    max_leader, max_bar = request.get("max_leader_paper", 0), request.get("max_bearing_paper", 0)
    sizes = [*lengths, bar, max_leader, max_bar]
    if (not lengths or not all(math.isfinite(n) for n in sizes)
            or any(n <= 0 or n > max_leader for n in lengths) or not 0 < bar <= max_bar):
        return None, "PROJECT_SIZE_REQUIRED"
    candidates = []
    for rank, slanted in enumerate((False, True) if request.get("allow_obtuse_fallback") else (False,)):
        for length in lengths:
            for vertical in (-1, 1):
                for side in (-1, 1):
                    diagonal = length/math.sqrt(2) if slanted else 0
                    ee = [p[0]+side*diagonal, p[1]+vertical*(diagonal if slanted else length), 0]
                    bb = [ee[0]+side*bar, ee[1], 0]
                    joint = _elbow_result(p, ee, bb)
                    if not joint["ok"]: continue
                    deg = joint["angle_degrees"]
                    if bounds and not all(inside(q, bounds) for q in (ee, bb)): continue
                    if any(segment_hits_box(p, ee, box) or segment_hits_box(ee, bb, box) for box in hard): continue
                    candidate_boxes, candidate_circles = _shift_display(boxes, circles, e, b, ee, bb)
                    if index_profile and index_stem_hits(candidate_boxes,candidate_circles,p,ee,self_gap):continue
                    if _display_collision(candidate_boxes, candidate_circles, hard, segments, bounds): continue
                    # Near placement first within the preferred 90-degree family.
                    cost = math.dist(ee, e) + math.dist(bb, b)
                    candidates.append((rank, cost, ee, bb, deg))
    if not candidates: return None, "NO_BOUNDED_CANDIDATE"
    def action(entry):
        _,_,ee,bb,deg=entry
        result=dict(common,elbow_paper=ee,bearing_paper=bb,max_anchor_move=request.get("max_anchor_move",0),
                    max_leader_paper=max_leader,max_bearing_paper=max_bar,planned_angle=deg)
        if "target_world" in request:
            result["target_world"]=request["target_world"]
        return result
    candidates.sort(key=lambda entry:(entry[0],entry[1]))
    if alternatives is not None:
        alternatives.extend((entry[:2],action(entry)) for entry in candidates)
    return action(candidates[0]),None


def display_parts(native, family, require_text=True):
    display=native.get("paper_collision") or {}
    if not display.get("complete") or require_text and not display.get("text"):
        raise ValueError("PENDING_NATIVE_COLLISION_DISPLAY")
    result=[dict(kind="text",points=shape) for shape in display["text"]]
    mark=native.get("grips",[])
    anchor=mark[2][:2] if native.get("profile")=="index-paper" and len(mark)==5 else None
    result.extend(dict(kind="anchor_symbol" if anchor and math.dist(anchor,c[:2])<1e-5 else "symbol",circle=c)
                  for c in display.get("circles",[]))
    elevation_tip=None
    if family=="elevation" and mark and "viewport" in native:
        elevation_tip=paper(mark[0],native["viewport"])[:2] if native.get("owner")!=native["viewport"]["owner"] else mark[0][:2]
    result.extend(dict(kind="anchor_symbol" if elevation_tip and any(math.dist(elevation_tip,x[:2])<1e-5 for x in p)
                       else "symbol",points=p,
                       **({"family":"radius_arrow"} if family=="radius" else {}))
                  for p in display.get("triangles",[]))
    stroke="dimension_line" if family in {"length","radius","angle","width","linear","cross_width","included_angle_deg","arc_length","station_length"} else "leader"
    result.extend(dict(kind=stroke,points=s,stroke=2*display.get("stroke_error",0)+display.get("stroke_width_mm",0))
                  for s in display.get("segments",[]) if math.dist(s[0][:2],s[1][:2])>1e-8)
    return result


def scope_from_visible_inventory(receipt, specification):
    """Keep only actual visible native shapes from the requested layout viewport."""
    fixed={}
    inventories={r["inventory"]["handle"]:r["inventory"] for r in receipt["rows"]
                 if r.get("status")=="INSPECTED_VISIBLE"}
    qualifications={}
    requests=specification.get("requests",[])
    for handle,policy in specification["views"].items():
        inventory=inventories[handle]
        roles=policy.get("roles",{})
        families=policy.get("families",{})
        bounds=inventory["bounds"]
        blockers=[]
        unresolved=[item for item in inventory["excluded"] if item["state"].startswith("PENDING")]
        by_handle={}
        movable={r["handle"] for r in requests if handle in r["required_views"]}
        for item in inventory["admitted"]:
            h=item["handle"]
            if roles.get(h)=="background":continue
            family=families.get(h,"")
            ink_required=roles.get(h) not in ("boundary","leader","dimension_line")
            try:
                if roles.get(h)=="crown":
                    outline,_=native_crown_outline(item.get("paper_collision") or {})
                    shapes=[outline]
                else:
                    shapes=display_parts(item,family,require_text=ink_required)
            except (KeyError,TypeError,ValueError) as error:
                unresolved.append(dict(handle=h,reason=str(error)))
                continue
            if roles.get(h) in ("leader","boundary","dimension_line"):
                for shape in shapes:
                    if shape["kind"]=="leader":shape["kind"]=roles[h]
            clipped=[p for shape in shapes for p in clip_visible(shape,bounds)]
            if not clipped:continue
            by_handle[h]=clipped
            if h not in movable:
                blockers.append(dict(id=h,parts=clipped,family=family))
        fixed[handle]=dict(complete=not unresolved,bounds=bounds,clearance=policy["clearance"],
            free_crossings=policy.get("free_crossings",True),fixed=blockers,visible_native_handles=sorted(by_handle),
            leader_clearance_pairs=policy.get("leader_clearance_pairs",[]))
        qualifications[handle]=dict(admitted=sorted(by_handle),excluded=inventory["excluded"],unresolved=unresolved)
    return dict(requests=requests,views=fixed,visibility=qualifications,
                actual_view_receipt=dict(document=receipt["document"],host_pid=receipt["host_pid"],job_id=receipt["job_id"]))


def collision_views(scope,allow_incomplete=False):
    views={}
    fixed={}
    for view,data in scope["views"].items():
        margin=data["clearance"]
        bounds=data["bounds"]
        if ((data.get("complete") is not True and not allow_incomplete) or not valid_box(bounds) or
                not math.isfinite(margin) or margin<0):
            raise ValueError("PENDING_COLLISION_VIEW_INVENTORY: "+view)
        touches={tuple(pair) for pair in data.get("unchanged_anchor_contacts",())}
        if any(len(pair)!=2 for pair in touches):raise ValueError("Unqualified source contact")
        views[view]={"clearance":margin,"bounds":bounds,"free_crossings":data.get("free_crossings",True),
                     "unchanged_anchor_contacts":touches}
        objects={}
        for obj in data.get("fixed",[]):
            handle=str(obj["id"]).upper()
            if handle in objects or not obj["parts"]:
                raise ValueError("Duplicate or empty fixed paper object")
            objects[handle]=tuple(part(p,obj.get("family","")) for p in obj["parts"])
        pairs={}
        movable={r["handle"].upper() for r in scope.get("requests",[]) if view in r["required_views"]}
        for pair in data.get("leader_clearance_pairs",[]):
            leader,peer=pair["leader"].upper(),pair["fixed"].upper()
            gap=pair.get("min_gap_mm",0)
            if (leader not in movable or peer in movable or (leader,peer) in pairs or not math.isfinite(gap)
                    or gap<0 or not any(p.kind=="dimension_line" for p in objects.get(peer,()))):
                raise ValueError("指定坐标外引与已定尺寸线缺同幅对象或实线部件："+view)
            pairs[leader,peer]=gap
        views[view]["leader_clearance_pairs"]=pairs
        fixed[view]=objects
    return views,fixed


def forecast_parts(native,request,action,raw):
    roles=ROLES[native["profile"]]
    old=[native["grips"][i] for i in roles]
    if native["profile"].endswith("-model"):
        old=[paper(p,native["viewport"]) for p in old]
    p,e,b=[xy[:2] for xy in old]
    new_p=paper(action["target_world"],native["viewport"])[:2] if action.get("target_world") else p
    ee,bb=action["elbow_paper"][:2],action["bearing_paper"][:2]
    side=1 if (b[0]-e[0])*(bb[0]-ee[0])>=0 else -1
    def match(a,b,origin,target):
        if math.dist(b,origin)<math.dist(a,origin):
            a,b=b,a
        if math.dist(a,origin)>=1e-5:
            return False
        u=(b[0]-origin[0],b[1]-origin[1])
        v=(target[0]-origin[0],target[1]-origin[1])
        return (u[0]*v[0]+u[1]*v[1]>0 and
                abs(u[0]*v[1]-u[1]*v[0])<=1e-7*math.hypot(*u)*math.hypot(*v))
    def move_xy(a,root):
        return [side*(a[0]-root[0])+bb[0],a[1]-root[1]+bb[1]]
    def move_anchor(a):
        return [a[0]+new_p[0]-p[0],a[1]+new_p[1]-p[1]]
    saw=set()
    result=[]
    for value in raw:
        new=dict(value)
        if "circle" in value:
            x,y,r=value["circle"]
            cen=move_anchor([x,y]) if math.dist((x,y),p)<=r+1e-5 else move_xy([x,y],b)
            new["circle"]=(*cen,r)
        else:
            points=[a[:2] for a in value["points"]]
            if value["kind"]=="leader":
                x,y=points
                if match(x,y,e,p):
                    points=[new_p,ee]
                    saw.add("ray")
                elif match(x,y,e,b):
                    points=[ee,bb]
                    saw.add("bearing")
                elif native["profile"]=="coord3-model":
                    points=list(map(move_anchor,points))
                else:
                    points=[move_xy(a,b) for a in points]
            else:
                points=[move_xy(a,b) for a in points]
            new["points"]=points
        result.append(part(new,request["family"]))
    if saw!={"ray","bearing"}:
        raise ValueError("PENDING_UNVERIFIED_NATIVE_RAYS")
    return tuple(result)


def finite_line_gap(leader_parts, dimension_parts):
    """Finite centreline distance less both printed half-widths, in the same paper units."""
    gaps=( _segment_distance(p,q,r,s)-(a.stroke+b.stroke)/2
           for a in leader_parts if a.kind=="leader" for b in dimension_parts if b.kind=="dimension_line"
           for p,q in _segments(a) for r,s in _segments(b))
    return min(gaps,default=None)


def saved_coordinate_pairs(required, record, view, version):
    """Check the requested finite printed lines and true coordinate against the original sheet scope."""
    from cad_saved_file import verify
    if not required or record.get("drawing_sha256")!=version or record.get("code")!=view:
        raise ValueError("坐标避线复核版次或图号不符")
    ref=record["artifact"]
    if not verify(ref["path"],ref["sha256"])["matches"]:
        raise ValueError("坐标实印或编辑图面的依据已改变")
    objects=record["objects"]
    findings=[]
    for pair in required:
        leader,peer=pair["leader"],pair["fixed"]
        a,b=objects[leader],objects[peer]
        threshold=pair.get("min_gap_mm",0)
        if not math.isfinite(threshold) or threshold<0 or leader==peer:
            raise ValueError("坐标避线对象或净距无效")
        if (a.get("native_type")!="TDbSymbCoord" or a.get("anchor")!=pair["anchor"]
                or a.get("xy")!=pair["xy"] or len(pair["anchor"])<2 or len(pair["xy"])!=2):
            raise ValueError("真实测点或原生坐标值不符")
        for obj,kind in ((a,"leader"),(b,"dimension_line")):
            parts=obj["parts"]
            if not parts or any(p["kind"]!=kind or "stroke" not in p for p in parts):
                raise ValueError("须给同一图位两对象实际有限线迹及笔宽")
        gap=finite_line_gap([part(p) for p in a["parts"]],[part(p) for p in b["parts"]])
        findings.append(dict(leader=leader,fixed=peer,gap_mm=gap,required_mm=threshold,
                             clear=gap is not None and gap>0 and gap>=threshold))
    return {"status":"MATCH" if all(r["clear"] for r in findings) else "CROSSING","pairs":findings}


def _contacts(a,b,view,left=None,right=None):
    pairs=view.get("leader_clearance_pairs",{})
    if (left,right) in pairs or (right,left) in pairs:
        forward=(left,right) in pairs
        gap=finite_line_gap(a,b) if forward else finite_line_gap(b,a)
        required=pairs[(left,right) if forward else (right,left)]
        if gap is None or gap<=0 or gap<required:
            return "coordinate_leader","fixed_dimension_stroke"
    contacts=view.get("unchanged_anchor_contacts",())
    if (left,right) in contacts and all(p.kind=="boundary" for p in b):
        a=tuple(p for p in a if p.kind!="anchor_symbol")
    if (right,left) in contacts and all(p.kind=="boundary" for p in a):
        b=tuple(p for p in b if p.kind!="anchor_symbol")
    return contact(a,b,view["clearance"],view["free_crossings"])


def _within_sheet(parts,view):
    bounds=view["bounds"]
    return all(inside(p.bounds[:2],bounds) and inside(p.bounds[2:],bounds)
               for p in parts if p.kind in {"text","symbol","anchor_symbol"})


def _fixed_clashes(observation,fixed,views,owner):
    return sorted({f"{v}/{h}:{hit[0]}-{hit[1]}"
                   for v,parts in observation.items()
                   for h,obstacle in fixed[v].items() if h!=owner
                   if (hit:=_contacts(parts,obstacle,views[v],owner,h))})


def build_joint(receipt, scope, job_id):
    """Use measured native footprints and shared local search before publishing a probe."""
    limit=scope.get("search_limit",20000)
    if not isinstance(limit,int) or limit<1:
        raise ValueError("Invalid local placement search limit")
    if receipt.get("module_version")!="20261127.1":
        raise ValueError("PENDING_EXACT_COLLISION_INSPECT_VERSION")
    view_receipt=scope.get("actual_view_receipt")
    if view_receipt and (view_receipt["document"]!=receipt["document"] or view_receipt["host_pid"]!=receipt["host_pid"]):
        raise ValueError("VISIBLE_INVENTORY_DOCUMENT_OR_HOST_CHANGED")
    native_by_key={}
    for row in receipt["rows"]:
        if not row.get("native"):continue
        n=row["native"]
        key=(n["handle"].upper(),n["viewport"]["handle"].upper())
        if key in native_by_key:
            raise ValueError("Duplicate native observation")
        native_by_key[key]=n
    incomplete_views={v for v,data in scope["views"].items() if data.get("complete") is not True}
    expanded={}
    for v,definition in scope["views"].items():
        objects=list(definition.get("fixed",[]))
        for target in definition.get("inspect_fixed",()):
            h=str(target["id"]).upper()
            family=target["family"]
            try:
                geometry=display_parts(native_by_key[h,v],family)
            except (KeyError,TypeError,ValueError):
                incomplete_views.add(v)
            else:
                objects.append(dict(id=h,family=family,parts=geometry))
        expanded[v]=dict(definition,fixed=objects)
    scope=dict(scope,views=expanded)
    views,fixed=collision_views(scope,allow_incomplete=True)
    options,old,records,pending={}, {}, {}, []
    in_scope=[]
    for request in scope["requests"]:
        h=request["handle"].upper()
        required=set(request["required_views"])
        if h in records or not required or not required<=views.keys():
            raise ValueError("Incomplete or duplicate annotation scope")
        records[h]=dict(family=request["family"],views=sorted(required))
        if view_receipt and any(h not in scope["views"][v]["visible_native_handles"] for v in required):
            pending.append(dict(handle=h,reason="NOT_VISIBLE_IN_ACTUAL_VIEWPORT",views=sorted(required)))
            continue
        in_scope.append(request)
        try:
            observed={v:native_by_key[h,v] for v in sorted(required)}
            raw={v:display_parts(n,request["family"]) for v,n in observed.items()}
            old[h]={v:tuple(part(p,request["family"]) for p in raw[v]) for v in raw}
        except (KeyError,TypeError,ValueError) as error:
            incomplete_views|=required
            pending.append(dict(handle=h,reason="PENDING_MISSING_NATIVE_FOOTPRINT",detail=str(error)))
            continue
        if len(required)>1:
            for v in required:fixed[v][h]=old[h][v]
            pending.append(dict(handle=h,reason="PENDING_MULTI_VIEW_NATIVE_MOVE",views=sorted(required)))
            continue
        v=next(iter(required))
        n=observed[v]
        options[h]=[]
        if request.get("operation") or request.get("target_world") is not None:
            pending.append(dict(handle=h,reason="PENDING_TYPED_SOURCE_OR_TOPOLOGY_WRITE"))
            continue
        alternatives=[]
        qualified=dict(request,allowed_sheet_box=views[v]["bounds"])
        root,reason=plan_one(n,qualified,alternatives)
        if reason=="KEEP_ACCEPTED_GEOMETRY":
            options[h].append(Choice((0,0,0),None,old[h]))
            if request.get("allow_move_for_joint"):
                root,_=plan_one(n,dict(qualified,reposition=True),alternatives)
        if root and not alternatives:
            alternatives=[((0,0),root)]
        try:
            for rank,action in alternatives:
                geometry={v:forecast_parts(n,request,action,raw[v])}
                options[h].append(Choice((1,*rank),dict(action,collision_inspect=True),geometry))
        except (KeyError,TypeError,ValueError) as error:
            pending.append(dict(handle=h,reason="PENDING_UNSUPPORTED_CANDIDATE_FOOTPRINT",detail=str(error)))
            options[h]=[]
        if not options[h] and not any(x["handle"]==h for x in pending):
            pending.append(dict(handle=h,reason=reason or "NO_LOCAL_CANDIDATE"))
    # A held object remains a real obstacle. A missing visible footprint makes its view unsafe to publish.
    for h in list(options):
        if set(old[h]) & incomplete_views:
            options[h]=[]
            pending.append(dict(handle=h,reason="PENDING_INCOMPLETE_VIEW_NEIGHBOURS"))
        if not options[h]:
            for v,p in old[h].items():fixed[v][h]=p
            del options[h]
    actions=[];unchanged=[];reports=[]
    for group in components(options,old,views):
        universe=set(group)
        constraints={v:dict(fixed[v],**{k:p[v] for k,p in old.items() if k not in universe and v in p}) for v in views}
        hits={}
        for h in group:
            hits[h]=sorted({hit for opt in options[h] for hit in _fixed_clashes(opt.views,constraints,views,h)})
        filtered={h:[opt for opt in options[h] if not _fixed_clashes(opt.views,constraints,views,h) and
                    all(_within_sheet(parts,views[v]) for v,parts in opt.views.items())] for h in group}
        def incompatible(a,b):
            return any(_contacts(a.views[v],b.views[v],views[v]) for v in a.views.keys() & b.views.keys())
        selected,report=choose(filtered,incompatible,limit)
        report.update(handles=group,blocking_fixed=hits)
        reports.append(report)
        if not selected:
            pending.extend(dict(handle=h,reason=report["reason"],related=group) for h in group)
            continue
        for h,option in selected.items():
            if option.value is None:unchanged.append(h)
            else:actions.append(option.value)
    scope=dict(scope,requests=in_scope)
    return dict(job_id=job_id,document=receipt["document"],host_pid=receipt["host_pid"],mode="probe",
                required_module_version=receipt["module_version"],actions=actions,pending=pending,unchanged=unchanged,
                joint_groups=reports,collision_scope=scope,original_inspect=receipt)


def audit_joint(plan, native_result):
    """Advise whether the actual, jointly measured native placements may be saved."""
    if (native_result["job_id"]!=plan["job_id"] or native_result["document"]!=plan["document"] or
            native_result["module_version"]!=plan["required_module_version"] or native_result["host_pid"]!=plan["host_pid"]):
        raise ValueError("JOINT_AUDIT_RECEIPT_IDENTITY_CHANGED")
    scope=plan["collision_scope"]
    views,fixed=collision_views(scope,allow_incomplete=True)
    originals={(n["handle"].upper(),n["viewport"]["handle"].upper()):n
               for row in plan["original_inspect"]["rows"] if (n:=row.get("native"))}
    writes={a["handle"].upper() for a in plan["actions"]}
    changed={}
    for row in native_result["rows"]:
        if row["handle"].upper() not in writes or row.get("status") not in ("PROBE_PASS_ROLLED_BACK","APPLIED","SAVED_DISPLAY_CHECK_PASS"):
            continue
        n=row.get("native")
        if not n or row["handle"].upper() in changed:
            return {"status":"HOLD_NATIVE_READBACK","handle":row["handle"],"conflicts":[]}
        changed[row["handle"].upper()]=n
    if set(changed)!=writes:
        return {"status":"HOLD_NATIVE_READBACK","handles":sorted(writes-changed.keys()),"conflicts":[]}
    conflicts=[]
    effective={v:{} for v in views}
    active_views={a["viewport"].upper() for a in plan["actions"]}
    active_views.update(v for v,info in views.items() if any(h in writes for h,_ in info["leader_clearance_pairs"]))
    if any(scope["views"][v].get("complete") is not True for v in active_views):
        return {"status":"HOLD_NATIVE_READBACK","reason":"ACTIVE_VIEW_INVENTORY_INCOMPLETE","conflicts":[]}
    try:
        for request in scope["requests"]:
            h=request["handle"].upper()
            for v in request["required_views"]:
                if v not in active_views:continue
                n=changed.get(h) or originals.get((h,v))
                if n is None:
                    raise ValueError("Missing actual visible footprint for "+h)
                if n["viewport"]["handle"].upper()!=v:
                    raise ValueError("Native view identity changed")
                if any(h==leader for leader,_ in views[v]["leader_clearance_pairs"]):
                    old=originals.get((h,v)) or {}
                    if (n.get("profile")!="coord3-model" or not old.get("grips") or not n.get("grips")
                            or len(n["grips"])!=3 or math.dist(n["grips"][0],old["grips"][0])>1e-8
                            or any(old.get("properties",{}).get(k) is None or
                                   n.get("properties",{}).get(k)!=old["properties"][k] for k in ("XValue","YValue"))):
                        raise ValueError("指定坐标的原测点或轴序值缺证／改变："+h)
                effective[v][h]=tuple(part(q,request["family"]) for q in display_parts(n,request["family"]))
        for v,members in effective.items():
            all_parts=dict(fixed[v],**members)
            for h in sorted(writes & members.keys()):
                ink=members[h]
                if not _within_sheet(ink,views[v]):
                    conflicts.append(dict(viewport=v,left=h,right="paper_clip"))
                for other in sorted(all_parts.keys()-{h}):
                    if other in writes and other<h:continue
                    if hit:=_contacts(ink,all_parts[other],views[v],h,other):
                        conflicts.append(dict(viewport=v,left=h,right=other,parts=hit))
    except (KeyError,TypeError,ValueError) as error:
        return {"status":"HOLD_NATIVE_READBACK","reason":str(error),"conflicts":conflicts}
    return {"status":"PASS" if writes and not conflicts else "HOLD_COLLISION" if conflicts else "NO_WRITES",
            "handles":sorted(writes),"conflicts":conflicts}


def prepare_joint_apply(plan, probe, job_id):
    if plan.get("mode")!="probe" or any(r.get("status")!="PROBE_PASS_ROLLED_BACK" for r in probe["rows"]):
        raise ValueError("Expected a completed native collision probe")
    audit=audit_joint(plan,probe)
    if audit["status"]!="PASS":
        raise ValueError("Joint native proposal blocked: "+json.dumps(audit,ensure_ascii=False))
    measured={r["handle"].upper():r["native"]["paper_collision"] for r in probe["rows"]}
    actions=[dict(a,expected_collision=measured[a["handle"].upper()]) for a in plan["actions"]]
    return dict(plan,job_id=job_id,mode="apply",joint_probe_id=plan["job_id"],actions=actions)


def build(receipt, requests, job_id, mode):
    if isinstance(requests,dict):
        if mode!="probe":
            raise ValueError("Joint placement requires a native probe before apply")
        return build_joint(receipt,requests,job_id)
    by_handle = {r["handle"].upper(): r.get("native") for r in receipt["rows"] if r.get("native")}
    actions, pending, keep = [], [], []
    for req in requests:
        h = str(req.get("handle", "")).upper() if isinstance(req, dict) else ""
        if h not in by_handle: pending.append({"handle": h, "reason": "MISSING_INSPECTED_OBJECT"}); continue
        try:
            if req.get("operation")=="restore_elevation":
                action, reason = plan_elevation(by_handle[h],req,by_handle)
            else:
                action, reason = plan_one(by_handle[h], req)
        except (KeyError, TypeError, ValueError, IndexError, OverflowError) as exc:
            pending.append({"handle": h, "reason": "INVALID_LOCAL_INPUT", "detail": str(exc)})
            continue
        if action and "hard_segments" in action and not receipt.get("module_version"):
            pending.append({"handle": h, "reason": "PENDING_CLEARANCE_MODULE_VERSION"})
        elif action:
            actions.append(action)
        elif reason == "KEEP_ACCEPTED_GEOMETRY":
            keep.append(h)
        else:
            pending.append({"handle": h, "reason": reason})
    plan = {"job_id": job_id, "document": receipt["document"], "host_pid": receipt["host_pid"],
            "mode": mode, "actions": actions, "pending": pending, "unchanged": keep}
    if any("hard_segments" in action for action in actions):
        plan["required_module_version"] = receipt["module_version"]
    return plan


def saved_audit(plan, applied, job_id, saved_sha256, audit_host_pid=None):
    """Bind observations to the actual committed rows of this job and saved DWG."""
    if (plan.get("mode") != "apply" or applied["job_id"]!=plan["job_id"]
            or applied["document"]!=plan["document"] or applied["host_pid"]!=plan["host_pid"]
            or (plan.get("required_module_version") and applied.get("module_version") != plan["required_module_version"])
            or len(saved_sha256)!=64 or any(c not in "0123456789abcdef" for c in saved_sha256.lower())):
        raise ValueError("POST_AUDIT_VERSION_OR_IDENTITY")
    committed=[r for r in applied["rows"] if r.get("status")=="APPLIED"]
    rows={r["handle"]:r for r in committed}
    if len(rows)!=len(committed) or len({a["handle"] for a in plan["actions"]})!=len(plan["actions"]):
        raise ValueError("AMBIGUOUS_APPLICATION_HANDLE")
    if audit_host_pid is not None and (not isinstance(audit_host_pid,int) or audit_host_pid<=0):
        raise ValueError("AUDIT_HOST_ID_REQUIRED")
    actions=[]
    for a in plan["actions"]:
        if a["handle"] not in rows:
            continue
        item=dict(a)
        if item.get("operation")=="restore_elevation":
            item["handle"]=rows[a["handle"]]["replacement_handle"]
        elif any(key in item for key in ("text_rows","hard_segments","hard_boxes","allowed_sheet_box")):
            role=ROLES[a["profile"]][0]
            if a.get("target_world") is not None:
                item["protected_anchor"] = rows[a["handle"]]["after"][role]
            else:
                item["protected_anchor"]=a["expected_grips"][role]
            item["protected_properties"]={k:v for k,v in a["expected_properties"].items() if k!="LayoutRotation"}
        else:
            continue
        actions.append(item)
    if not actions:
        raise ValueError("NO_COMMITTED_FIT_ACTIONS")
    audit = dict(job_id=job_id,document=plan["document"],host_pid=audit_host_pid or plan["host_pid"],
                 mode="audit_saved",saved_sha256=saved_sha256,actions=actions)
    if plan.get("required_module_version"):
        audit["required_module_version"] = plan["required_module_version"]
    if "collision_scope" in plan:
        audit["collision_scope"]=plan["collision_scope"]
        audit["original_inspect"]=plan["original_inspect"]
    return audit


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("inspect"); parser.add_argument("requests"); parser.add_argument("output")
    parser.add_argument("--job-id", required=True); parser.add_argument("--mode", choices=["probe", "apply","audit_saved","audit_joint","prepare_joint_apply","visible_scope"], default="probe")
    parser.add_argument("--audit-host-pid",type=int,help="Exact bound host when independently reopening the same saved document")
    parser.add_argument("--saved-sha256",help="For audit_saved: first two inputs are original apply plan and its native result")
    parser.add_argument("--saved-document",help="Exact saved copy path for the independent native audit")
    args = parser.parse_args()
    first=json.loads(Path(args.inspect).read_text(encoding="utf-8-sig"))
    second=json.loads(Path(args.requests).read_text(encoding="utf-8-sig"))
    if args.mode=="audit_saved":
        result=saved_audit(first,second,args.job_id,args.saved_sha256 or "",args.audit_host_pid)
        if args.saved_document:
            result["document"]=args.saved_document
    elif args.mode=="audit_joint":
        result=audit_joint(first,second)
    elif args.mode=="prepare_joint_apply":
        result=prepare_joint_apply(first,second,args.job_id)
    elif args.mode=="visible_scope":
        result=scope_from_visible_inventory(first,second)
    else:
        result=build(first,second,args.job_id,args.mode)
    output = Path(args.output)
    with output.open("x", encoding="utf-8") as f: json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps({"planned": len(result["actions"]), "pending": result.get("pending", []),
                      "unchanged": result.get("unchanged", [])} if "actions" in result else result,ensure_ascii=False))
