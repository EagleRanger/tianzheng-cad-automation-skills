"""Paper-space ordering and scoped exceptions for a mixed dimension sheet. No CAD writes."""
import math


def radius_after_angle(arrow, free_end, radius_ink, angle_ink, *, same_side, gap, max_length,
                       endpoint_tolerance, ink_source, avoid_angle_text=False):
    """All coordinates in the same actual view, glyphs as stroke points/contours."""
    if not radius_ink or (avoid_angle_text and not angle_ink) or ink_source!="actual_glyphs":
        return {"action":"measure_ink"}
    if not all(math.isfinite(x) and x>=0 for x in (gap,max_length,endpoint_tolerance)):
        raise ValueError("Invalid sample limits")
    p=arrow
    length=math.dist(free_end,p)
    if not math.isfinite(length) or length<=0:raise ValueError("Finite radial rod required")
    u=[(q-x)/length for q,x in zip(free_end,p)]
    def proj(ink):
        if not all(len(pt)==2 and all(map(math.isfinite,pt)) for curve in ink for pt in curve):
            raise ValueError("Unreadable glyph geometry")
        return [sum((pt[i]-p[i])*u[i] for i in (0,1)) for curve in ink for pt in curve]
    rs,angles=proj(radius_ink),proj(angle_ink or [])
    if not rs or (avoid_angle_text and not angles):return {"action":"measure_ink"}
    lo,hi=min(rs),max(rs)
    width=hi-lo
    if width<=0:raise ValueError("Degenerate radius glyphs")
    edge=max(angles) if angles else None
    # In the normal road pass the continuous dimensions are fixed. A projection
    # shortfall is reported for review; on a curved road it is not proof of contact.
    use_gap = same_side and avoid_angle_text
    needed=max(length,edge+gap+width) if use_gap else length
    clearance=lo-edge if edge is not None else None
    if needed>max_length:
        action="review_same_arc_clearance" if avoid_angle_text else "review_same_side_length"
    elif abs(hi-length)>endpoint_tolerance or (use_gap and clearance<gap):
        action="plan_free_end_and_text"
    else:
        action="keep_subject_to_neighbour_check"
    return dict(action=action,needed_length=needed,rod_extension=needed-length,
                projection_gap_shortfall=max(0.,gap-clearance) if same_side and clearance is not None else None,automatic_side_change=False,
                text_shift_along=needed-hi,end_error=hi-length,along_gap=clearance,
                angle_outer=edge,radius_width=width,free_end=[p[i]+needed*u[i] for i in (0,1)])


def plaza_scope(snapshot, expected):
    """Only physical plaza dimension keys can be waived; nearby shared road/grid roles remain active."""
    rows=snapshot.get("plaza_reviews",[])
    if not rows:return {},[]
    stage=snapshot.get("project_stage")
    prelim=stage in ("pre_construction","feasibility","preliminary_design","concept","初设","初步设计","可研","可行性研究","方案")
    by_pair={}
    for f in snapshot["features"]:
        if (f["kind"] not in ("arc","line","length_interval") or not f.get("plaza")
                or f.get("physical_role")!="paving_plaza" or f.get("shared_required") or f.get("must_keep")):
            continue
        for v in f["views"]:
            key=(v,str(f["source"]),str(f["segment"]))
            if key in by_pair and by_pair[key]!=f:raise ValueError("Conflicting plaza identity")
            by_pair[key]=f
    waived={};results=[];seen=set()
    for review in rows:
        view,plaza=review["view"],review["plaza"]
        if (view,plaza) in seen:raise ValueError("Duplicate plaza review")
        seen.add((view,plaza))
        if (review.get("drawing_sha256")!=snapshot["drawing_sha256"]
                or not review.get("evidence") or not review.get("first_pass_reviewed")):
            results.append(dict(view=view,plaza=plaza,action="retain_requirements_pending_review"));continue
        keys={k for k in expected if k[0]==view and by_pair.get(k[:3],{}).get("plaza")==plaza
              and k[3] in ("linear","station_length","included_angle_deg","arc_length","radius")}
        if not keys:raise ValueError("No scoped physical plaza dimensions")
        crowded={tuple(map(str,k)) for k in review.get("unplaceable_radii",[])}
        if not crowded<={(k[1],k[2]) for k in keys if k[3]=="radius"}:
            raise ValueError("Unbound radius exception")
        if crowded and not review.get("radius_alternatives_checked"):
            raise ValueError("Unresolved radius placement")
        clash=review.get("inner_outer_conflict") is True
        if clash and not any(by_pair[k[:3]].get("outline")=="main_outer" for k in keys):
            raise ValueError("Identify the main outer contour")
        if clash and type(review.get("outer_alone_readable")) is not bool:
            raise ValueError("Review outer contour alone")
        if not prelim:
            if stage not in ("施工图","施工图设计","construction","construction_drawing"):
                results.append(dict(view=view,plaza=plaza,action="retain_requirements_pending_review"));continue
            needs=[k for k in keys if (k[3]=="radius" and k[1:3] in crowded) or
                   (clash and (review["outer_alone_readable"] is False or by_pair[k[:3]].get("outline")=="inner_or_secondary"))]
            results.append(dict(view=view,plaza=plaza,action="enlarged_detail_required",keys=sorted(needs),evidence=review["evidence"]))
            continue
        if not clash and crowded and review.get("continuous_readable") is not True:
            results.append(dict(view=view,plaza=plaza,action="check_continuous_readability"));continue
        for k in keys:
            reason=None
            if clash and review["outer_alone_readable"] is False:reason="plaza_outline_unreadable"
            elif clash and by_pair[k[:3]].get("outline")=="inner_or_secondary":reason="main_outer_only"
            elif k[3]=="radius" and k[1:3] in crowded:reason="radius_unplaceable"
            if reason:waived[k]=reason
        results.append(dict(view=view,plaza=plaza,action="reviewed",evidence=review["evidence"]))
    return waived,results


def coordinate_batches(features):
    """Schedule physical controls first; classify by actual engineering role, not layer or proximity."""
    groups={"road_or_protected":set(),"other":set(),"plaza_outer":set(),"plaza_secondary":set()}
    for f in features:
        if f["kind"] not in ("coordinate","primary_coordinate"):continue
        if f.get("shared_required") or f.get("must_keep") or f.get("physical_role") in ("road","road_control","road_endpoint","road_intersection","road_setting_out_turn","independent_reference"):
            group="road_or_protected"
        elif f.get("physical_role")=="paving_plaza" and f.get("plaza") and f.get("outline") in ("main_outer","inner_or_secondary"):
            group="plaza_outer" if f["outline"]=="main_outer" else "plaza_secondary"
        else:group="other"
        groups[group].update((str(v),str(f["source"]),str(f["segment"]),"coordinate") for v in f["views"])
    assigned=set()
    for group,keys in groups.items():
        groups[group]=sorted(keys-assigned)
        assigned.update(keys)
    return groups


def coordinate_plaza_scope(snapshot, expected):
    reviews=snapshot.get("plaza_coordinate_reviews",[])
    if not reviews:return {},[]
    groups=coordinate_batches(snapshot["features"])
    protected=set(groups["road_or_protected"])
    measured={(str(m["view"]),str(m["source"]),str(m["segment"]),"coordinate") for m in snapshot["observed"]
              if m.get("role")=="coordinate" and m.get("verified") is True and m.get("handle") and m.get("evidence")}
    stage=snapshot.get("project_stage")
    prelim=stage in ("pre_construction","feasibility","preliminary_design","concept","初设","初步设计","可研","可行性研究","方案")
    construction=stage in ("施工图","施工图设计","construction","construction_drawing")
    result={};decisions=[];seen=set()
    for review in reviews:
        v,plaza=review["view"],review["plaza"]
        if (v,plaza) in seen:raise ValueError("Duplicate plaza coordinate review")
        seen.add((v,plaza))
        keys={(v,str(f["source"]),str(f["segment"]),"coordinate") for f in snapshot["features"]
              if v in f["views"] and f.get("plaza")==plaza and f.get("physical_role")=="paving_plaza"} & expected
        if not keys:raise ValueError("Missing plaza coordinate control scope")
        ok=(review.get("drawing_sha256")==snapshot["drawing_sha256"] and review.get("evidence")
            and v in snapshot.get("complete_source_sheets",[]) and review.get("road_controls_checked") is True
            and not {k for k in protected & expected if k[0]==v} - measured)
        if not ok or not (prelim or construction):
            decisions.append(dict(view=v,plaza=plaza,action="retain_until_road_and_sheet_review"));continue
        if review.get("after_leader_adjustment_crowded") is not True:continue
        outer=keys.intersection(groups["plaza_outer"]);secondary=keys.intersection(groups["plaza_secondary"])
        if not outer or type(review.get("outer_alone_readable")) is not bool:
            decisions.append(dict(view=v,plaza=plaza,action="check_main_outer_coordinates"));continue
        omit=secondary if review["outer_alone_readable"] else outer|secondary
        if construction:
            decisions.append(dict(view=v,plaza=plaza,action="enlarged_detail_required",keys=sorted(omit),evidence=review["evidence"]))
        else:
            reason="plaza_secondary_coordinate" if review["outer_alone_readable"] else "plaza_coordinates_unreadable"
            result.update({key:reason for key in omit})
            decisions.append(dict(view=v,plaza=plaza,action="coordinate_density_reviewed",evidence=review["evidence"]))
    return result,decisions


def density_omissions(snapshot, expected):
    """Apply the same separately evidenced dimension and coordinate rules to planning and audit."""
    omitted, decisions = plaza_scope(snapshot, expected)
    coordinate_omitted, coordinate_decisions = coordinate_plaza_scope(snapshot, expected)
    omitted.update(coordinate_omitted)
    return omitted, decisions + coordinate_decisions


def detail_coverage(snapshot, required, plaza_reviews):
    """An unreadable control remains required until covered in an issued enlarged view."""
    construction=snapshot.get("project_stage") in ("施工图","施工图设计","construction","construction_drawing")
    needed={k for review in plaza_reviews if review.get("action")=="enlarged_detail_required" for k in review["keys"]}
    for item in snapshot.get("construction_crowding",[]):
        key=tuple(str(item[k]) for k in ("view","source","segment","role"))
        if not construction or key not in required:
            raise ValueError("Crowding must refer to an actual construction-sheet requirement")
        if item.get("drawing_sha256")!=snapshot["drawing_sha256"] or not item.get("evidence"):
            raise ValueError("Crowding needs current main-sheet evidence")
        needed.add(key)
    resolved={}
    for ref in snapshot.get("detail_transfers",[]):
        key=tuple(str(ref[k]) for k in ("view","source","segment","role"))
        if key not in needed:continue
        dest=ref.get("detail_view")
        sheet=snapshot.get("detail_sheets",{}).get(dest,{})
        rev=sheet.get("drawing_sha256")
        if (not dest or dest==key[0] or not isinstance(rev,str) or len(rev)!=64
                or any(c not in "0123456789abcdef" for c in rev.lower())
                or ref.get("main_sha256")!=snapshot["drawing_sha256"] or ref.get("detail_sha256")!=rev
                or sheet.get("geometry_sha256")!=rev or sheet.get("native_sha256")!=rev
                or sheet.get("plot_sha256_source")!=rev or not sheet.get("plot_evidence")
                or not sheet.get("sheet_number") or ref.get("destination_number")!=sheet["sheet_number"]
                or not ref.get("locator_verified") or not ref.get("locator_evidence")):continue
        main_scale=ref.get("main_scale_denominator");detail_scale=sheet.get("scale_denominator")
        if not all(isinstance(x,(float,int)) and math.isfinite(x) and x>0 for x in (main_scale,detail_scale)) or detail_scale>=main_scale:continue
        marks=[m for m in sheet.get("observed",[]) if
               tuple(str(m.get(k,"")) for k in ("source","segment","role"))==key[1:] and m.get("view")==dest
               and m.get("verified") is True and m.get("readable") is True and m.get("handle") and m.get("evidence")]
        if marks:resolved[key]=dict(view=dest,sheet=sheet["sheet_number"],handles=[m["handle"] for m in marks])
    return needed,resolved


def phase_worklist(items, affected_views, approved_views):
    """Keep all views of a shared object together. Unknown views stay in the local work queue."""
    ready=[];held=[]
    for item in items:
        key=(str(item.get("source","")),str(item.get("segment",""))) if item.get("source") else None
        name="/".join(key) if key else item.get("handle",item.get("h",""))
        views=set(affected_views.get(name,[]))
        missing=sorted(views-set(approved_views))
        if views and not missing:ready.append(item)
        else:held.append({"item":item,"key":name,"missing_views":missing,"unknown_views":not views})
    return ready,held


def approved_base_views(saved_sha, stage, read_json, phase="continuous", *, require_issued=False):
    """Resolve a plotted, reviewed first pass and explicitly unchanged/inherited views."""
    if stage.get("current_sha256")!=saved_sha:return set()
    base=stage["base_sha256"]
    audit=read_json(stage["inventory"]);plot=read_json(stage["plot"])
    if (not base or audit.get("sha256")!=base or plot.get("sha256")!=base
            or audit.get("status")!="READ_ONLY" or plot.get("status")!="PLOTTED"):
        return set()
    from pathlib import Path
    import hashlib
    outputs={x["code"]:x["output"] for x in plot["completed"]}
    visible={v for e in audit["model"] if e.get("rx") in
             ("TDbRadiusDim","AcDbRadialDimension","AcDbRadialDimensionLarge") for v in e.get("visible",[])}
    if phase not in ("continuous","radius","coordinate"):raise ValueError("Unknown visual stage")
    issued = None
    issued_report = None
    complete_objects = set()
    if (require_issued or "issued_scope" in stage) and phase in ("continuous", "radius"):
        from issued_dimension_coverage import issued_coverage
        scope = stage.get("issued_scope") or stage.get(phase + "_scope")
        if not scope or scope.get("drawing_sha256") != base:
            return set()
        try:
            issued_report = issued_coverage(scope, (), phase)
            issued = issued_report["sheets"]
            complete_objects = {(m["handle"],m["component"]) for s in issued.values() for m in s["marks"]}
        except (OSError, ValueError, KeyError, TypeError):
            return set()
    approved=set()
    continuous = stage.get("continuous_scope") if phase == "continuous" else None
    blocked_views = set()
    if continuous is not None:
        if continuous.get("drawing_sha256") != base:
            return set()
        from dimension_coverage import CONTINUOUS_ROLES, audit_depth
        coverage = audit_depth(continuous, _issued=issued_report)
        blocked_views.update(coverage["unverified_source_sheets"])
        blocked_views.update(key[0] for key in coverage["continuous_missing"])
        blocked_views.update(row["key"][0] for row in coverage["continuous_reverse"])
        blocked_views.update(key[0] for key, _ in coverage["continuous_duplicates"])
        blocked_views.update(key[0] for key in coverage["omitted_but_visible"] if key[-1] in CONTINUOUS_ROLES)
        blocked_views.update(coverage["continuous_paper_findings"])
        blocked_views.update(key[0] for key in coverage["detail_pending"] if key[-1] in CONTINUOUS_ROLES)
    for code,review in stage.get("reviewed",{}).items():
        spacing_refs=stage.get("radius_spacing_by_view") or (stage.get("issued_scope") or {}).get("radius_spacing_by_view",{})
        frozen_target=stage.get("required_paper_spacing",{}).get(code)
        if phase=="radius" and frozen_target is not None and code not in spacing_refs:continue
        if phase=="radius" and code in spacing_refs:
            from runpy import run_path
            spacing=run_path(str(Path(__file__).with_name("radius_text_spacing.py")))
            if issued is not None:
                locations=issued.get(code,{}).get("viewport_review",{}).get("locations")
                if not isinstance(locations,list):continue
                printed={m["handle"] for m in locations if m.get("role")=="radius"}
            else:
                printed={e["h"] for e in audit["model"] if e.get("rx") in
                         ("TDbRadiusDim","AcDbRadialDimension","AcDbRadialDimensionLarge") and code in e.get("visible",[])}
            try:
                if frozen_target is not None and spacing["target"](spacing_refs[code])!=frozen_target:continue
                if not spacing["audit_sheet"](spacing_refs[code],review.get("radius_text_spacing"),view=code,
                        drawing_sha256=base,plot_sha256=review.get("plot_sha256"),handles=printed):continue
            except (KeyError,TypeError,ValueError,IndexError):continue
        if issued is not None:
            sheet = issued.get(code, {})
            if not sheet.get("verified") or ((sheet["printed_here"] or sheet["no_required_reason"])
                    and sheet.get("plot_sha256") != review.get("plot_sha256")):
                continue
        if continuous is not None:
            scope = continuous.get("required_sheets", [])
            paper = continuous.get("continuous_visual", {}).get(code, {})
            if code in blocked_views or code not in scope or paper.get("plot_sha256") != review.get("plot_sha256"):
                continue
        if phase!="continuous" and (stage.get("phase")!=phase or not review.get("previous_review_evidence")):continue
        if phase=="radius" and issued is None and code not in visible and not review.get("no_radius_required_evidence"):continue
        from dimension_coverage import remaining_blockers
        if (code not in outputs or (phase=="continuous" and code in visible) or remaining_blockers(review.get("blocking"),complete_objects)!=[]
                or not review.get("actual_sheet_review") or not review.get("fixed_geometry_fingerprint")):
            continue
        if base!=saved_sha and stage.get("current_fixed_geometry",{}).get(code)!=review["fixed_geometry_fingerprint"]:
            continue
        try:
            with Path(outputs[code]).open("rb") as stream:
                if hashlib.file_digest(stream,"sha256").hexdigest()!=review.get("plot_sha256"):continue
        except OSError:
            continue
        approved.add(code)
    return approved


def mixed_review_coverage(required_views, version, stages, read_json):
    """Verify each sheet's continuous -> radius -> coordinate actual-view evidence in order."""
    previous={};pending={};views=set(required_views)
    for phase in ("continuous","radius","coordinate"):
        record=stages.get(phase) or {}
        if phase=="radius" and "radius_spacing_targets" in stages:
            record=dict(record,required_paper_spacing=stages["radius_spacing_targets"],
                        radius_spacing_by_view=stages.get("radius_spacing_by_view") or record.get("radius_spacing_by_view",{}))
        current=record.get("current_sha256")
        approved=approved_base_views(current,record,read_json,phase,require_issued=True) if current else set()
        if phase=="coordinate" and current!=version:approved=set()
        for view in views:
            row=record.get("reviewed",{}).get(view,{})
            if (view not in approved or (phase!="continuous" and (
                    view not in previous or row.get("previous_review_evidence")!=previous[view]))):
                pending.setdefault(view,phase)
        previous={view:record["reviewed"][view]["plot_sha256"] for view in views-pending.keys()}
    return {"pending":pending,"complete":bool(views) and not pending}


def build_glyph_index(native, inventory, font_dir, tolerance):
    """Exact-source SHX stroke paths in model XY, only for supported numeric lettering.
    All contours are rendered on the same plane; unresolved fonts/runs get no ink credit.
    """
    from pathlib import Path
    from ezdxf.fonts.shapefile import GlyphCache,readfile
    if native.get("sha256")!=inventory.get("sha256") or not native.get("sha256"):
        raise ValueError("Geometry and lettering versions differ")
    if not math.isfinite(tolerance) or tolerance<=0:raise ValueError("Invalid endpoint tolerance")
    fonts={p.stem.casefold():p for p in Path(font_dir).glob("*.shx")}
    cache={};views={};missing=[]
    visible={r["h"]:r.get("visible",[]) for r in inventory["model"]}
    for row in native["rows"]:
        if not visible.get(row["h"]):continue
        glyphs=[]
        try:
            for line in row["text"]:
                runs=line.get("ink_runs")
                if not runs:raise ValueError("no native runs")
                for run in runs:
                    text=run["content"].replace("%%d","°").replace("%%D","°")
                    if not text or any(ch not in "0123456789Rr.,-+° " for ch in text):
                        raise ValueError("unsupported lettering")
                    font_path=fonts.get(Path(run["font"]).stem.casefold())
                    if not font_path:raise ValueError("unverified font")
                    if font_path not in cache:cache[font_path]=GlyphCache(readfile(str(font_path)))
                    cos,sin=math.cos(run["rotation"]), math.sin(run["rotation"])
                    ox,oy=run["origin"]
                    for glyph in cache[font_path].get_text_glyph_paths(text,run["height"],run["width_factor"]):
                        for curve in glyph.sub_paths():
                            pts=[[ox+p.x*cos-p.y*sin,oy+p.x*sin+p.y*cos] for p in curve.flattening(tolerance)]
                            if len(pts)>1:glyphs.append(pts)
            if not glyphs:raise ValueError("no projected ink")
        except (KeyError,ValueError,OSError) as exc:
            missing.append(dict(handle=row["h"],reason=str(exc)));continue
        for view in visible[row["h"]]:views.setdefault(view,{})[row["h"]]=glyphs
    return dict(sha256=native["sha256"],views=views,missing=missing)


if __name__=="__main__":
    from pathlib import Path
    import argparse,json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("native",type=Path)
    parser.add_argument("inventory",type=Path)
    parser.add_argument("font_dir",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--flatten",type=float,required=True)
    parser.add_argument("--end-tolerance",type=float,required=True)
    args=parser.parse_args()
    data=build_glyph_index(json.loads(args.native.read_bytes()),json.loads(args.inventory.read_bytes()),args.font_dir,args.flatten)
    data["model_endpoint_tolerance"]=args.end_tolerance
    args.output.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")),encoding="utf8")
