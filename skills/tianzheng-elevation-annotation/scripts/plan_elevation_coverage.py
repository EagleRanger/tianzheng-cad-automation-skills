"""Compare independently identified plan controls with a current native export. No CAD writes."""
import argparse
import hashlib
from collections import defaultdict
import json
import math
from pathlib import Path


def xy(p):
    if not isinstance(p,(tuple,list)) or len(p)<2 or not all(math.isfinite(v) for v in p[:2]):
        raise ValueError("A verified finite XY is required")
    return tuple(p[:2])


def required_coverage(inventories, rows, tolerance):
    """Join independent project features to checked marks; a matching label count is insufficient."""
    controls={r["key"]:r for r in rows}
    report={}
    for kind in ("road_endpoint","road_centerline_junction","paving_hatch_center","elevation_break"):
        if kind not in inventories:
            report[kind]={"status":"not_inventoried"}
            continue
        sites=inventories[kind]
        if not isinstance(sites,list):raise ValueError("Expected site inventory list: "+kind)
        seen=set(); outstanding=[]
        for site in sites:
            identity=site["site"]
            if not identity or identity in seen:raise ValueError("Duplicate or missing site identity: "+kind)
            seen.add(identity)
            point=xy(site["point"])
            row=controls.get(site["key"])
            if row is None:reason="absent_from_control_list"
            elif row["point"] is None or math.dist(point,xy(row["point"]))>tolerance:reason="control_position_mismatch"
            else:reason=row["action"]
            if reason!="matched":outstanding.append(dict(site=identity,key=site["key"],point=point,reason=reason))
        report[kind]=dict(status="outstanding" if outstanding else "covered",required=len(sites),
                          matched=len(sites)-len(outstanding),outstanding=outstanding)
    return report


def surface_grade(control, version, tolerance):
    """Select existing-ground support at this control. Never search across engineering surfaces."""
    from decimal import Decimal, ROUND_HALF_UP
    site=control["key"]; point=xy(control["point"])
    override=control.get("directed_grade")
    if override is not None:
        if (override.get("key")!=site or math.dist(point,xy(override["point"]))>tolerance
                or not override.get("evidence") or override.get("kind")!="user_design"):
            raise ValueError("unbound_directed_grade")
        z=Decimal(str(override["value"]))
        if not z.is_finite():raise ValueError("invalid_design_value")
        return str(override["value"]),dict(method="user_finished_grade",key=site,evidence=override["evidence"])
    q=control["survey_query"]
    if q.get("drawing_sha256")!=version or not q.get("surface") or not q.get("scope_evidence"):
        raise ValueError("unbound_field_scope")
    radius=q["radius"];digits=q["decimal_places"]
    if not isinstance(radius,(int,float)) or not math.isfinite(radius) or radius<0 or type(digits)!=int or not 0<=digits<=12:
        raise ValueError("invalid_survey_scope_or_precision")
    keep_existing=q.get("preserve_existing_surface") is True
    delta=0 if keep_existing else q.get("adjustment")
    if not q.get("design_basis") or not isinstance(delta,(int,float)) or not math.isfinite(delta):
        raise ValueError("design_adjustment_unresolved")
    eligible={};unresolved=[];seen=set()
    for rec in q["candidates"]:
        if rec.get("kind")!="observed_survey":continue
        dist=math.dist(point,xy(rec["point"]))
        if dist>radius:continue
        if (rec.get("surface") and rec["surface"]!=q["surface"]) or rec.get("cross_break") is True:continue
        if not rec.get("source") or not rec.get("surface_evidence") or rec.get("surface")!=q["surface"] or rec.get("cross_break") is not False:
            unresolved.append(dist);continue
        source=rec["source"]; z=rec.get("z")
        if source in seen or not isinstance(z,(float,int)) or not math.isfinite(z):
            raise ValueError("ambiguous_or_invalid_survey_reading")
        seen.add(source);eligible[source]=(dist,rec)
    if not eligible:raise ValueError("no_valid_same_surface_measurement")
    interval=q.get("grade_interval")
    if interval is not None:
        ids=interval.get("sources",[])
        if (len(ids)!=2 or len(set(ids))!=2 or any(h not in eligible for h in ids)
                or interval.get("control_key")!=site or not interval.get("range_evidence")
                or interval.get("continuous_surface") is not True):
            raise ValueError("unresolved_grade_change_interval")
        a,b=(eligible[h][1] for h in ids)
        pa,pb=xy(a["point"]),xy(b["point"]);dx,dy=pb[0]-pa[0],pb[1]-pa[1];den=dx*dx+dy*dy
        if not den or a["z"]==b["z"]:raise ValueError("no_bracketing_grade_change")
        t=((point[0]-pa[0])*dx+(point[1]-pa[1])*dy)/den
        width=interval.get("lateral_extent")
        off=math.dist(point,(pa[0]+t*dx,pa[1]+t*dy))
        if (not 0<t<1 or not isinstance(width,(int,float)) or not math.isfinite(width) or width<0 or off>width):
            raise ValueError("outside_confirmed_interval")
        ground=(Decimal(str(a["z"]))+Decimal(str(b["z"])))/2
        method="confirmed_interval_mean"
    else:
        distance=min(d for d,_ in eligible.values())
        if any(d<=distance+tolerance for d in unresolved):raise ValueError("nearer_surface_unresolved")
        ids=sorted(h for h,(d,_) in eligible.items() if d<=distance+tolerance)
        heights={Decimal(str(eligible[h][1]["z"])) for h in ids}
        if len(heights)!=1:raise ValueError("conflicting_nearest_observations")
        ground=heights.pop();method="nearest_valid_survey"
    value=(ground+Decimal(str(delta))).quantize(Decimal(1).scaleb(-digits),rounding=ROUND_HALF_UP)
    return format(value,"f"),dict(method=method,key=site,surface=q["surface"],scope_evidence=q["scope_evidence"],
        selected=[dict(source=h,point=xy(eligible[h][1]["point"]),z=eligible[h][1]["z"],distance=eligible[h][0],
                       surface_evidence=eligible[h][1]["surface_evidence"]) for h in ids],
        ground=str(ground),adjustment=delta,design_basis=q["design_basis"],range_evidence=interval and interval["range_evidence"])


def field_grade(control):
    """Apply an already identified same-surface engineering basis, in drawing elevation units."""
    from decimal import Decimal, ROUND_HALF_UP
    basis = control["field_grade"]
    readings = basis.get("readings", [])
    if (basis.get("same_surface") is not True or not basis.get("design_basis")
            or not readings or any(not r.get("source") or not isinstance(r.get("z"), (float,int))
                                   or not math.isfinite(r["z"]) for r in readings)):
        raise ValueError("field_basis_unresolved")
    delta = basis.get("adjustment")
    digits = basis.get("decimal_places")
    if not isinstance(delta,(float,int)) or not math.isfinite(delta) or type(digits) is not int or digits<0:
        raise ValueError("design_adjustment_unresolved")
    target = xy(control["point"])
    if basis.get("method")=="representative" and len(readings)==1:
        z = readings[0]["z"]
    elif basis.get("method")=="road_station" and len(readings)==2:
        # Station is metric chainage on the same finite, native LINE/ARC route.
        # The caller establishes the bank/surface, identifies any intervening grade break,
        # and passes chainages from the corresponding saved geometry.
        axis=basis.get("axis")
        if (not axis or any(r.get("axis")!=axis for r in readings)
                or basis.get("continuous_grade_interval") is not True):
            raise ValueError("road_grade_interval_unresolved")
        s0,s1=[r.get("station") for r in readings]
        st=basis.get("station")
        if not all(isinstance(v,(int,float)) and math.isfinite(v) for v in (s0,s1,st)):
            raise ValueError("road_station_unresolved")
        if s0==s1 or not min(s0,s1)<=st<=max(s0,s1):
            raise ValueError("outside_road_grade_bracket")
        z=readings[0]["z"]+(readings[1]["z"]-readings[0]["z"])*(st-s0)/(s1-s0)
    elif basis.get("method")=="tin" and len(readings)==3:
        a,b,c = [xy(r["point"]) for r in readings]
        def det(u,v,w):
            return (v[0]-u[0])*(w[1]-u[1])-(v[1]-u[1])*(w[0]-u[0])
        area = det(a,b,c)
        if area==0:
            raise ValueError("degenerate_surface_triangle")
        weights = [det(target,b,c)/area, det(a,target,c)/area, det(a,b,target)/area]
        if min(weights)<0:
            raise ValueError("outside_supported_surface")
        z=sum(w*r["z"] for w,r in zip(weights,readings))
    else:
        raise ValueError("field_method_unresolved")
    return format((Decimal(str(z))+Decimal(str(delta))).quantize(Decimal(1).scaleb(-digits),rounding=ROUND_HALF_UP),"f")


def plan_layer(data):
    """Prefer the active native standard. A project exception applies to the whole batch."""
    default = (data.get("plan_elevation_default_layer") or "").strip()
    project = (data.get("plan_elevation_layer") or "").strip()
    reason = (data.get("plan_elevation_layer_reason") or "").strip()
    if project and reason:
        return project
    return default


def placement_reasons(mark,control,sample,version,xy_tolerance):
    """Signed paper measurements from the real viewport, in the reference symbol's local axes."""
    issues=[]
    required=control.get("placement_views",[])
    for view in required:
        observed=(mark.get("paper_placement") or {}).get(view,{})
        reference=(sample.get("paper_placement") or {}).get(view,{})
        if (observed.get("drawing_sha256")!=version or not observed.get("display_evidence")
                or not reference.get("sample_evidence") or not reference.get("role")
                or reference.get("role")!=control.get("placement_role")
                or observed.get("role")!=reference.get("role")):
            issues.append("placement_unread:"+view);continue
        tip=observed.get("world_tip")
        if tip is None or math.dist(xy(tip),xy(control["point"]))>xy_tolerance:
            issues.append("wrong_placement_control:"+view);continue
        for k in ("text_height_mm","triangle_height_mm","text_offset_u_mm","text_offset_v_mm"):
            bounds=(reference.get("ranges") or {}).get(k);v=observed.get(k)
            if (not isinstance(bounds,(list,tuple)) or len(bounds)!=2 or
                    not all(isinstance(x,(float,int)) and math.isfinite(x) for x in bounds) or bounds[0]>bounds[1]
                    or not isinstance(v,(float,int)) or not math.isfinite(v)):
                issues.append("placement_unread:"+view);break
            if not bounds[0]<=v<=bounds[1]:
                issues.append("placement:"+view+":"+k)
        if observed.get("glyphs_readable") is False:issues.append("glyph_obscured:"+view)
        elif observed.get("glyphs_readable") is not True:issues.append("placement_unread:"+view)
    return issues


def audit(data):
    version=data["drawing_sha256"]
    if len(version)!=64 or any(c not in "0123456789abcdef" for c in version.lower()):
        raise ValueError("Missing saved drawing hash")
    tolerance=data["xy_tolerance"]
    if not math.isfinite(tolerance) or tolerance<0:
        raise ValueError("Invalid coordinate tolerance")
    controls={}
    for c in data["controls"]:
        k=c["key"]
        if not k or k in controls:raise ValueError("Duplicate or empty control identity")
        controls[k]=c
    observed=defaultdict(list); other=[]; unknown=[]; handles=set()
    for mark in data["marks"]:
        h=mark["handle"]
        if h in handles or not h:raise ValueError("Native handles must be unique, with visible views combined")
        handles.add(h)
        if mark.get("drawing_role")=="plan":
            observed[mark.get("key")].append(mark)
        elif mark.get("drawing_role")=="section": other.append(h)
        else: unknown.append(mark)
    survey_keys={x.get("key",x.get("site")) for role,sites in data.get("required_sites",{}).items()
                 if role in ("road_endpoint","road_centerline_junction","paving_hatch_center") for x in sites}
    survey_keys.update(x.get("key",x.get("site")) for x in data.get("extra_road_end_sites",[]))
    samples=data["samples"]
    rows=[]
    for k,c in controls.items():
        actual=observed.pop(k,[])
        reasons=[]
        if (data.get("recheck_ground") and k in survey_keys and not
                (c.get("survey_query") or c.get("directed_grade") or (c.get("field_grade") and c.get("explicit_method_evidence")))):
            reasons.append("recheck_ground_not_legacy_value")
        if c.get("survey_query") is not None or c.get("directed_grade") is not None:
            c=dict(c)
            try:
                value,basis=surface_grade(c,version,tolerance)
                if c.get("value") not in (None,value) and c.get("value_origin")!="provisional" and not c.get("directed_grade"):
                    raise ValueError("different_current_control_verify_authority")
                c.update(value=value,height_basis=basis)
            except (ValueError,KeyError,TypeError,ArithmeticError) as exc:
                reasons.append("field_grade:"+str(exc))
        elif c.get("field_grade") is not None:
            c = dict(c)
            try:
                value = field_grade(c)
            except (ValueError, KeyError, TypeError, ArithmeticError) as error:
                reasons.append("field_grade:" + str(error))
            else:
                if c.get("value") is not None and c["value"] != value:
                    reasons.append("field_grade_conflicts_with_control")
                else:
                    c.update(value=value,height_basis=c["field_grade"])
        if c.get("engineering_status") in ("conflict", "unresolved"):
            reasons.append("resolve_engineering_basis")
        required=set(c.get("required_views",[]))
        forbidden=set(data.get("hide_views",[]))|set(c.get("hide_views",[]))
        if required & forbidden:raise ValueError("Conflicting viewport policy for "+k)
        if not c.get("source") or c.get("point") is None or not required:
            reasons.append("confirm_control")
        if c.get("value") is None or not c.get("height_basis"):
            reasons.append("confirm_height")
        sample=samples.get(c.get("sample"),{})
        if (sample.get("drawing_role")!="plan" or not sample.get("basis") or not sample.get("style")
                or not sample.get("rxclass")):
            reasons.append("select_plan_sample")
        suspect=[m["handle"] for m in unknown if m.get("key")==k]
        if not actual and c.get("point") is not None:
            for m in data["marks"]:
                if m.get("drawing_role")!="section" and not m.get("key") and m.get("tip") is not None and math.dist(xy(m["tip"]),xy(c["point"]))<=tolerance:
                    suspect.append(m["handle"])
        if suspect:reasons.append("check_unbound_existing")
        if reasons:
            state="pending"
        elif not actual:
            state="create"
        elif len(actual)>1:
            state="check_duplicates"
        else:
            m=actual[0]
            if m.get("rxclass")!=sample["rxclass"]:reasons.append("native_type")
            if math.dist(xy(m["tip"]),xy(c["point"]))>tolerance:reasons.append("anchor")
            if m.get("value")!=c["value"]:reasons.append("display_value")
            expected_layer=plan_layer(data)
            if expected_layer:
                if not m.get("layer"):
                    reasons.append("layer_unread")
                elif m["layer"] != expected_layer:
                    reasons.append("target_layer")
            for prop,needed in sample["style"].items():
                if prop not in (m.get("style") or {}):
                    reasons.append("style_unread:"+prop)
                    continue
                got=(m.get("style") or {}).get(prop)
                tol=sample.get("tolerances",{}).get(prop)
                if tol is None:
                    matches=got==needed
                else:
                    if not math.isfinite(tol) or tol<0:raise ValueError("Invalid sample tolerance")
                    matches=isinstance(got,(int,float)) and abs(got-needed)<=tol
                if not matches:reasons.append("style:"+prop)
            reasons.extend(placement_reasons(m,c,sample,version,tolerance))
            if "visible_views" not in m:reasons.append("visibility_unread")
            else:
                visible=set(m["visible_views"])
                reasons.extend("missing_view:"+v for v in sorted(required-visible))
                reasons.extend("unexpected_view:"+v for v in sorted(forbidden&visible))
            state="adjust_existing" if reasons else "matched"
        rows.append(dict(key=k,action=state,reasons=reasons,handles=[m["handle"] for m in actual],
                         possible_unbound=sorted(set(suspect)),point=c.get("point"),value=c.get("value"),
                         source=c.get("source"),height_basis=c.get("height_basis"),sample=c.get("sample"),
                         required_views=sorted(required)))
    inventories = dict(data.get("required_sites", {}))
    archived_ends = "road_endpoint" not in inventories and "extra_road_end_sites" in data
    if archived_ends:
        inventories["road_endpoint"] = [dict(item, key=item.get("key", item["site"]))
                                        for item in data["extra_road_end_sites"]]
    coverage = required_coverage(inventories, rows, tolerance)
    if archived_ends:
        coverage["road_endpoint"]["inventory_basis"] = "legacy_list_only_verify_physical_route_extent"
    recheck={}
    if data.get("change_events"):
        from runpy import run_path
        fn=run_path(str(Path(__file__).resolve().parents[2]/"cad-check-review/scripts/annotation_recheck.py"))["recheck_plan"]
        recheck["dependent_recheck"]=fn(version,data["change_events"],data.get("stage_observations",[]))
    return dict(drawing_sha256=version,controls=rows,other_roles=other,**recheck,
                required_site_coverage=coverage,
                unmatched_plan_handles=[m["handle"] for group in observed.values() for m in group],
                unknown_role_handles=[m["handle"] for m in unknown],
                scope="declared controls only; check completeness against current plan features and final printed views")


def adjustment_priority(control, row):
    """Work order only. Required controls are never waived by their priority."""
    reasons=set(row.get("reasons",()))
    fix_control=(control.get("directed_grade") is not None or
        bool(reasons & {"anchor","display_value","confirm_height","confirm_control","control_position_mismatch"})
        or any(reason.startswith(("wrong_placement_control:", "field_grade:")) for reason in reasons))
    if fix_control:
        return 0,"verify_or_restore_control"
    if row.get("site_roles") or control.get("must_keep") or control.get("grade_role") in (
            "grade_endpoint","grade_break","crest","sag","verified_grade_control"):
        return 1,"required_engineering_control"
    if not reasons or any(reason.startswith(("glyph_obscured:", "missing_view:", "placement:")) for reason in reasons):
        return 2,"remaining_display_and_legibility"
    return 3,"other_adjustment"


def batch_work(data, result):
    """One read of the current snapshot, one table of controls, and one union of views."""
    sites = defaultdict(list)
    for role, group in result["required_site_coverage"].items():
        for site in group.get("outstanding", []):
            sites[site["key"]].append((role, site))
    by_key = {c["key"]: c for c in data["controls"]}
    groups = {"create": [], "adjust_existing": [], "resolve": []}
    views = set()
    for row in result["controls"]:
        action = row["action"]
        if action == "matched" and not sites[row["key"]]:
            continue
        control = by_key[row["key"]]
        reasons = list(row["reasons"])
        for _, site in sites[row["key"]]:
            if site["reason"] == "control_position_mismatch":
                reasons.append(site["reason"])
        # Existing visual/style repairs keep their identity; no new mark on unresolved evidence.
        bucket = action if action in ("create", "adjust_existing") and "control_position_mismatch" not in reasons else "resolve"
        item = dict(row, reasons=reasons, site_roles=[role for role,_ in sites[row["key"]]])
        item["engineering_status"] = control.get("engineering_status")
        if any(r.startswith(("style_unread:", "layer_unread", "visibility_unread","placement_unread:","wrong_placement_control:")) for r in reasons):
            bucket = "resolve"
        if control.get("engineering_status") in ("conflict", "unresolved"):
            bucket = "resolve"
        item["priority"],item["priority_reason"]=adjustment_priority(control,item)
        groups[bucket].append(item)
        if bucket != "resolve":
            views.update(row["required_views"])
    missing = [dict(site, role=role) for key, entries in sites.items() if key not in by_key for role,site in entries]
    for group in groups.values():
        group.sort(key=lambda item:item["priority"])
    # These are work groups, not CAD commands or proof of final grade approval.
    return dict(drawing_sha256=result["drawing_sha256"], groups=groups, missing_controls=missing,
                **({"dependent_recheck":result["dependent_recheck"]} if "dependent_recheck" in result else {}),
                affected_views=sorted(views), required_site_coverage=result["required_site_coverage"],
                unmatched_plan_handles=result["unmatched_plan_handles"],unknown_role_handles=result["unknown_role_handles"])


def native_create_packet(data, plan, drawing, output, receipt):
    """Serialize ready create rows for the existing project executor; never enqueue or open CAD."""
    controls={c["key"]:c for c in data["controls"]}
    create=[]; held={}
    for row in plan["groups"]["create"]:
        control=controls[row["key"]]
        sample=data["samples"][row["sample"]]
        geometry=control.get("source_handles")
        layer=plan_layer(data)
        style=sample.get("style",{})
        font=style.get("font") or style.get("FontStyle")
        scale=style.get("scale",style.get("Scale"))
        if not (isinstance(geometry,list) and geometry and all(isinstance(h,str) and h for h in geometry)
                and layer and sample.get("donor_handle") and font and isinstance(scale,(int,float)) and scale>0):
            held[row["key"]]="resolve_source_layer_or_plan_donor"
            continue
        if set(row.get("site_roles",())) & {"road_endpoint","road_centerline_junction","paving_hatch_center"}:
            if not (control.get("survey_query") or control.get("directed_grade") or
                    (control.get("field_grade") and control.get("explicit_method_evidence"))):
                held[row["key"]]="identify_nearest_same_surface_or_explicit_site_basis"
                continue
        item={k:row[k] for k in ("key","point","value","source","required_views")}
        basis=row["height_basis"]
        item.update(height_basis=basis if isinstance(basis,str) else json.dumps(basis,ensure_ascii=False),
                    target_layer=layer,source_handles=geometry,donor=sample["donor_handle"],font=font,scale=scale)
        create.append(item)
    return dict(input=str(drawing.resolve()),sha256=plan["drawing_sha256"].lower(),plan_elevation_layer=plan_layer(data),output=str(output.resolve()),
                receipt=str(receipt.resolve()),xy_tolerance=data["xy_tolerance"],create=create,held=held)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot",type=Path)
    parser.add_argument("--drawing",type=Path,help="Verify the bound saved DWG before consuming a worklist")
    parser.add_argument("--batch-plan",action="store_true",help="Group all controls by next action and union the affected viewports")
    parser.add_argument("--native-create",nargs=2,type=Path,metavar=("NEW_DWG","NEW_RECEIPT"),
                        help="Print an offline create packet; saved drawing and project-native bindings required")
    parser.add_argument("--recheck-ground",action="store_true",help="Re-evaluate also previously matched road and plaza marks")
    args=parser.parse_args()
    if args.native_create and not args.drawing:
        parser.error("--native-create needs --drawing for same-version input")
    data=json.loads(args.snapshot.read_bytes())
    if args.recheck_ground:data["recheck_ground"]=True
    if args.drawing:
        digest=hashlib.sha256()
        with args.drawing.open("rb") as stream:
            for block in iter(lambda:stream.read(1024*1024),b""):digest.update(block)
        if digest.hexdigest()!=data["drawing_sha256"].lower():parser.error("saved drawing version changed")
    result=audit(data)
    if args.batch_plan or args.native_create:
        result=batch_work(data,result)
    if args.native_create:
        result=native_create_packet(data,result,args.drawing,*args.native_create)
    print(json.dumps(result,ensure_ascii=False,indent=2))
