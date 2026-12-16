"""Execute and audit the same paper-mm clearance rule for plotted Tianzheng stroke text."""
import math
import hashlib
import json
from functools import lru_cache
from pathlib import Path
from runpy import run_path
from statistics import median


_GEOMETRY_TOLERANCE_MM = 1e-8
_LINE_ROLES = {
    "adjacent_arc", "extension_tick", "heavy_boundary",
    "paving_hatch", "paving_boundary", "annotation_rod",
}


def _number(x, *, positive=False):
    if type(x) not in (int,float) or not math.isfinite(x) or (x<=0 if positive else x<0):
        raise ValueError("Invalid paper measurement")
    return x


def matches_style(calibration,sample):
    height=calibration.get("paper_text_height_mm")
    observed=sample.get("paper_text_height_mm")
    return ((height is None or (type(observed) in (int,float) and
             math.isclose(_number(height,positive=True),observed,rel_tol=1e-6,abs_tol=1e-8))) and
            ("style_id" not in calibration or sample.get("style_id")==calibration["style_id"]))


def target(calibration):
    base=_number(calibration["baseline_gap_mm"])
    advances=calibration["digit_advances_mm"]
    if not advances or not calibration.get("baseline_ref") or not calibration.get("digit_ref"):
        raise ValueError("Bind the pre-revision reference and measured same-style digit advances")
    if "rod_alignment" in calibration:
        alignment=calibration["rod_alignment"]
        offsets=[alignment["reading_text_near_edge_mm"]]
        if "reading_baseline_offset_mm" in alignment:
            offsets.append(alignment["reading_baseline_offset_mm"])
        angle=_number(alignment["reading_angle_tolerance_deg"])
        _number(alignment["transverse_tolerance_mm"])
        if (not alignment.get("reference") or angle>=90 or
            any(type(offset) not in (int,float) or not math.isfinite(offset) for offset in offsets)):
            raise ValueError("Bind the signed baseline and ink offsets to a same-view radius reference")
    width=median([_number(x,positive=True) for x in advances])
    fingerprint=hashlib.sha256(json.dumps(calibration,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    return dict(baseline_gap_mm=base,digit_advance_mm=width,additional_gap_mm=2*width,target_gap_mm=base+2*width,
                calibration_sha256=fingerprint)


@lru_cache(maxsize=1)
def segment_distance():
    path=Path(__file__).resolve().parents[2]/"cad-check-review/scripts/annotation_clearance.py"
    return run_path(str(path))["_segment_distance"]


def _strokes(item):
    if item.get("ink_source")!="plotted_strokes" or not item.get("handle"):
        raise ValueError("Expected handle-bound paper-mm glyph strokes")
    segments=[]
    for path in item["paths_mm"]:
        if len(path)<2 or any(len(p)!=2 or not all(math.isfinite(v) for v in p) for p in path):
            raise ValueError("Invalid printed stroke path")
        segments.extend(zip(path,path[1:]))
    if not segments:raise ValueError("Missing printed glyph strokes")
    return segments,_number(item["stroke_width_mm"])/2


def plotted_text_pairs(objects, pairs):
    """Check commissioned pairs in the same actual paper viewport, including two radius values."""
    measure=segment_distance();result=[]
    for a,b,required_mm in pairs:
        left,right=objects[a],objects[b]
        if a==b or not left.get("view") or left["view"]!=right.get("view"):raise ValueError("Need a distinct pair in one view")
        if required_mm<0 or not math.isfinite(required_mm):raise ValueError("invalid paper clearance")
        ls,lp=_strokes(left);rs,rp=_strokes(right)
        signed=min(measure(p,q,r,s) for p,q in ls for r,s in rs)-lp-rp
        result.append({"view":left["view"],"handles":[a,b],"net_mm":signed,"readable_spacing":signed>0 and signed>=required_mm})
    return result


def width_text_above_line(glyph, line_start, reading_end, gap_range_mm):
    """Signed distance to own finite dimension line; paper y-up and native reading direction supplied."""
    points,half=_strokes(glyph)
    tangent=_unit(_subtract(reading_end,line_start))
    normal=(-tangent[1],tangent[0])
    gap=min(_dot(_subtract(point,line_start),normal) for pair in points for point in pair)-half
    # The word also needs actual finite support. A near but unrelated infinite line cannot qualify it.
    projections=[_dot(_subtract(point,line_start),tangent) for pair in points for point in pair]
    length=math.hypot(*_subtract(reading_end,line_start))
    low,high=gap_range_mm
    if not all(map(math.isfinite,(low,high))) or not 0<=low<=high:raise ValueError("use a measured paper gap interval")
    return {"signed_near_mm":gap,"within_mother_band":low<=gap<=high and min(projections)>=0 and max(projections)<=length}


def _bounds(segments):
    points=[p for pair in segments for p in pair]
    return min(p[0] for p in points),min(p[1] for p in points),max(p[0] for p in points),max(p[1] for p in points)


def _bounds_gap(a,b):
    return math.hypot(max(0,b[0]-a[2],a[0]-b[2]),max(0,b[1]-a[3],a[1]-b[3]))


def _dot(a,b):
    return a[0]*b[0]+a[1]*b[1]


def _cross(a,b):
    return a[0]*b[1]-a[1]*b[0]


def _subtract(a,b):
    if any(len(p)!=2 or not all(map(math.isfinite,p)) for p in (a,b)):
        raise ValueError("Invalid paper-space point or vector")
    return a[0]-b[0],a[1]-b[1]


def _unit(direction):
    length=_number(math.hypot(*direction),positive=True)
    return direction[0]/length,direction[1]/length


def _ink_side(low, high):
    """Physical side of the directed rod, measured from the complete printed ink."""
    if low >= -_GEOMETRY_TOLERANCE_MM and high > _GEOMETRY_TOLERANCE_MM:
        return 1
    if high <= _GEOMETRY_TOLERANCE_MM and low < -_GEOMETRY_TOLERANCE_MM:
        return -1
    return 0


def _rod_alignment(spec, calibration, u, handedness, band):
    """Use the glyph's real reading direction to transfer the reference's signed baseline."""
    road=_unit(_subtract(spec["road_tangent_paper"],(0,0)))
    start,end=spec["reading_baseline_mm"]
    reading=_unit(_subtract(end,start))
    road_cross=handedness*_cross(road,u)
    side="left" if road_cross>1e-8 else "right" if road_cross< -1e-8 else None
    if spec["road_side"] not in {"left","right"}:
        raise ValueError("Expected the selected side of the oriented source road")
    sense=1 if _dot(u,reading)>=0 else -1
    angle=math.degrees(math.atan2(abs(_cross(u,reading)),abs(_dot(u,reading))))
    actual=handedness*sum(_cross(u,_subtract(p,spec["arrow_mm"])) for p in (start,end))/2
    tolerance=calibration["transverse_tolerance_mm"]+_GEOMETRY_TOLERANCE_MM
    reference=calibration["reading_text_near_edge_mm"]
    low,high=band[1],band[3]
    observed_side=_ink_side(low,high)
    overlap_allowed=(spec.get("allow_own_rod_text_overlap") is True
                     and observed_side==0
                     and "reading_baseline_offset_mm" in calibration)
    target_edge=sense*reference
    reference_side=_ink_side(target_edge,target_edge)
    # A zero reference gap can be reached from either known side. A band that
    # straddles the axis has no single near edge and cannot pick a side for us.
    near_edge=low if observed_side>0 else high if observed_side<0 else None
    glyph_error=None if near_edge is None else near_edge-target_edge
    result=dict(road_side=side,road_side_passes=side==spec["road_side"],reading_sign=sense,
                reading_angle_deg=angle,reading_angle_passes=angle<=calibration["reading_angle_tolerance_deg"]+1e-8,
                rod_normal_offset_mm=actual,reading_normal_offset_mm=sense*actual,
                rod_normal_ink_interval_mm=[low,high],ink_side=observed_side,reference_ink_side=reference_side,
                own_rod_text_overlap=overlap_allowed,
                ink_side_passes=overlap_allowed or bool(observed_side and reference_side in (0,observed_side)),
                rod_normal_text_edge_mm=near_edge,expected_rod_normal_text_edge_mm=target_edge,
                transverse_error_mm=glyph_error,
                text_edge_passes=overlap_allowed or (glyph_error is not None and abs(glyph_error)<=tolerance))
    errors=[] if glyph_error is None else [glyph_error]
    if "reading_baseline_offset_mm" in calibration:
        expected=sense*calibration["reading_baseline_offset_mm"]
        error=actual-expected
        result.update(expected_rod_normal_offset_mm=expected,baseline_error_mm=error,
                      baseline_offset_passes=abs(error)<=tolerance)
        errors.append(error)
    result["transverse_passes"]=result["ink_side_passes"] and all(abs(value)<=tolerance for value in errors)
    if not result["ink_side_passes"]:
        return result,None
    if result["transverse_passes"]:
        return result,0
    low=max(-value-tolerance for value in errors)
    high=min(-value+tolerance for value in errors)
    preferred=-glyph_error if glyph_error is not None else -errors[0]
    return result,min(high,max(low,preferred)) if low<=high else None


def _linework(spec):
    """Keep real edges and neighbouring rods; exempt verified background and the object's own rod."""
    lines=[]
    for item in spec["linework"]:
        role=item["role"]
        if role not in _LINE_ROLES:
            raise ValueError("Expected classified paper linework")
        paths,half=_strokes(item)
        if role=="paving_hatch":
            continue
        if role=="annotation_rod":
            owner=item.get("owner_handle")
            if not isinstance(owner,str) or not owner:
                raise ValueError("Bind the printed rod to its actual annotation handle")
            if owner==spec["radius"]["handle"]:
                continue
        lines.append((item["handle"],role,paths,half))
    return _number(spec["rod_stroke_width_mm"])/2,lines


def _band_intersects(bounds, a, b, pad):
    lo,near,hi,far=bounds
    if _bounds_gap(bounds,_bounds([(a,b)]))>pad+_GEOMETRY_TOLERANCE_MM:
        return False
    if any(lo<=x<=hi and near<=y<=far for x,y in (a,b)):
        return True
    corners=[(lo,near),(hi,near),(hi,far),(lo,far)]
    distance=segment_distance()
    return any(distance(c,d,a,b)<=pad+_GEOMETRY_TOLERANCE_MM
               for c,d in zip(corners,corners[1:]+corners[:1]))


def _line_contacts(strokes, half, rod, rod_half, lines, projection, bounds):
    distance=segment_distance()
    conflicts=[]
    for handle,role,paths,pad in lines:
        rod_contact=any(distance(*rod,c,d)<=rod_half+pad+_GEOMETRY_TOLERANCE_MM for c,d in paths)
        glyph_contact=any(distance(a,b,c,d)<=half+pad+_GEOMETRY_TOLERANCE_MM
                          for a,b in strokes for c,d in paths)
        # The oriented word band also catches a line through the character spacing.
        band_contact=glyph_contact or any(_band_intersects(bounds,projection(c),projection(d),pad) for c,d in paths)
        if rod_contact or band_contact:
            conflicts.append(dict(handle=handle,role=role,rod_contact=rod_contact,
                                  glyph_contact=glyph_contact,text_band_contact=band_contact,
                                  blocking=band_contact or (rod_contact and role!="paving_boundary")))
    return conflicts


def evaluate(spec, *, plan=False):
    """SHX strokes including their printed width. All points use one oriented paper frame."""
    calibration=spec["calibration"]
    rule=target(calibration)
    goal=rule["target_gap_mm"]
    arrow=spec["arrow_mm"];end=spec["free_end_mm"]
    if any(len(p)!=2 or not all(map(math.isfinite,p)) for p in (arrow,end)):
        raise ValueError("Invalid paper-space radius rod")
    length=_number(math.dist(arrow,end),positive=True)
    u=[(b-a)/length for a,b in zip(arrow,end)]
    def projection(p):return sum((x-a)*v for x,a,v in zip(p,arrow,u))
    strokes,half=_strokes(spec["radius"])
    radius_projections=[projection(p) for s in strokes for p in s]
    outer=max(radius_projections)+half
    peers=[]
    for dim in spec["dimensions"]:
        segments,pad=_strokes(dim)
        peers.append((dim["handle"],segments,pad,_bounds(segments)))
    if not peers or len(set(p[0] for p in peers))!=len(peers):
        raise ValueError("Expected distinct neighbouring dimensions in the actual view")
    distance=segment_distance()
    observed={handle:max(0.,min(distance(a,b,c,d) for a,b in strokes for c,d in segments)-half-pad)
              for handle,segments,pad,_ in peers}
    tol=_number(spec["endpoint_tolerance_mm"])
    result=dict(**rule,measured_clearance_mm=min(observed.values()),pair_clearances_mm=observed,
                endpoint_error_mm=outer-length,automatic_side_change=False)
    result["readback_passes"]=min(observed.values())+1e-8>=goal and abs(outer-length)<=tol
    alignment=None
    transverse_shift=0
    normal=(-u[1],u[0])
    if "rod_alignment" in calibration:
        result.update(neighbour_text_passes=min(observed.values())+1e-8>=goal,
                      endpoint_passes=abs(outer-length)<=tol)
        required=("road_tangent_paper","reading_baseline_mm","road_side","linework","rod_stroke_width_mm","paper_y_axis")
        if any(key not in spec for key in required) or spec.get("linework_verified_on_sheet") is not True:
            return dict(result,passes=False,readback_passes=False,verified_on_candidate=False,
                        action="measure_rod_alignment_and_linework")
        if spec["paper_y_axis"] not in {"up","down"}:
            raise ValueError("Provide the actual vertical paper axis direction")
        handedness=1 if spec["paper_y_axis"]=="up" else -1
        normal=tuple(handedness*v for v in normal)
        rod_half,lines=_linework(spec)
        def frame(p):
            return projection(p),_dot(normal,_subtract(p,arrow))

        lo,near,hi,far=_bounds([(frame(a),frame(b)) for a,b in strokes])
        original_band=(lo-half, near-half, hi+half, far+half)
        alignment,transverse_shift=_rod_alignment(spec,calibration["rod_alignment"],u,handedness,original_band)
        contacts=_line_contacts(strokes,half,(arrow,end),rod_half,lines,frame,original_band)
        linework_passes=not any(contact["blocking"] for contact in contacts)
        result.update(**alignment,linework_passes=linework_passes,linework_contacts=contacts)
        result["readback_passes"] &= (alignment["road_side_passes"] and alignment["reading_angle_passes"]
                                      and alignment["transverse_passes"] and linework_passes)
        if plan and not (alignment["road_side_passes"] and alignment["reading_angle_passes"]):
            return dict(result,action="review_side_or_reading_direction",verified_on_candidate=False)
        if not alignment["ink_side_passes"]:
            action="select_same_ink_side_reference" if alignment["ink_side"] else "review_ink_on_rod"
            return dict(result,action=action,passes=False,readback_passes=False,verified_on_candidate=False)
        if plan and transverse_shift is None:
            return dict(result,action="review_baseline_and_glyph_edge",verified_on_candidate=False)
        if plan and _ink_side(original_band[1]+transverse_shift,original_band[3]+transverse_shift)!=alignment["ink_side"]:
            return dict(result,action="review_transverse_shift_crosses_rod",verified_on_candidate=False)
    if not plan:
        result["passes"]=result["readback_passes"]
        return result

    # Keep the original side. First try the existing length with only the text end aligned.
    limit=_number(spec["max_rod_length_mm"],positive=True)
    candidate=_number(spec.get("initial_rod_length_mm",length),positive=True)
    if candidate==length and candidate<=limit and result["readback_passes"]:
        return dict(result,action="keep",required_rod_length_mm=length,text_shift_mm=0,
                    transverse_text_shift_mm=0,paper_text_displacement_mm=[0,0],
                    new_free_end_mm=list(end),verified_on_candidate=True)
    def move(point, rod):
        return tuple(p+(rod-outer)*v+transverse_shift*n for p,v,n in zip(point,u,normal))

    def first_blocker(rod):
        for a,b in strokes:
            x,y=move(a,rod),move(b,rod)
            bbox=(min(x[0],y[0]),min(x[1],y[1]),max(x[0],y[0]),max(x[1],y[1]))
            for _,segments,pad,peer_box in peers:
                threshold=goal+half+pad
                if _bounds_gap(bbox,peer_box)>=threshold:continue
                for c,d in segments:
                    if distance(x,y,c,d)+1e-8<threshold:
                        return a,b,c,d,threshold
        return None

    def candidate_band(rod):
        lo,near,hi,far=original_band
        longitudinal=rod-outer
        return lo+longitudinal,near+transverse_shift,hi+longitudinal,far+transverse_shift

    # For a single finite stroke pair, translations violating a distance threshold
    # form one interval (the difference of two segments plus a disk is convex).
    # Exit only an interval containing the current proposal, so a nearer valid
    # placement cannot be skipped, even with neighbours on both ends of the rod.
    while candidate<=limit:
        blocker=first_blocker(candidate)
        if blocker is not None:
            a,b,c,d,threshold=blocker
            def clear(rod):
                return distance(move(a,rod),move(b,rod),c,d)>=threshold
        else:
            new_end=[x+candidate*v for x,v in zip(arrow,u)]
            contacts=[]
            if alignment is not None:
                moved=[(move(a,candidate),move(b,candidate)) for a,b in strokes]
                contacts=_line_contacts(moved,half,(arrow,new_end),rod_half,lines,frame,candidate_band(candidate))
            blockers=[contact for contact in contacts if contact["blocking"]]
            if not blockers:
                return dict(result,action="align_on_same_side",required_rod_length_mm=candidate,
                            text_shift_mm=candidate-outer,transverse_text_shift_mm=transverse_shift,
                            paper_text_displacement_mm=[x-y for x,y in zip(move(arrow,candidate),arrow)],
                            new_free_end_mm=new_end,candidate_linework_contacts=contacts,
                            verified_on_candidate=True)
            if any(contact["rod_contact"] and contact["role"]!="paving_boundary" for contact in blockers):
                # Once the fixed ray's finite rod has reached this ink, further extension cannot clear it.
                return dict(result,action="review_same_arc_linework",candidate_linework_contacts=blockers,
                            verified_on_candidate=False)
            c,d,pad=next((frame(c),frame(d),pad) for _,_,paths,pad in lines for c,d in paths
                         if _band_intersects(candidate_band(candidate),frame(c),frame(d),pad))
            def clear(rod):
                return not _band_intersects(candidate_band(rod),c,d,pad)
            if not clear(limit):
                return dict(result,action="review_same_arc_linework",candidate_linework_contacts=contacts,
                            verified_on_candidate=False)
        if not clear(limit):break
        lo,hi=candidate,limit
        for _ in range(48):
            mid=(lo+hi)/2
            if mid in (lo,hi):break
            if clear(mid):hi=mid
            else:lo=mid
        candidate=hi
    return dict(result,action="review_same_arc_clearance",verified_on_candidate=False)


def audit_sheet(calibration, sheet, *, view, drawing_sha256, plot_sha256, handles):
    rule=target(calibration)
    if calibration.get("view",view)!=view:return False
    if not isinstance(sheet,dict) or any(sheet.get(k)!=v for k,v in (
            ("view",view),("drawing_sha256",drawing_sha256),("plot_sha256",plot_sha256),
            ("calibration_sha256",rule["calibration_sha256"]))):
        return False
    samples=sheet.get("samples",{})
    if set(samples)!=set(handles):return False
    for handle,sample in samples.items():
        if sample["radius"]["handle"]!=handle or sample.get("neighbours_verified_on_sheet") is not True:
            return False
        if not matches_style(calibration,sample):return False
        if not evaluate(dict(sample,calibration=calibration))["passes"]:return False
    return True

def project_reference(root,codes=None):
    """Read the nearest project's measured rule. Do not inherit a parent project's profile."""
    here=Path(root).resolve()
    for parent in (here,*here.parents):
        state=parent/".project-reasoning"
        scope=state/"cad-approved-scope.json"
        profile=state/"cad-dimension-standards.json"
        if not (scope.is_file() or profile.is_file()):continue
        if not profile.is_file():return None
        if not scope.is_file():raise ValueError("项目尺寸标准缺归属记录")
        job=json.loads(scope.read_bytes());record=json.loads(profile.read_bytes())
        if not job.get('project_id') or job['project_id']!=record['project_id']:raise ValueError("尺寸校准与项目不符")
        if codes and not set(codes)<=set(job['sheets']):raise ValueError("实印图号不属本项目校准范围")
        ref=record['spacing']
        if abs(target(ref)['target_gap_mm']-record['measured_target_mm'])>1e-6:
            raise ValueError("原净距加两倍字宽与项目目标不符")
        return ref
    return None
