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
from annotation_clearance import Choice, choose, components, contact, intersects, part, stroke_crossings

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
    return tuple(part(dict(raw, family=("radius_arrow" if family=="radius" and raw["kind"]=="symbol"
                                      and raw.get("family")=="radius_arrow" else family))) for raw in row["parts"])


def _binding(member, candidate):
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


def solve_scene(scene, allowed_tasks=None, *, readback=False, native_execution=None):
    """Rank each independent group jointly; hard clearance precedes relative paper metrics."""
    view = scene["view"]
    if scene.get("complete") is not True or not scene.get("evidence"):
        return dict(view=view, selected=[], pending=[dict(reason="missing_same_view_components")])
    if native_execution is None:
        native_execution = plan_native_execution(scene.get("native_execution_context", []),
                                                 {_name(view, member) for member in scene["members"]})
    bounds = tuple(scene["bounds"])
    gap = scene["clearance"]
    search_limit = scene.get("search_limit", 20000)
    if (len(bounds)!=4 or not all(map(math.isfinite, bounds)) or bounds[0]>=bounds[2] or bounds[1]>=bounds[3]
        or not math.isfinite(gap) or gap<0 or type(search_limit) is not int or search_limit < 1):
        raise ValueError("Invalid paper limits, clearance or search limit")
    obstacle_ids = set()
    fixed = []
    external_auxiliary = set()
    for obj in scene.get("fixed", []):
        identity = _identity(obj)
        shape = _parts(obj, obj.get("family", ""))
        if not identity[1] or identity in obstacle_ids or not shape:
            raise ValueError("Require distinct nonempty native fixed objects")
        obstacle_ids.add(identity)
        fixed.append((identity, shape))
        if any(raw.get("line_role") == "auxiliary_text_leader" for raw in obj["parts"]) and obj.get("text_for"):
            external_auxiliary.add(_identity(obj["text_for"]))
    options, original, rejections, records = {}, {}, [], {}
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
            geometry = _parts(candidate, member["role"])
            distance = _distance_to_path(_point(candidate["text_anchor"]), path)
            reason = candidate_native_issue(native_execution.get(name), candidate, readback=readback)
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
            clashes = [peer for peer, shape in fixed if not reason and contact(geometry, shape, gap, False)]
            if reason or clashes:
                rejections.append(dict(key=name, id=candidate["id"], reason=reason or "other_object_ink_contact", objects=clashes))
                continue
            # Parts under this one verified native root travel together. Its own supporting
            # strokes are not obstacles to its text, unlike strokes owned by other objects.
            crossings = sum(len(stroke_crossings(geometry, shape)) for _, shape in fixed)
            length = sum(math.dist(a,b) for p in leading for a,b in zip(p.points,p.points[1:]))
            options[name].append(Choice((int(distance > near), crossings, distance/height, length/height),
                                        candidate, {view: geometry}))
    # Failed placements with known native geometry still block their real neighbours.
    selected, pending, reports = [], [], []
    for group in components(options, original, {view: {"clearance": gap}}):
        outside = [shape[view] for name, shape in original.items() if name not in group]
        current = {name: sorted((Choice((opt.rank[0], opt.rank[1]+sum(len(stroke_crossings(opt.views[view], shape))
                            for shape in outside), *opt.rank[2:]), opt.value, opt.views) for opt in options[name]
                            if not any(contact(opt.views[view], shape, gap, False) for shape in outside)),
                            key=lambda opt: opt.rank) for name in group}

        @lru_cache(maxsize=1024)
        def comparison(left, right):
            clash = contact(left, right, gap, False)
            return clash, 0 if clash else len(stroke_crossings(left, right))

        def conflicts(a,b):
            return comparison(a.views[view],b.views[view])[0] is not None

        def rate(a,b):
            return (0, comparison(a.views[view],b.views[view])[1], 0, 0)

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
            selected.append(dict(key=name, candidate=choice.value, own_text_line_contacts=own_contacts,
                                 text_leader_use=observed_display.get("leader_use", "unclassified_legacy"),
                                 outside_near_band=bool(choice.rank[0]), fixed_crossings=choice.rank[1],
                                 deviation_h=choice.rank[2], line_length_h=choice.rank[3]))
    return dict(view=view, selected=selected, pending=pending, rejected=rejections, groups=reports,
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
