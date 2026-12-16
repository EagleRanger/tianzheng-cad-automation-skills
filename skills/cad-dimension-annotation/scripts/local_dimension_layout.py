"""Select finite same-side dimension placements over one qualified paper-space scene."""
from functools import lru_cache
import math
from pathlib import Path
import sys

from road_chain_layout import nearest_arc_station
from native_annotation_execution import candidate_native_issue, plan_native_execution

_joint_scripts = str(Path(__file__).resolve().parents[2] / "cad-check-review/scripts")
if _joint_scripts not in sys.path:
    sys.path.insert(0, _joint_scripts)
from annotation_clearance import Choice, choose, components, blocked, CONTINUOUS_DIMENSIONS, intersects, near_bounds, part, stroke_crossings

ROLES = {"linear", "station_length", "arc_length", "included_angle_deg", "cross_width", "radius"}
STROKES = {"leader", "dimension_line"}
LENGTH_ROLES = {"extension", "radial_rod", "text_support", "native_role_text_leader"}
TEXT_LEAD_ROLES = {"text_relocation_leader", "auxiliary_text_leader"}
TEXT_PLACEMENT_RECIPE = {
    "default": "use_same_role_native_template_and_local_position",
    "auto_enable_text_relocation_mode": False,
    "draw_auxiliary_text_leader": False,
    "keep_dimension_extensions_and_radial_rods": True,
    "native_text_leader_exception": "require_selected_same_role_native_template_with_visible_leader",
    "same_view_check": "local_dimension_scene",
}


def _point(value):
    if len(value) != 2 or not all(map(math.isfinite, value)):
        raise ValueError("Require a finite XY point")
    return tuple(value)


def _distance_to_path(point, path):
    distances = []
    for a, b in zip(path, path[1:]):
        dx, dy = b[0]-a[0], b[1]-a[1]
        length_sq = dx*dx+dy*dy
        if length_sq:
            parameter = ((point[0]-a[0])*dx+(point[1]-a[1])*dy)/length_sq
            parameter = min(1., max(0., parameter))
            distances.append(math.dist(point, (a[0]+parameter*dx, a[1]+parameter*dy)))
    if not distances:
        raise ValueError("Require an actual finite near-band path")
    return min(distances)


def _identity(row):
    owner = row.get("owner")
    handle = row.get("handle")
    if not isinstance(owner, str) or not owner or (handle is not None and (not isinstance(handle, str) or not handle)):
        raise ValueError("Require native ownership and the actual handle for an existing dimension")
    return owner.upper(), handle.upper() if handle else None


def _name(view, member):
    return (view, str(member["source"]), str(member["segment"]), member["role"])


def _parts(row, family):
    result=[]
    for raw in row["parts"]:
        if "paths_mm" in raw and str(raw.get("handle","")).upper()!=str(row.get("handle","")).upper():
            raise ValueError("字形笔画属于另一个原生对象")
        category="radius_arrow" if family=="radius" and raw["kind"]=="symbol" and raw.get("family")=="radius_arrow" else family
        result.append(part(dict(raw,family=category)))
    return tuple(result)


def _binding(member, candidate):
    if candidate.get("qualified") is False:
        return "native_candidate_failed_hard_constraints"
    if _identity(member) != _identity(candidate):
        return "native_owner_or_handle_changed"
    if member["side"] != candidate["side"]:
        return "changes_source_side"
    original, proposed = member["control"], candidate["control"]
    tolerance, precision = member["point_tolerance"], member["measurement_tolerance"]
    if any(not math.isfinite(t) or t < 0 for t in (tolerance, precision)):
        raise ValueError("Invalid source tolerance or measurement precision")
    required = {"first", "last", "center"} if member["role"] in {"included_angle_deg", "arc_length", "radius"} else set()
    if not required <= original["points"].keys():
        raise ValueError("Require verified finite arc ends and centre")
    if (not original["points"] or original["points"].keys() != proposed["points"].keys() or
        any(math.dist(_point(p), _point(proposed["points"][k])) > tolerance for k,p in original["points"].items())):
        return "measurement_controls_changed"
    measured, shown = original["measurement"], proposed["measurement"]
    if not all(map(math.isfinite, (measured, shown))) or abs(shown-measured) > precision:
        return "measurement_changed"
    if member["role"] == "radius":
        points = original["points"]
        a, b = _point(points["first"]), _point(points["last"])
        tip = _point(candidate["arrow"])
        sweep = original["signed_sweep"]
        _, distance = nearest_arc_station(a, b, sweep, tip)
        centre = _point(points["center"])
        if (distance is None or distance > tolerance or
            abs(math.dist(tip, centre)-math.dist(a, centre)) > tolerance):
            return "radius_arrow_off_finite_source"
    return None


def _text_placement_issue(member, candidate, distance, *, readback, external_auxiliary):
    policy = member.get("text_placement") or {}
    display = candidate.get("text_display") or {}
    line_roles = {raw.get("line_role") for raw in candidate["parts"]}
    lead_ink = line_roles & TEXT_LEAD_ROLES
    use = display.get("leader_use")
    mode = policy.get("mode", "in_place")
    if external_auxiliary or "auxiliary_text_leader" in lead_ink or use == "auxiliary":
        return "auxiliary_dimension_text_leader"
    if "text_relocation_leader" in lead_ink or use == "text_relocation":
        return "added_dimension_text_relocation_leader"
    if "native_role_text_leader" in line_roles and mode != "native_role":
        return "dimension_text_leader_without_approved_template"
    state = display.get("native_state") or {}
    writes = display.get("writes") or {}
    if not readback and mode == "in_place":
        baseline = policy.get("baseline_dimtmove", state.get("dimtmove"))
        effective = writes.get("dimtmove", baseline)
        moves_text = writes.get("using_default_text_position") is False or "text_position" in writes
        if (writes.get("dimtmove") == 1 and policy.get("baseline_dimtmove") != 1) or (effective == 1 and moves_text):
            return "would_enable_dimension_text_relocation_mode"
    if not policy and not display:
        return None
    if any(raw["kind"] == "leader" and raw.get("line_role") not in LENGTH_ROLES for raw in candidate["parts"]):
        return "unclassified_dimension_text_side_stroke"
    if (not display.get("native_type") or not display.get("ink_evidence")
            or use not in {"none", "native_role"}
            or not (type(state.get("using_default_text_position")) is bool or state.get("position_mode"))):
        return "missing_native_text_state_or_same_view_leader_ink"
    if mode == "native_role":
        reference = policy.get("reference") or {}
        if (use != "native_role" or reference.get("leader_use") != "native_role"
                or reference.get("role") != member["role"] or reference.get("native_type") != display["native_type"]
                or not all(reference.get(key) for key in ("handle", "owner", "view", "evidence"))):
            return "unverified_native_dimension_leader_template"
    elif mode != "in_place" or use != "none":
        return "dimension_text_leader_without_approved_template"
    if policy:
        if not policy.get("reference_evidence") or display.get("read_direction_verified") is not True:
            return "missing_native_text_placement_or_read_direction_evidence"
        if policy.get("require_near") is True and distance > member["near_limit"]:
            return "dimension_text_off_required_near_band"
        if (side := policy.get("arc_text_side")) is not None:
            origin, right = _point(side["origin"]), _point(side["right"])
            if side.get("side") not in ("left", "right") or right == (0, 0):
                raise ValueError("Require the actual dimension arc's local paper-side frame")
            text = _point(candidate["text_anchor"])
            projection = sum((p-q)*axis for p,q,axis in zip(text,origin,right))
            if projection * (1 if side["side"] == "right" else -1) <= 0:
                return "dimension_text_on_wrong_arc_side"
    return None


def _ink_bounds(shape):
    parts = [p for p in shape if p.kind != "background"]
    if not parts:
        return None
    return (min(p.bounds[0]-p.stroke/2 for p in parts), min(p.bounds[1]-p.stroke/2 for p in parts),
            max(p.bounds[2]+p.stroke/2 for p in parts), max(p.bounds[3]+p.stroke/2 for p in parts))


def apply_run_bands(scene, road_layout):
    """Use the existing road-chain H choice for candidates measured at the actual chosen edge."""
    by_key={(str(row["source"]),str(row["segment"])):row for run in road_layout.get("runs",[]) if run["view"]==scene["view"] for row in run["rows"]}
    members=[]
    for m in scene["members"]:
        row=by_key.get((str(m["source"]),str(m["segment"])))
        if (row and row.get("edge_band_h") is not None and row.get("road_side")==m["side"]
                and m["role"] not in {"radius","cross_width"} and m.get("band_text_side") in ("outside","between")
                and "repair_band" not in m):
            m=dict(m,repair_band=dict(edge_gap_h=row["edge_band_h"],basis=m["near_band_evidence"],
                    tolerance_h=m.get("band_tolerance_h",0),text_side=m["band_text_side"]))
        members.append(m)
    return dict(scene,members=members)


def _band_preference(member, candidate, ink, height):
    ref = member.get("repair_band")
    # An explicit measured edge is already enough to prevent the text
    # jumping right across a road. A common-band template is not required.
    if not ref:
        sample=candidate.get("paper_band")
        if sample and member["role"] not in {"radius","cross_width"}:
            edge,line,normal=(_point(sample[k]) for k in ("edge","line","outward"))
            def signed(point):
                return sum((point[i]-edge[i])*normal[i] for i in (0,1))
            if not math.hypot(*normal) or signed(line)<0:
                return 0., "invalid_band_or_text_projection"
            if signed(_point(candidate["text_anchor"]))<0:
                return 0., "text_across_physical_edge"
        return 0., None
    if (member["role"] in {"radius","cross_width"} or not ref.get("basis")
            or ref.get("text_side") not in ("outside","between")
            or any(not math.isfinite(ref[k]) or ref[k]<0 for k in ("edge_gap_h","tolerance_h"))):
        raise ValueError("共带依据须来自同侧、同字位类型的已认可连续尺")
    sample = candidate.get("paper_band")
    if not sample:
        return 0., "missing_actual_edge_and_band"
    edge, line, normal = (_point(sample[k]) for k in ("edge","line","outward"))
    size = math.hypot(*normal)
    if not size:
        return 0., "missing_outward_normal"
    def project(p):
        return sum((p[i]-edge[i])*normal[i] for i in (0,1))/size
    band = project(line)
    text = [project(p) for part in ink if part.kind=="text" for p in
            ([pt for segment in part.ink_segments for pt in segment] if part.ink_segments else part.points)]
    if not text or band < 0:
        return 0., "invalid_band_or_text_projection"
    side = "outside" if min(text)>=band else "between" if min(text)>=0 and max(text)<=band else "crosses"
    if side != ref["text_side"]:
        return 0., "changes_approved_text_side"
    return max(0.,abs(band/height-ref["edge_gap_h"])-ref["tolerance_h"]), None


def solve_scene(scene, allowed_tasks=None, *, readback=False, native_execution=None):
    """Rank each independent group jointly; hard clearance precedes relative paper metrics."""
    if scene.get("repair_scope") is not None:
        from dimension_repair import repair_scene
        return repair_scene(scene, scene["repair_scope"], readback=readback, allowed_tasks=allowed_tasks,
                            native_execution=native_execution)
    view = scene["view"]
    if scene.get("complete") is not True or not scene.get("evidence"):
        return dict(view=view, selected=[], pending=[dict(reason="missing_same_view_components")])
    if native_execution is None:
        native_execution = plan_native_execution(scene.get("native_execution_context", []),
                                                 {_name(view, member) for member in scene["members"]})
    bounds = tuple(scene["bounds"])
    gap = scene["clearance"]
    calibration = scene.get("radius_spacing_calibration")
    text_gap = gap
    if calibration:
        from radius_text_spacing import target
        text_gap = max(gap, target(calibration)["target_gap_mm"])

    def class_contact(left,right):
        for a in left:
            for b in right:
                families={a.family,b.family}
                pair_gap = text_gap if (a.kind==b.kind=="text" and "radius" in families and
                                        families & CONTINUOUS_DIMENSIONS) else gap
                if blocked(a,b,pair_gap,False):
                    return a.kind,b.kind
        return None

    search_limit = scene.get("search_limit", 20000)
    if (len(bounds)!=4 or not all(map(math.isfinite, bounds)) or bounds[0]>=bounds[2] or bounds[1]>=bounds[3]
        or not math.isfinite(gap) or gap<0 or type(search_limit) is not int or search_limit < 1):
        raise ValueError("Invalid paper limits, clearance or search limit")
    obstacle_ids = set()
    fixed = []
    external_auxiliary = set()
    for obj in scene.get("fixed", []):
        identity = _identity(obj)
        if any("paths_mm" in raw and raw.get("view")!=view for raw in obj["parts"]):
            raise ValueError("固定对象笔画属于另一图幅")
        shape = _parts(obj, obj.get("family", ""))
        if not identity[1] or identity in obstacle_ids or not shape:
            raise ValueError("Require distinct nonempty native fixed objects")
        obstacle_ids.add(identity)
        bounds_ink = _ink_bounds(shape)
        if bounds_ink:
            fixed.append((identity, shape, bounds_ink))
        if any(raw.get("line_role") == "auxiliary_text_leader" for raw in obj["parts"]) and obj.get("text_for"):
            external_auxiliary.add(_identity(obj["text_for"]))
    options, original, rejections, records = {}, {}, [], {}
    members_by_key = {}
    pairs_possible = pairs_near = 0
    for member in scene["members"]:
        name = _name(view, member)
        if member["role"] not in ROLES or allowed_tasks is not None and name not in allowed_tasks:
            raise ValueError("Dimension layout member is outside the requested source/segment/sheet/role")
        identity = _identity(member)
        if name in options or identity[1] and identity in obstacle_ids:
            raise ValueError("Duplicate native dimension placement or fixed/movable dimension overlap")
        if identity[1]:
            obstacle_ids.add(identity)
        height, near = member["paper_text_height"], member["near_limit"]
        if not math.isfinite(height) or height <= 0 or not math.isfinite(near) or near < 0:
            raise ValueError("Require actual paper text height and a local near-band tolerance")
        if member["side"] not in ("left", "right") or not member.get("near_band_evidence"):
            raise ValueError("Require a bound same-side near-band basis")
        path = tuple(map(_point, member["near_band"]))
        options[name] = []
        records[name] = identity
        members_by_key[name] = member
        candidates = member["candidates"]
        locked = member.get("protected_candidate")
        ids = [c["id"] for c in candidates]
        if (len(ids) != len(set(ids)) or (locked is not None and (not identity[1] or
                not any(c["id"]==locked and c.get("original") is True for c in candidates))) or
            (readback and (not identity[1] or len(ids)!=1))):
            raise ValueError("Ambiguous candidate identity, protected original or actual readback")
        for candidate in candidates:
            if locked is not None and candidate["id"] != locked:
                continue
            reason = _binding(member, candidate)
            if reason:
                rejections.append(dict(key=name, id=candidate["id"], reason=reason, objects=[]))
                continue
            if any("paths_mm" in raw and raw.get("view")!=view for raw in candidate["parts"]):
                raise ValueError("候选文字笔画属于另一图幅")
            geometry = _parts(candidate, member["role"])
            distance = _distance_to_path(_point(candidate["text_anchor"]), path)
            band_error, band_issue = _band_preference(member, candidate, geometry, height)
            reason = band_issue or candidate_native_issue(native_execution.get(name), candidate, readback=readback)
            reason = reason or _text_placement_issue(member, candidate, distance, readback=readback,
                                           external_auxiliary=identity in external_auxiliary)
            if not reason and (not any(p.kind=="text" for p in geometry) or not any(p.kind in STROKES for p in geometry)):
                reason = "incomplete_actual_display_parts"
            if not reason and any(p.kind not in {"text", "symbol", "anchor_symbol", *STROKES} for p in geometry):
                reason = "invalid_dimension_part_role"
            leading = tuple(p for p, raw in zip(geometry, candidate["parts"]) if p.kind=="leader" or
                            (p.kind=="dimension_line" and raw.get("line_role") in LENGTH_ROLES))
            if not reason and not leading and candidate.get("no_leading_strokes") is not True:
                reason = "unclassified_display_leading_strokes"
            if not reason and any(intersects(text, symbol) for text in geometry if text.kind=="text"
                                  for symbol in geometry if symbol.kind in {"symbol", "anchor_symbol"}):
                reason = "own_arrow_or_symbol_covers_text"
            if not reason and any(p.bounds[0]-p.stroke/2<bounds[0] or p.bounds[1]-p.stroke/2<bounds[1] or
                                  p.bounds[2]+p.stroke/2>bounds[2] or p.bounds[3]+p.stroke/2>bounds[3] for p in geometry):
                reason = "clipped_dimension_parts"
            if geometry and candidate.get("original") is True:
                if not identity[1] or name in original:
                    raise ValueError("Original geometry must name one native object")
                original[name] = {view: geometry}
            box = _ink_bounds(geometry) if not reason else None
            nearby = [(peer,shape) for peer,shape,extent in fixed if box and near_bounds(box,extent,text_gap)]
            if not reason:
                pairs_possible += len(fixed)
                pairs_near += len(nearby)
            clashes = [peer for peer, shape in nearby if class_contact(geometry, shape)]
            if reason or clashes:
                rejections.append(dict(key=name, id=candidate["id"], reason=reason or "other_object_ink_contact", objects=clashes))
                continue
            # Parts under this one verified native root travel together. Its own supporting
            # strokes are not obstacles to its text, unlike strokes owned by other objects.
            crossings = sum(len(stroke_crossings(geometry, shape)) for _, shape in nearby)
            length = sum(math.dist(a,b) for p in leading for a,b in zip(p.points,p.points[1:]))
            options[name].append(Choice((int(distance > near), band_error, crossings, distance/height, length/height,
                                         int(bool(member.get("prefer_original")) and candidate.get("original") is not True)),
                                        candidate, {view: geometry}))
    # Failed placements with known native geometry still block their real neighbours.
    selected, pending, reports = [], [], []
    for group in components(options, original, {view: {"clearance": text_gap}}):
        outside = [shape[view] for name, shape in original.items() if name not in group]
        current = {name: sorted((Choice((opt.rank[0], opt.rank[1], opt.rank[2]+sum(len(stroke_crossings(opt.views[view], shape))
                            for shape in outside), *opt.rank[3:]), opt.value, opt.views) for opt in options[name]
                            if not any(class_contact(opt.views[view], shape) for shape in outside)),
                            key=lambda opt: opt.rank) for name in group}

        @lru_cache(maxsize=1024)
        def comparison(left, right):
            clash = class_contact(left, right)
            return clash, 0 if clash else len(stroke_crossings(left, right))

        def conflicts(a,b):
            return comparison(a.views[view],b.views[view])[0] is not None

        def rate(a,b):
            return (0, 0, comparison(a.views[view],b.views[view])[1], 0, 0, 0)

        choices, report = choose(current, conflicts, search_limit, interaction_rank=rate)
        if report.get("bounded_search"):
            choices = {}
            report.update(reason="LOCAL_PREFERENCE_SEARCH_LIMIT")
        reports.append(dict(report, keys=group))
        if not choices:
            pending.extend(dict(key=name, reason=report["reason"], objects=[records[k] for k in group if k!=name],
                                candidate_reasons=sorted({r["reason"] for r in rejections if r["key"]==name}))
                           for name in group)
        for name, choice in choices.items():
            geometry=choice.views[view]
            own_contacts=sum(intersects(text, stroke) for text in geometry if text.kind=="text"
                             for stroke in geometry if stroke.kind in STROKES)
            observed_display=choice.value.get("text_display") or {}
            if readback and choice.rank[1]>0:
                m=members_by_key[name]
                approved=m.get("approved_band_exception") or {}
                valid=(approved.get("evidence") and approved.get("view")==view and approved.get("handle")==m["handle"]
                       and approved.get("side")==m["side"] and approved.get("text_side")==m["repair_band"]["text_side"]
                       and isinstance(approved.get("edge_gap_h"),(float,int)))
                if valid:
                    alternate=dict(m,repair_band=dict(m["repair_band"],edge_gap_h=approved["edge_gap_h"]))
                    error,issue=_band_preference(alternate,choice.value,geometry,m["paper_text_height"])
                    valid=not error and not issue
                if not valid:
                    pending.append(dict(key=name,reason="check_common_band_deviation",band_error_h=choice.rank[1]))
            selected.append(dict(key=name, candidate=choice.value, own_text_line_contacts=own_contacts,
                                 text_leader_use=observed_display.get("leader_use", "unclassified_legacy"),
                                 outside_near_band=bool(choice.rank[0]), band_error_h=choice.rank[1], fixed_crossings=choice.rank[2],
                                 deviation_h=choice.rank[3], line_length_h=choice.rank[4]))
    saved={}
    if readback and scene.get("drawing_sha256"):
        from dimension_repair import fingerprint
        saved["drawing_sha256"]=fingerprint(scene)
        saved["bindings"]=[]
        for member in scene["members"]:
            current=member["candidates"][0]
            if _binding(member,current):
                continue
            control=member["control"]
            native=current.get("native_execution") or {}
            row={"handle":member["handle"],"owner":member["owner"],"view":view,
                 "source":member["source"],"segment":member["segment"],"role":member["role"],"side":member["side"],
                 "measurement":control["measurement"],"paper_text_height":member["paper_text_height"],
                 "evidence":scene["evidence"],"native_route":native.get("route"),"native_class":native.get("native_class"),
                 "paper_text_anchor":current["text_anchor"],**control["points"]}
            if current.get("paper_band"):row["paper_band"]=current["paper_band"]
            saved["bindings"].append(row)
    return dict(view=view, selected=selected, pending=pending, rejected=rejections, groups=reports, **saved,
                fixed_pairs_possible=pairs_possible, fixed_pairs_near=pairs_near,
                phase="paper_readback" if readback else "candidate_screen", requires_same_view_visual_check=True)


def dimension_text_scope(raw, views):
    """Normalize previously approved handle lists and explicit per-object text policies."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) - set(views):
        raise ValueError("Dimension text review references an out-of-scope sheet")
    result = {}
    for view, rows in raw.items():
        if not isinstance(rows, list):
            raise ValueError("Dimension text review requires a handle list per sheet")
        scoped = {}
        for row in rows:
            policy = {"handle":row} if isinstance(row, str) else row
            if not isinstance(policy, dict) or not isinstance(handle := policy.get("handle"), str) or not handle:
                raise ValueError("Dimension text review requires a native handle")
            handle = handle.upper()
            if (handle in scoped or set(policy) - {"handle","mode","side","require_near"}
                    or ("mode" in policy and policy["mode"] not in {"in_place","native_role"})
                    or ("side" in policy and policy["side"] not in {"left","right"})
                    or ("require_near" in policy and type(policy["require_near"]) is not bool)):
                raise ValueError("Invalid or duplicate native dimension text policy")
            scoped[handle] = dict(policy,handle=handle)
        if scoped:
            result[view] = scoped
    return result


def text_policy_mismatch(required, policy, inside_near_band):
    return (("mode" in required and required["mode"] != policy.get("mode","in_place")) or
            ("side" in required and required["side"] != (policy.get("arc_text_side") or {}).get("side")) or
            (required.get("require_near") is True and (policy.get("require_near") is not True or not inside_near_band)))


def issued_text_review(view, version, required, sheet, signed_review, inline_review, printed_marks):
    """Check explicitly scoped text on its own formal page and retain the original proof."""
    page, plot = sheet["page"], sheet["plot_sha256"]
    result = dict(drawing_sha256=version, plot_sha256=plot, plot_path=sheet["plot_path"], page=page, review=sheet["review"],
                  required_handles=sorted(required), required=[required[h] for h in sorted(required)], checked=[], pending=[])

    def fail(reason):
        result["pending"] = [dict(handle=handle, reason=reason) for handle in sorted(required)]
        return dict(result, verified=False)

    if not signed_review or sheet.get("page_issue") or "page_bounds_pt" not in sheet:
        return fail("missing_same_version_issued_page")
    if signed_review.get("local_dimension_scene") is not None:
        local = signed_review["local_dimension_scene"]
        evidence_page = signed_review["page"]
        result["scene_source"] = "signed_page_review"
    else:
        local = inline_review.get("local_dimension_scene")
        evidence_page = inline_review.get("page")
        result["scene_source"] = "continuous_visual"
        result["inline_review_evidence"] = inline_review.get("evidence")
        if (local is not None and (inline_review.get("drawing_sha256") != version or
                inline_review.get("plot_sha256") != plot or not inline_review.get("evidence"))):
            return fail("unbound_local_dimension_review")
    if local is None or not local.get("members"):
        return fail("missing_local_dimension_text_review")
    if (local.get("view"),local.get("drawing_sha256"),local.get("plot_sha256"),local.get("page",evidence_page)) != (view,version,plot,page):
        return fail("unbound_local_dimension_review")
    result["scene_evidence"] = local.get("evidence")
    try:
        audit = solve_scene(local, readback=True)
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        result["input_error"] = str(exc)
        return fail("invalid_local_dimension_text_review")

    members = {_name(view, member):member for member in local["members"]}
    checked = {row["key"]:row for row in audit["selected"]}
    problems = {row.get("key"):row for row in audit["pending"]}
    for handle in sorted(required):
        matches = [(key,member) for key,member in members.items() if str(member.get("handle")).upper()==handle]
        if len(matches)!=1 or not matches[0][1].get("text_placement"):
            result["pending"].append(dict(handle=handle, reason="missing_local_dimension_text_review"))
            continue
        key, member = matches[0]
        if key not in checked:
            result["pending"].append(dict(handle=handle, **problems.get(key, problems.get(None, {"reason":"local_dimension_text_not_verified"}))))
            continue
        mark = printed_marks.get((*key[1:],handle,member.get("component", 0)))
        if mark is None:
            result["pending"].append(dict(handle=handle, reason="missing_same_page_native_dimension_ink", key=key))
            continue
        got = checked[key]
        candidate, policy = got["candidate"], member["text_placement"]
        if text_policy_mismatch(required[handle],policy,not got["outside_near_band"]):
            result["pending"].append(dict(handle=handle, reason="wrong_dimension_text_review_policy", key=key))
            continue
        display = candidate["text_display"]
        side = policy.get("arc_text_side")
        projection = None
        if side:
            projection = sum((p-q)*axis for p,q,axis in zip(candidate["text_anchor"],side["origin"],side["right"]))
        result["checked"].append(dict(handle=handle, owner=member["owner"], key=key, mode=policy.get("mode","in_place"),
             side=side["side"] if side else None, require_near=policy.get("require_near") is True,
             inside_near_band=not got["outside_near_band"], arc_text_projection=projection,
             read_direction_verified=display["read_direction_verified"], leader_use=display["leader_use"],
             native_type=display["native_type"], native_state=display["native_state"], ink_evidence=display["ink_evidence"],
             reference_evidence=policy["reference_evidence"], near_band_evidence=member["near_band_evidence"],
             reference=policy.get("reference"), printed_mark=mark))
    result["verified"] = not result["pending"]
    return result
