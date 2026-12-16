"""Audit an independently scoped native dimension inventory. Never modifies drawings."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path


CONTINUOUS_ROLES = {"linear", "station_length", "arc_length", "included_angle_deg", "cross_width"}


def audit_axis_marks(native, network, ink_review, length_factor):
    """Match current road primitives, *not* an old list of dimensions, to printed roots.

    This profile is for full road stations and grid-based coordinate sheets.
    It never implies that unrelated plaza dimensions must be added or removed.
    """
    if not math.isfinite(length_factor) or length_factor<=0:
        raise ValueError("Need printed length units per model unit")
    axes={s["axis"] for s in network["ends"]}
    if not axes:
        raise ValueError("Need reopened axes")
    sheets=defaultdict(list)
    for code,page in ink_review.items():
        for h in page["text_handles"]:
            sheets[h].append(code)
    notes=[a for a in native["annotations"] if a["h"] in sheets]
    need,dimensions,used,ambiguous=[],[],defaultdict(list),[]
    epsilon=1e-5
    for path in native["model"]:
        h=path["h"]
        if h not in axes:continue
        v=path["v"]
        for i,(a,b) in enumerate(zip(v,v[1:])):
            start,end=a["p"][:2],b["p"][:2]
            bulge=a["b"]
            spec=dict(points=(start,end),bulge=bulge)
            arc=abs(bulge)>1e-10
            if arc:
                t=(1-bulge**2)/(4*bulge)
                dx,dy=end[0]-start[0],end[1]-start[1]
                center=((start[0]+end[0])/2-dy*t,(start[1]+end[1])/2+dx*t)
                origin=math.atan2(start[1]-center[1],start[0]-center[0])
                sweep=4*math.atan(bulge)
            for role in (("included_angle_deg","radius") if arc else ("linear",)):
                expected=measure_geometry(dict(spec,kind=role,length_factor=length_factor))
                matches=[]
                for note in notes:
                    if role=="radius":
                        if not note.get("tradius") or len(note.get("g",[]))<3:continue
                        c,_,point=note["g"][:3]
                        if math.dist(c[:2],center)>epsilon or abs(math.dist(point[:2],center)-expected/length_factor)>epsilon:continue
                        delta=math.atan2(point[1]-center[1],point[0]-center[0])-origin
                        along=(delta*math.copysign(1.,sweep))%(2*math.pi)
                        if along>abs(sweep)+1e-7 and along<2*math.pi-1e-7:continue
                    else:
                        row=note.get("angle" if arc else "linear")
                        if not row:continue
                        x,y=row["first"][:2],row["last"][:2]
                        if min(max(math.dist(p,x),math.dist(q,y)) for p,q in ((start,end),(end,start)))>epsilon:continue
                        if arc and (math.dist(center,row["center"][:2])>epsilon or
                                    abs(math.degrees(row["Measurement"])-expected)>1e-5):continue
                    text=note["tt"][0]["s"].strip()
                    raw=text[1:] if role=="radius" and text.upper().startswith("R") else text
                    if role=="included_angle_deg":raw=raw.removesuffix("°")
                    try:
                        precision=len(raw.partition(".")[2])
                        match=math.isfinite(float(raw)) and abs(float(raw)-expected)<=0.5*10**(-precision)+1e-6
                    except ValueError:
                        match=False
                    if role=="radius":match=match and text.upper().startswith("R")
                    if role=="included_angle_deg":match=match and text.endswith("°")
                    matches.append(dict(handle=note["h"],text=text,value_ok=match,sheets=sheets[note["h"]]))
                    used[note["h"]].append([h,i,role])
                entry=dict(axis=h,segment=i,role=role,expected=round(expected,6),marks=matches)
                dimensions.append(entry)
                if len(matches)!=1 or not matches[0]["value_ok"]:
                    need.append(entry)
    for mark,refs in used.items():
        if len(refs)>1:ambiguous.append(dict(handle=mark,possible=refs))
    other=[o["h"] for o in notes if any(o.get(key) for key in ("angle","linear","tradius"))
           and o["h"] not in used]
    return dict(required=len(dimensions),unresolved=need,ambiguous=ambiguous,
                other_scope_or_stale=other,bindings=dimensions,automatic_deletions=[])


def continuous_findings(snapshot, expected, waived, passed, witnessed=None):
    """Reconcile current-source work with native dimensions visible in the scoped sheets."""
    declared = set(snapshot["required_sheets"])
    continuous = {key for key in expected if key[-1] in CONTINUOUS_ROLES}
    valid_native = defaultdict(set)
    reverse = []
    inactive = set()
    for row in snapshot["observed"]:
        view = row["view"]
        if view not in declared or row["role"] not in CONTINUOUS_ROLES:
            continue
        obj = (row.get("handle"), row.get("component", 0))
        key = tuple(str(row[k]) for k in ("view", "source", "segment", "role"))
        if key in waived:
            continue
        if key not in continuous and witnessed and (key[1:],obj) in witnessed and row.get("verified") is True:
            for assigned in witnessed[key[1:],obj]:
                valid_native[assigned].add(obj)
            continue
        if key not in continuous:
            status = "no_current_control_in_view"
        elif not obj[0] or row.get("verified") is not True or not row.get("evidence"):
            status = "unverified_native_binding"
        elif row.get("control_use") in ("redundant", "retired", "unresolved"):
            status = row["control_use"]
            inactive.add(key)
        else:
            valid_native[key].add(obj)
            continue
        reverse.append(dict(key=key, object=obj, status=status))
    duplicates = {key: sorted(objects) for key, objects in valid_native.items() if len(objects) > 1}
    passed.difference_update(inactive - valid_native.keys())
    return reverse, duplicates


def remaining_blockers(blockers, covered):
    if not isinstance(blockers,list):
        return blockers
    return [item for item in blockers if not (isinstance(item,dict)
            and item.get("state") in ("glyph_fragment","line_fragment")
            and (str(item.get("handle","")),item.get("component",0)) in covered)]


def continuous_paper_findings(version, views, paper, covered=(), required_text_review=None):
    """Consume findings from the actual plotted visible glyphs and dimension linework."""
    from local_dimension_layout import dimension_text_scope, solve_scene, text_policy_mismatch

    scope = dimension_text_scope(required_text_review, views)
    result = {}
    for view in sorted(views):
        review = paper.get(view, {})
        required = scope.get(view, {})
        plot_digest = review.get("plot_sha256")
        if (review.get("drawing_sha256") != version or not isinstance(plot_digest, str)
                or len(plot_digest) != 64 or any(c not in "0123456789abcdef" for c in plot_digest.lower())
                or not review.get("evidence")):
            result[view] = ["missing_same_version_plot_review"]
            continue
        blockers = remaining_blockers(review.get("blocking"), covered)
        if blockers != []:
            result[view] = blockers if isinstance(blockers, list) else ["unresolved_paper_review"]
        elif any(review.get(check) is not True for check in ("glyphs", "arrows_extensions", "neighbours")):
            result[view] = ["incomplete_paper_review"]
        local = review.get("local_dimension_scene")
        if local is None and required:
            result.setdefault(view, []).append(dict(reason="missing_local_dimension_text_review", handles=sorted(required)))
        elif local is not None:
            if (local.get("view") != view or local.get("drawing_sha256") != version or
                local.get("plot_sha256") != plot_digest or not local.get("members")):
                result.setdefault(view, []).append("unbound_local_dimension_review")
            else:
                supplied = {str(row.get("handle")).upper():row["text_placement"]
                            for row in local["members"] if row.get("text_placement")}
                if missing := required.keys() - supplied.keys():
                    result.setdefault(view, []).append(dict(reason="missing_local_dimension_text_review", handles=sorted(missing)))
                checked = solve_scene(local, readback=True)
                if checked["pending"]:
                    result.setdefault(view, []).extend(checked["pending"])
                for row in checked["selected"]:
                    handle = str(row["candidate"].get("handle")).upper()
                    if handle in required and handle in supplied and text_policy_mismatch(required[handle],supplied[handle],not row["outside_near_band"]):
                        result.setdefault(view, []).append(dict(handle=handle, reason="wrong_dimension_text_review_policy"))
    return result


def _anchors(row):
    items=row["controls"]
    if not items:raise ValueError("A verified finite source or a named control interval is required")
    positions={}
    for item in items:
        xy=item["xy"]
        if not item["id"] or item["id"] in positions or len(xy)<2 or not all(map(math.isfinite,xy[:2])):
            raise ValueError("Invalid control identity or point")
        positions[item["id"]]=tuple(xy[:2])
    return positions


def _key(row):
    fields=(row["root"],row["segment"],row["role"])
    if not all(isinstance(s,str) and s for s in fields):
        raise ValueError("Incomplete dimension relation")
    return (*fields,tuple(sorted(_anchors(row))))


def measure_geometry(spec):
    """Expected print quantity from identified finite controls, in caller's drawing units."""
    kind=spec["kind"]
    scale=spec.get("length_factor",1.0)
    if not math.isfinite(scale) or scale<=0:
        raise ValueError("Invalid unit conversion")
    if kind=="station_length":
        a,b=spec["stations"]
        if not spec.get("route") or not all(map(math.isfinite,(a,b))) or a==b:
            raise ValueError("Require distinct stations on a verified route")
        return abs(b-a)*scale
    a,b=spec["points"]
    if len(a)!=2 or len(b)!=2 or not all(map(math.isfinite,(*a,*b))):
        raise ValueError("Expected WCS XY")
    chord=math.dist(a,b)
    if chord==0:
        raise ValueError("Coincident measurement controls")
    if kind in ("linear","cross_width"):
        return chord*scale
    bulge=spec["bulge"]
    if not math.isfinite(bulge) or not bulge:
        raise ValueError("A native finite arc is required")
    if kind=="included_angle_deg":
        return abs(math.degrees(4*math.atan(bulge)))
    if kind=="arc_length":
        return chord*(1+bulge*bulge)*abs(math.atan(bulge)/bulge)*scale
    if kind=="radius":
        return chord*(1+bulge*bulge)/(4*abs(bulge))*scale
    raise ValueError("Unknown measurement kind")


def shared_edge_omissions(tasks, features):
    """Sources provide finite projections onto the lower edge in its own [0,1] parameter.
    A top control must be in this view's worklist and independently retained.
    """
    available = set(tasks)
    candidates = {}
    # A radius is independent of an included angle. Only an explicitly verified
    # finite overlap on the same native circle can discharge the radius role.
    by_source = {(str(f["source"]),str(f["segment"])):f for f in features}
    for feature in features:
        if feature.get("must_keep") or feature.get("independent_control") or feature.get("shared_required"):
            continue
        for proof in feature.get("shared_edge_coverage", ()):
            view, role = proof["view"], proof["role"]
            key = (view, str(feature["source"]), str(feature["segment"]), role)
            if (key not in available or role not in {"linear", "included_angle_deg", "arc_length", "station_length", "radius"}
                    or proof.get("independent_control") is not False or not proof.get("boundary_evidence")
                    or not proof.get("visible_order_evidence")):
                continue
            spans = []
            for control in proof["upper_controls"]:
                upper = (view, str(control["source"]), str(control["segment"]), role)
                if upper == key or upper not in available:
                    continue
                if role=="radius":
                    u=by_source.get(upper[1:3],{})
                    lo,hi=feature.get("circle_xy_radius"),u.get("circle_xy_radius")
                    eps=proof.get("source_precision")
                    if (not isinstance(eps,(float,int)) or isinstance(eps,bool) or not math.isfinite(eps) or eps<0 or
                        not all(isinstance(v,(tuple,list)) and len(v)==3 and all(math.isfinite(c) for c in v)
                                and v[2]>0 for v in (lo,hi)) or math.dist(lo[:2],hi[:2])>eps or abs(lo[2]-hi[2])>eps):
                        continue
                a, b = control["projected_range"]
                if not all(map(math.isfinite, (a, b))):
                    raise ValueError("Nonfinite shared-edge projection")
                start, end = sorted((a, b))
                if end > start:
                    spans.append((start, end, upper))
            candidates[key] = spans
    omissions = {}
    for key, spans in candidates.items():
        covered = 0.
        retained = []
        for start, end, upper in sorted(spans):
            if upper in candidates or end <= covered:
                continue
            if start > covered + 1e-12:
                break
            retained.append(upper)
            covered = end
            if covered >= 1. - 1e-12:
                omissions[key] = retained
                break
    return omissions


def depth_worklist(mode, features):
    """Expand independently selected physical features. A grid/coordinate is checked in its own reader."""
    if mode not in ("light","full"):
        raise ValueError("Specify light or full")
    common={"grid":("grid",),"primary_coordinate":("coordinate",),"road_width":("cross_width",)}
    full={"coordinate":("coordinate",),"line":("linear",),"arc":("included_angle_deg","radius","arc_length"),
          "length_interval":("station_length",)}
    requirements=[]
    for row in features:
        kind=row["kind"]
        if kind not in common and kind not in full:raise ValueError("Unknown physical feature: "+kind)
        if not row.get("source") or row.get("segment") in (None,"") or not row.get("views"):
            raise ValueError("Source identity, interval and assigned sheet required")
        roles=common.get(kind,full.get(kind,()) if mode=="full" else ())
        for view in dict.fromkeys(row["views"]):
            for role in roles:
                requirements.append((str(view),str(row["source"]),str(row["segment"]),role))
    return sorted(set(requirements))


def validate_depth_evidence(snapshot):
    version=snapshot["drawing_sha256"]
    if (not isinstance(version,str) or len(version)!=64 or any(c not in "0123456789abcdef" for c in version.lower())
            or snapshot.get("geometry_sha256")!=version or snapshot.get("native_sha256")!=version):
        raise ValueError("Need same-version geometry and native evidence")
    return version


def audit_depth(snapshot, *, issue_phase=None, _issued=None):
    version=validate_depth_evidence(snapshot)
    mode=snapshot["mode"]
    expected=set(depth_worklist(mode,snapshot["features"]))
    from mixed_dimension_layout import density_omissions,detail_coverage
    waived,plaza_reviews=density_omissions(snapshot,expected)
    expected-=waived.keys()
    shared = shared_edge_omissions(expected, snapshot["features"])
    waived.update({key: "covered_by_visible_upper_boundary" for key in shared})
    expected -= shared.keys()
    detail_needed,detail_done=detail_coverage(snapshot,expected,plaza_reviews)
    passed=set()
    validated_objects=set()
    for m in snapshot["observed"]:
        if m.get("verified") is True and m.get("evidence") and m.get("handle"):
            if m["role"]=="radius" and snapshot.get("radius_arrow_policy")=="native_filled":
                head=m.get("arrow_proof",{})
                if (m.get("type")!="TDbRadiusDim" or m.get("source_tip_verified") is not True
                        or m.get("station_verified") is not True
                        or head.get("status")!="visible_arrow" or head.get("handle")!=m["handle"]
                        or head.get("view")!=m["view"] or head.get("drawing_sha256")!=version
                        or not head.get("pdf_sha256")):
                    continue
            key=tuple(str(m[k]) for k in ("view","source","segment","role"))
            passed.add(key)
            validated_objects.add((key[1:],(str(m["handle"]),m.get("component",0))))
    issued = _issued
    if issue_phase is not None:
        from issued_dimension_coverage import issued_coverage
        issued = issued_coverage(snapshot,expected - detail_done.keys(),issue_phase)
    witnessed=defaultdict(set)
    if issued is not None and issued.get("drawing_sha256")==version:
        for view,sheet in issued["sheets"].items():
            for mark in sheet["marks"]:
                kind=(mark["source"],str(mark["segment"]),mark["role"])
                obj=(str(mark["handle"]),mark.get("component",0))
                if (kind,obj) in validated_objects and (view,*kind) in expected:
                    witnessed[kind,obj].add((view,*kind))
                    passed.add((view,*kind))
                    # Check the actual sheet separately from the scoped native worklist.
                    if (mark["view"],*kind) not in expected:
                        passed.discard((mark["view"],*kind))
    reverse, duplicates = continuous_findings(snapshot, expected, waived, passed,witnessed)
    continuous_missing = sorted(key for key in expected - passed - detail_done.keys()
                                if key[-1] in CONTINUOUS_ROLES)
    paper = snapshot.get("continuous_visual")
    issued_text = (issued or {}).get("dimension_text_review", {})
    text_review = snapshot.get("required_dimension_text_review") if issue_phase is None else None
    if text_review is not None:
        from local_dimension_layout import dimension_text_scope
        dimension_text_scope(text_review,snapshot["required_sheets"])
    if paper is not None and issue_phase is not None and issued_text:
        paper = {view:{k:v for k,v in row.items() if k!="local_dimension_scene" or view not in issued_text}
                 for view,row in paper.items()}
    paper_views = snapshot["required_sheets"] if paper is not None else (text_review or {})
    paper_findings = (continuous_paper_findings(version, paper_views, paper or {},
                                               {obj for _,obj in witnessed}, text_review)
                      if paper is not None or text_review else {})
    by_sheet={}
    declared=set(snapshot["required_sheets"])
    if not declared or any(k[0] not in declared for k in expected):
        raise ValueError("Missing or conflicting sheet scope")
    for v in sorted(declared):
        subset={k for k in expected if k[0]==v}
        by_sheet[v]={role:{"required":len(group),"matched":len((group&passed)-detail_needed),
                            "in_detail":len(group&detail_done.keys())}
                     for role in sorted({k[3] for k in subset})
                     for group in [{k for k in subset if k[3]==role}]}
    if set(snapshot.get("complete_source_sheets",[]))-declared:raise ValueError("Unknown inventory sheet")
    unverified=sorted(declared-set(snapshot.get("complete_source_sheets",[])))
    role_checks={};role_conflicts=[]
    if "sheet_titles" in snapshot or "assigned_families" in snapshot:
        from sheet_annotation_roles import sheet_policy, INDEX_ROLES
        for view in sorted(declared):
            overrides=snapshot.get("role_overrides",{}).get(view,{})
            banned=set(overrides.get("forbidden",[]))
            if snapshot.get("index_policy")=="zero_visible":banned|=INDEX_ROLES
            policy=sheet_policy(snapshot.get("sheet_titles",{}).get(view,""),mode,assigned=snapshot.get("assigned_families",{}).get(view),
                                required=overrides.get("required",()),optional=overrides.get("optional",()),forbidden=banned)
            role_checks[view]=policy
            if "dimension" not in policy.get("families",[]):unverified.append(view)
            if policy.get("status")=="resolved":
                allowed=set(policy["required_if_present"])|set(policy["optional"])
                for key in sorted(k for k in expected|passed if k[0]==view and k[3] not in allowed):
                    role_conflicts.append(key)
    unverified=sorted(set(unverified))
    index_result=None
    if snapshot.get("index_policy")=="zero_visible":
        from runpy import run_path
        checker=Path(__file__).resolve().parents[2]/"tianzheng-index-annotation/scripts/visible_index_scope.py"
        index_result=run_path(str(checker))["audit"](version,declared,snapshot.get("index_evidence",{}))
    recheck={}
    if snapshot.get("change_events"):
        from runpy import run_path
        fn=run_path(str(Path(__file__).resolve().parents[2]/"cad-check-review/scripts/annotation_recheck.py"))["recheck_plan"]
        recheck["dependent_recheck"]=fn(version,snapshot["change_events"],snapshot.get("stage_observations",[]))
    still_visible=sorted(waived.keys() & {tuple(str(m[k]) for k in ("view","source","segment","role")) for m in snapshot["observed"] if m.get("handle")})
    result = dict(mode=mode,by_sheet=by_sheet,**recheck,shared_edge_controls=sorted(shared.items()),sheet_roles=role_checks,role_conflicts=role_conflicts,plaza_decisions=plaza_reviews,
                detail_needed=sorted(detail_needed),detail_pending=sorted(detail_needed-detail_done.keys()),
                covered_in_detail=[dict(key=k,**v) for k,v in sorted(detail_done.items())],
                scoped_omissions=[dict(key=k,reason=v) for k,v in sorted(waived.items())],omitted_but_visible=still_visible,missing=sorted(expected-passed-detail_done.keys()),index_result=index_result,
                continuous_missing=continuous_missing, continuous_reverse=reverse,
        continuous_duplicates=sorted(duplicates.items()), continuous_paper_findings=paper_findings,
        unverified_source_sheets=unverified,
                scope_covered=bool(expected or waived) and recheck.get("dependent_recheck",{}).get("complete",True) and not still_visible and not unverified and not role_conflicts and not reverse and not duplicates and not paper_findings and detail_needed<=detail_done.keys() and expected<=passed|detail_done.keys() and (index_result is None or index_result["passed"]),
                visual_acceptance="independent_same_sheet_review_required")
    if issued is not None:
        result["issued"] = issued
        if issued_text:
            result["dimension_text_review"] = issued_text
        result["native_scope_covered"] = result["scope_covered"]
        result["scope_covered"] = result["scope_covered"] and result["issued"]["verified"]
    return result


def audit(snapshot):
    """Keys identify physical controls, not dimension text, grip order or handle count."""
    revision=snapshot["drawing_sha256"]
    if (len(revision)!=64 or any(c not in "0123456789abcdef" for c in revision.lower())
            or snapshot.get("native_sha256")!=revision or snapshot.get("geometry_sha256")!=revision
            or not snapshot.get("effective_base") or not snapshot.get("scope")):
        raise ValueError("A common version, active base and explicit drawing scope are required")
    tol=snapshot["xy_tolerance"]
    if not math.isfinite(tol) or tol<0:raise ValueError("Invalid anchor tolerance")
    expected={}; requested=set(); retired=set()
    for row in snapshot["requirements"]:
        key=_key(row)
        if key in expected or key in retired:raise ValueError("Ambiguous source interval")
        if not row.get("basis"):raise ValueError("Missing purpose or retirement evidence")
        if row["state"]=="retired":
            retired.add(key);continue
        if row["state"]!="active" or not row.get("views"):raise ValueError("Missing active viewport scope")
        expected[key]=row
        requested.update((key,v) for v in row["views"])
    covered=defaultdict(set); seen=set(); reverse=[]; invalid=[]; pending=[]
    for dim in snapshot["dimensions"]:
        obj=(dim["handle"],dim.get("component",0))
        if not obj[0] or obj in seen:raise ValueError("Duplicate native component; combine its visible views")
        seen.add(obj)
        if not dim.get("binding_evidence"):
            pending.append(obj);continue
        key=_key(dim)
        if key not in expected:
            reverse.append(dict(object=obj,key=key,status="confirmed_retired_control" if key in retired else "unmatched_check_source"))
            continue
        ref=expected[key]
        measurement=ref.get("measurement")
        if measurement is not None:
            actual=dim.get("display_measure")
            if not isinstance(actual,dict) or not isinstance(actual.get("value"),(int,float)):
                pending.append(obj);continue
            expected_value=measure_geometry(measurement)
            rounding=measurement["display_tolerance"]
            if not math.isfinite(rounding) or rounding<0:
                raise ValueError("Invalid print precision")
            if (actual.get("kind")!=measurement["kind"] or not math.isfinite(actual["value"])
                    or abs(actual["value"]-expected_value)>rounding):
                invalid.append(dict(object=obj,key=key,reason="display_measure_mismatch",expected=expected_value));continue
        a,b=_anchors(ref),_anchors(dim)
        if not dim.get("native_semantics_verified") or any(math.dist(a[k],b[k])>tol for k in a):
            invalid.append(dict(object=obj,key=key));continue
        if "visible_views" not in dim:
            pending.append(obj);continue
        for view in set(dim["visible_views"]):
            if (key,view) in requested: covered[(key,view)].add(obj)
            else:reverse.append(dict(object=obj,key=key,view=view,status="unexpected_visibility"))
    return dict(required=len(requested),matched=len(covered),missing=sorted(requested-covered.keys()),
                duplicates=[(k,sorted(v)) for k,v in covered.items() if len(v)>1],
                reverse=reverse,invalid=invalid,pending=pending,
                scope=snapshot["scope"],visual_status="separate_same_view_evidence_required")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot",type=Path)
    parser.add_argument("--depth",action="store_true",help="Check light/full source-role coverage by sheet")
    parser.add_argument("--request",action="store_true",help="Resolve assigned sheet families or a direct annotation instruction into a scoped worklist")
    parser.add_argument("--issued",choices=("continuous","radius","all"),help="Check the independent source worklist against the issued sheets")
    parser.add_argument("--viewport-preflight",action="store_true",help="Project native text and linework into all candidate plot viewports before printing")
    parser.add_argument("--radius-placement",choices=("midpoint","text_edge"),help="Radius layout mode for --request")
    spacing=parser.add_mutually_exclusive_group()
    spacing.add_argument("--radius-spacing-plan",action="store_true",help="Plan R text clearance and configured signed rod alignment on the bound side")
    spacing.add_argument("--radius-spacing-audit",action="store_true",help="Check printed R text clearance, configured rod alignment and role-specific line contacts")
    spacing.add_argument("--local-layout-audit", action="store_true", help="Check same-view native paper parts with the local dimension placement rules")
    args=parser.parse_args()
    data=json.loads(args.snapshot.read_bytes())
    if args.radius_placement:
        if not args.request:parser.error("--radius-placement applies to --request")
        data["radius_placement_mode"]=args.radius_placement
    if args.radius_spacing_plan or args.radius_spacing_audit:
        if args.issued or args.depth or args.request or args.viewport_preflight:parser.error("Choose one operation")
        from radius_text_spacing import evaluate
        result=evaluate(data,plan=args.radius_spacing_plan)
    elif args.local_layout_audit:
        if args.issued or args.depth or args.request or args.viewport_preflight:parser.error("Choose one operation")
        from local_dimension_layout import solve_scene
        result=solve_scene(data, readback=True)
    elif args.viewport_preflight:
        if args.issued or args.depth or args.request:parser.error("Choose one planning or issue mode")
        from viewport_dimension_ink import preflight
        result=preflight(data)
    elif args.issued:
        if args.request:parser.error("Issue review and planning are separate operations")
        try:
            if args.depth:
                result=audit_depth(data,issue_phase=args.issued)
            else:
                from issued_dimension_coverage import issued_coverage
                result=issued_coverage(data, (), args.issued)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            result=dict(audit="issued_dimensions",phase=args.issued,verified=False,scope_covered=False,input_error=str(exc))
    elif args.request:
        if args.depth:parser.error("Choose request planning or coverage audit")
        from sheet_annotation_roles import annotation_request
        result=annotation_request(**data)
    else:
        result=(audit_depth if args.depth else audit)(data)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if args.radius_spacing_audit:
        raise SystemExit(0 if result["passes"] else 1)
    if args.local_layout_audit:
        raise SystemExit(1 if result["pending"] else 0)
    if args.issued:
        raise SystemExit(0 if (result["scope_covered"] if args.depth else result["verified"]) else 1)
