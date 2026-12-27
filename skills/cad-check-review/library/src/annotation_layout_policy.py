"""User-approved local annotation policy. Geometry stays in drawing units.

Use actual text glyph envelopes, not whole native entity extents. The latter
include arrows and extension lines and cannot represent text collision.
"""
from math import hypot

POLICY_REVISION = "2026-10-21-native-source-first"


def road_annotation_semantics(values):
    """Read NY_ROAD_SEMANTICS values; an unclassified line stays unclassified.

    The current DWG stores [app, class, nominal_width, evidence_version].
    A layer name or proximity to an old label is not evidence of material.
    This reads a verified binding; it does not classify an unseen drawing.
    """
    from math import isfinite
    unknown = {"class": "REVIEW_REQUIRED", "width": None,
               "eligible_road_dimension": False}
    if not values or len(values) < 4 or values[0] != "NY_ROAD_SEMANTICS":
        return unknown
    kind = values[1]
    if kind not in {"MAIN_3M", "GRAY_2M", "STEPPING_STONE",
                    "BOARDWALK_STAIR_CONNECTOR", "REVIEW_REQUIRED"}:
        return unknown
    try:
        width = float(values[2])
    except (TypeError, ValueError):
        return unknown
    if not isfinite(width) or width < 0 or not values[3]:
        return unknown
    expected = {"MAIN_3M": 3.0, "GRAY_2M": 2.0}
    if kind in expected and abs(width - expected[kind]) > 1e-8:
        return unknown
    return {"class": kind, "width": width,
            "eligible_road_dimension": kind in expected}


def attach_grade_control(display_tip, route, role, candidates):
    """Select one evidenced attachment on this finite route. A display tip is never moved."""
    from math import isfinite
    point = tuple(display_tip[:2])
    if len(point)!=2 or not all(map(isfinite,point)):
        raise ValueError("Invalid display tip")
    attached = {}
    for c in candidates:
        if (c["route"]!=route or c["role"]!=role or not c.get("evidence")
                or c.get("association") not in ("verified_axis_point","verified_endpoint","verified_turn","verified_junction")):
            continue
        q=tuple(c["point"][:2])
        if len(q)!=2 or not all(map(isfinite,q)) or not isfinite(c["station"]):
            raise ValueError("Invalid control attachment")
        attached.setdefault((q,c["station"]),[]).append(c["evidence"])
    if len(attached)!=1:
        return {"status":"unresolved","P":point,"qualified_positions":len(attached)}
    (q,station),proof=next(iter(attached.items()))
    return {"status":"bound","P":point,"Q":q,"station":station,"evidence":proof}


def grade_spans_from_controls(routes):
    """A route is one verified continuous alignment; stations are real finite arc/line chainages."""
    from math import isfinite
    spans=[];excluded=[];unresolved=[]
    for route in routes:
        name=route["route"]
        if not name or not route.get("continuity_evidence"):
            raise ValueError("Continuous route identity and evidence required")
        rows=sorted(route["controls"],key=lambda row:row["station"])
        if any(not isfinite(row["station"]) for row in rows):
            raise ValueError("Unreadable native station")
        # Coincident positioning points can be ignored; ambiguous slope controls must not be bridged.
        previous=None
        logical=[p for p in rows if not (p.get("grade_role")=="position_only" and p.get("role_evidence"))]
        excluded.extend((name,p["id"]) for p in rows if p.get("grade_role")=="position_only" and p.get("role_evidence"))
        seen={}
        for p in logical:seen[p["station"]]=seen.get(p["station"],0)+1
        for point in logical:
            role=point.get("grade_role")
            if (role not in ("grade_endpoint","grade_break","crest","sag","verified_grade_control")
                    or not point.get("role_evidence") or seen[point["station"]]!=1
                    or not isinstance(point.get("z"),(int,float)) or not isfinite(point["z"])):
                unresolved.append((name,point["id"]));previous=None;continue
            if previous is not None:
                spans.append(dict(route=name,pair=[previous["id"],point["id"]],
                                  stations=[previous["station"],point["station"]],z=[previous["z"],point["z"]],
                                  state="level" if previous["z"]==point["z"] else "show",
                                  evidence=[previous["role_evidence"],point["role_evidence"]]))
            previous=point
    return spans,excluded,unresolved


def road_grade_coverage(spans, arrows, length_tolerance, grade_tolerance):
    """Compare an independently qualified set of finite spans with native displayed arrows.
    Stations for tail/tip must come from the matched finite route, in displayed arrow order.
    Hidden symbols do not erase controls. The caller supplies approved merge/visibility policy.
    Unknown or multiply declared finite spans cannot match. In a mixed batch they
    remain open requirements and prevent release. Preserve diagnostics for other
    identified spans. Unscoped identity errors still reject the entire request.
    """
    from math import isfinite, nextafter, inf
    if any(not isfinite(v) or v<0 for v in (length_tolerance,grade_tolerance)):
        raise ValueError("Invalid display tolerances")
    def key(record):
        a,b=record["pair"]
        if a==b: raise ValueError("Repeated control")
        return (record["route"],*sorted((a,b)))
    positioning=[];unresolved_controls=[]
    if isinstance(spans,dict):
        spans,positioning,unresolved_controls=grade_spans_from_controls(spans["continuous_routes"])
    expected,exceptions,seen,blocked={}, {}, set(), {}
    indexed=[]
    for s in spans:
        k=key(s)
        if k in seen:
            blocked[k]="Ambiguous span identity"
        elif s["state"] not in ("show","unresolved","hidden","represented_by_merge","level"):
            blocked[k]="Unknown display policy"
        seen.add(k)
        indexed.append((k,s))
    if blocked and len(blocked)==len(seen):
        raise ValueError(next(iter(blocked.values())))
    for k,s in indexed:
        if k in blocked:
            continue
        state=s["state"]
        if state in ("unresolved","hidden","represented_by_merge","level"):
            if not s.get("evidence"):raise ValueError("Unexplained span exception")
            if state=="level" and s["z"][0]!=s["z"][1]:raise ValueError("Conflicting level classification")
            exceptions[k]=state
            continue
        start,end=s["stations"]; z0,z1=s["z"]
        if not all(map(isfinite,(start,end,z0,z1))) or start==end or z0==z1:
            raise ValueError("Degenerate qualified span")
        length=abs(end-start)
        expected[k]=(start,end,z1-z0,length,100*abs(z1-z0)/length)
    matched, invalid, presented = {}, [], {}
    for a in arrows:
        k=key(a); handle=a["handle"]
        if not handle or handle in presented:raise ValueError("Repeated native arrow identity")
        presented[handle]=k
        if k in blocked:
            invalid.append((handle,blocked[k]));continue
        if k not in expected:
            invalid.append((handle,"unexpected_or_unresolved_span"));continue
        start,end,rise,length,grade=expected[k]
        tail,tip=a["end_stations"]
        lo,hi=sorted((start,end))
        if not lo<=a["station"]<=hi:
            invalid.append((handle,"outside_finite_span"));continue
        if not all(map(isfinite,(tail,tip,a["length"],a["grade"]))):
            invalid.append((handle,"unreadable_display"));continue
        # One representable float at each boundary is the only endpoint allowance.
        # Display rounding of length/grade is unrelated to geometric membership.
        if min(tail,tip)<nextafter(lo,-inf) or max(tail,tip)>nextafter(hi,inf):
            invalid.append((handle,"endpoint_outside_finite_span"));continue
        if (tip-tail)*(end-start)*rise>=0:
            invalid.append((handle,"wrong_downhill_direction"));continue
        if abs(a["length"]-length)>length_tolerance or abs(a["grade"]-grade)>grade_tolerance:
            invalid.append((handle,"display_value_mismatch"));continue
        matched.setdefault(k,[]).append(handle)
    # Old readers also check required/missing. A blocked item with no
    # displayed arrow must not yield a deceptively complete set.
    required=expected.keys() | blocked.keys()
    result={"required":len(required),"matched":len(matched),"missing":sorted(required-matched.keys()),
            "duplicates":[(k,v) for k,v in matched.items() if len(v)>1],"invalid":invalid,
            "exceptions":[(k,v) for k,v in exceptions.items()], "position_only":positioning, "unresolved_controls":unresolved_controls}
    if blocked:
        result.update(status="HOLD",release_allowed=False,
                      diagnostics=[dict(route=k[0],pair=list(k[1:]),reason=blocked[k]) for k in sorted(blocked)])
    return result


def road_centerline_offset(nominal_width, edge_clearance):
    """Convert accepted edge clearance to an offset from the true centerline.

    Both arguments use drawing units. Width must be verified at the local
    road cross-section; 0.6 is a tested project choice, not a global default.
    """
    from math import isfinite
    if (not isfinite(nominal_width) or not isfinite(edge_clearance)
            or nominal_width <= 0 or edge_clearance < 0):
        raise ValueError("Verified width and nonnegative clearance required")
    return nominal_width / 2 + edge_clearance


def native_ccw_arc_endpoints(start, end, bulge):
    """Endpoint order for this project's verified CCW native angle template.

    Swapping an already-built reflex dimension in place is not a reset.
    Use a clean same-type template, then read its actual measured angle.
    """
    if not bulge:
        raise ValueError("A straight segment has no included arc angle")
    return (start, end) if bulge > 0 else (end, start)


def local_paving_anchor(region, visible_region=None):
    """Use the visible paving interior, with a guaranteed interior point.

    A curved or concave paving centroid can be outside the paving; snapping
    it back to an edge is not a valid repair. The caller verifies material,
    native tip binding and a suitable local clearance after choosing this.
    """
    local = region if visible_region is None else region.intersection(visible_region)
    return interior_anchor(local)

def radius_pair_targets(center, radius, unit, native_line_length):
    """Only the measured point and dimension-line end; never a text grip.

    The caller chooses a free angular station after freezing the angle band.
    native_line_length is calibrated from the accepted native vector sample.
    It must not enlarge the angle band's offset. Positive means inward.
    """
    n=hypot(*unit)
    if n == 0 or radius <= 0 or native_line_length <= 0:
        raise ValueError("Invalid native radius line")
    u=[v/n for v in unit]
    tip=[center[i]+radius*u[i] for i in (0,1)]
    end=[tip[i]-native_line_length*u[i] for i in (0,1)]
    return {2:tip,1:end}

def radius_text_attachment(owner, view, supports, baseline, glyphs, height, limits):
    """Screen one native radius label in paper XY. Glyphs are ink contours.
    Limits from an accepted same-view example bound gap/H, overhang/H and
    absolute baseline/rod angle (degrees). end_tolerance_h bounds the ink edge
    error at the designated free endpoint (end_index 0 or 1), in text heights.
    An internal elbow or arrow is not a free endpoint. A match still needs visual review.
    """
    from math import atan2, degrees, isfinite
    unknown = {"status": "missing_display_or_sample"}
    if not owner or not view or not baseline or len(baseline) != 2 or not glyphs or not limits:
        return unknown
    if not height or not isfinite(height) or height <= 0 or any(not contour for contour in glyphs):
        return unknown
    required = ("gap_min_h", "gap_max_h", "overhang_max_h", "angle_max_deg", "end_tolerance_h")
    if any(k not in limits or not isfinite(limits[k]) or limits[k] < 0 for k in required):
        return unknown
    if limits["gap_min_h"] > limits["gap_max_h"] or limits["angle_max_deg"] > 90:
        return unknown
    def point(p):
        return len(p) == 2 and all(isfinite(v) for v in p)
    if not all(point(p) for p in baseline) or not all(point(p) for g in glyphs for p in g):
        return unknown
    (x0,y0),(x1,y1) = baseline
    bx,by = x1-x0,y1-y0
    if not hypot(bx,by):
        return unknown
    measurements = []
    arrow_review = False
    for part in supports or ():
        if (part.get("owner"),part.get("view")) != (owner,view) or part.get("role") not in ("radius_rod","text_support"):
            continue
        ends = part.get("endpoints")
        if not ends or len(ends)!=2 or not all(point(p) for p in ends):
            continue
        end_index = part.get("end_index")
        if type(end_index) is not int or end_index not in (0, 1):
            continue
        (x,y),(ex,ey) = ends if end_index == 1 else ends[::-1]
        length = hypot(ex-x,ey-y)
        if not length:
            continue
        ux,uy = (ex-x)/length,(ey-y)/length
        # Clip each actual ink-contour edge to the finite rod's longitudinal span.
        # This excludes apparent proximity from projecting onto an infinite line.
        along, gaps = [], []
        for contour in glyphs:
            uv = [((a-x)*ux+(b-y)*uy,(b-y)*ux-(a-x)*uy) for a,b in contour]
            along.extend(u for u,v in uv)
            for i,(u,v) in enumerate(uv):
                w,z = uv[(i+1)%len(uv)]
                if w<u:
                    u,v,w,z = w,z,u,v
                if w<0 or u>length:
                    continue
                if w!=u:
                    low = v+(z-v)*(max(0,u)-u)/(w-u)
                    high = v+(z-v)*(min(length,w)-u)/(w-u)
                else:
                    low,high = v,z
                gaps.append(0 if low*high<=0 else min(abs(low),abs(high)))
        gap = min(gaps)/height if gaps else None
        overhang = max(0,-min(along),max(along)-length)/height
        angle = degrees(atan2(abs(bx*uy-by*ux),abs(bx*ux+by*uy)))
        end_error_h = (max(along) - length) / height
        arrow_overhang = max(0,-min(along))/height
        free_overhang = max(0,end_error_h)
        fits_free_end = (abs(end_error_h) <= limits["end_tolerance_h"] and gap is not None and min(length,max(along))>max(0,min(along))
                   and limits["gap_min_h"]<=gap<=limits["gap_max_h"]
                   and free_overhang<=limits["overhang_max_h"] and angle<=limits["angle_max_deg"])
        arrow_only = fits_free_end and arrow_overhang>limits["overhang_max_h"]
        matched = fits_free_end and not arrow_only
        arrow_review = arrow_review or arrow_only
        measurements.append(dict(role=part["role"],gap_h=gap,overhang_h=overhang,arrow_overhang_h=arrow_overhang,free_overhang_h=free_overhang,angle_deg=angle,end_error_h=end_error_h,matched=matched))
    if not measurements:
        return unknown
    status = "geometry_matches_sample" if any(m["matched"] for m in measurements) else "detached_or_misaligned"
    if arrow_review and status != "geometry_matches_sample":
        status = "review_arrow_side_glyph_overhang"
    return {"status": status, "measurements": measurements}


def collision_reasons(body, foreign_texts=(), effective_content=None,
                      foreign_lines=(), clearance=0.0):
    """Text matters; ordinary line/line crossings and low-priority grass don't.

    Do not supply the annotation's own supporting line as a foreign line.
    Source-arrow contact is expected and is not a text collision.
    Contours, grid lines and GRASS glyphs are not effective-content obstacles.
    """
    b=body.buffer(clearance) if clearance else body
    reasons=[]
    if any(b.intersects(t) for t in foreign_texts):reasons.append("text_text")
    if effective_content is not None and b.intersects(effective_content):
        reasons.append("text_effective_content")
    if any(b.intersects(line) for line in foreign_lines):
        reasons.append("foreign_line_through_text")
    return reasons

def dimension_view_contacts(visible_components, display_parts, paper_clearance):
    """One actual viewport, supplied in paper units. Keys are native display-component IDs.
    glyphs is actual ink; envelope is only a candidate bound. foreign linework/arrowheads
    is assembled in leaders. Call separately for each verified visible collection.
    """
    from math import isfinite
    if not isfinite(paper_clearance) or paper_clearance<0:
        raise ValueError("Invalid paper clearance")
    expected=set(visible_components)
    if set(display_parts)-expected:
        raise ValueError("Display parts from outside the declared visible set")
    pending=set(expected-set(display_parts));contacts=[];candidates=[]
    for key in expected & display_parts.keys():
        row=display_parts[key]
        if row.get("glyphs") is None or row["glyphs"].is_empty:pending.add(key)
    continuous_roles={"angle","length","width","included_angle_deg","linear","cross_width","arc_length","station_length"}
    items=list(display_parts.items())
    for i,(key,a) in enumerate(items):
        for other,b in items[i+1:]:
            if not (a.get("dimension") or b.get("dimension")):continue
            for src,dst,one,two,include_text in ((key,other,a,b,True),(other,key,b,a,False)):
                ink=one.get("glyphs")
                exact=ink is not None and not ink.is_empty
                body=ink if exact else one.get("envelope")
                if body is None or body.is_empty:continue
                their_ink=two.get("glyphs")
                their_exact=their_ink is not None and not their_ink.is_empty
                footprint=their_ink if their_exact else two.get("envelope")
                if include_text and footprint is not None and not footprint.is_empty:
                    if collision_reasons(body,foreign_texts=[footprint],clearance=paper_clearance):
                        (contacts if exact and their_exact else candidates).append((src,dst,"text_text"))
                # In this adapter leaders holds only the owning object's leader/arrowhead geometry.
                one_role=one.get("family") or one.get("role")
                two_role=two.get("family") or two.get("role")
                if one_role in continuous_roles and two_role=="radius":
                    continue
                if collision_reasons(body,foreign_lines=two.get("leaders",()),clearance=paper_clearance):
                    (contacts if exact else candidates).append((src,dst,"foreign_line_through_text"))
    return {"contacts":contacts,"envelope_candidates":candidates,"missing_glyphs":sorted(pending)}


def interior_anchor(region, old_tip=None):
    """Choose a central point guaranteed inside the effective planting patch."""
    from shapely.ops import polylabel
    if region.is_empty:raise ValueError("No effective planting region")
    regions=list(region.geoms) if region.geom_type=="MultiPolygon" else [region]
    region=max(regions,key=lambda g:g.area)
    centroid=region.centroid
    deepest=polylabel(region,tolerance=max(.02,min(.1,region.area**.5/60)))
    if region.covers(centroid) and centroid.distance(region.boundary)>=deepest.distance(region.boundary)*.6:
        return centroid
    return deepest

def planting_leader(tip, text_bounds, gap=.25, margin=.2):
    """One diagonal lead plus one horizontal shelf; text style unchanged."""
    x0,y0,x1,y1=text_bounds
    y=y0-gap
    left=tip[0] <= (x0+x1)/2
    elbow=(x0-margin,y) if left else (x1+margin,y)
    end=(x1+margin,y) if left else (x0-margin,y)
    return [tuple(tip),elbow,end]


def planting_leader_angle(points):
    """Interior angle at the shelf elbow, not the direction of the diagonal."""
    from math import acos, degrees
    a,b,c=points[:3]
    u=(a[0]-b[0],a[1]-b[1]);v=(c[0]-b[0],c[1]-b[1])
    n=hypot(*u)*hypot(*v)
    if n<=1e-12:return 0.0
    return degrees(acos(max(-1,min(1,(u[0]*v[0]+u[1]*v[1])/n))))


def planting_standard_leaders(text_bounds, lengths, gap=.25, margin=.2):
    """Candidate tips for exactly 90 or 135 degree shrub/herb shelf elbows.

    The caller must test effective-fill interior clearance, nearby length,
    whole-group viewport coverage, and text/shelf clearance from dense fills.
    A point merely inside a fill is not a sufficiently central anchor.
    """
    x0,y0,x1,y1=text_bounds
    y=y0-gap
    for elbow,end,outward in [((x0-margin,y),(x1+margin,y),-1),
                              ((x1+margin,y),(x0-margin,y),1)]:
        for length in lengths:
            if length<=0:continue
            for vertical in (-1,1):
                yield [(elbow[0],y+vertical*length),elbow,end]
                d=length/(2**.5)
                yield [(elbow[0]+outward*d,y+vertical*d),elbow,end]

def preserve_clean(current_reasons, explicitly_rejected=False):
    return not current_reasons and not explicitly_rejected

def complete_in_each_visible_view(body, views, area_tolerance=1e-6):
    """A narrow overlap is valid. A visible text fragment is not.

    Only text must be complete. Dimension/leader lines may be clipped.
    """
    return all(v.covers(body) or v.intersection(body).area <= area_tolerance
               for v in views)


def planting_group_visibility(body, leader, views, tolerance=1e-6):
    """Shared planting labels must show the entire group in each visible view.

    This applies to the current small-sheet shrub/herb supplementation task.
    The generic text-only clipping rule remains available for other families.
    A nearby blank, GRASS or contour background is allowed. No distant leader
    is justified merely by avoiding terrain or by historical label visibility.
    """
    group=body.union(leader)
    complete=[];partial=[]
    for key,view in views.items():
        if view.buffer(tolerance).covers(group):
            complete.append(key)
        elif view.intersects(group):
            hit=view.intersection(group)
            if hit.area>tolerance or hit.length>tolerance:
                partial.append(key)
    return {"complete":complete,"partial":partial}


def planting_supplement_required(region, viewport, minimum_fraction=.25):
    """Current 1:200 shrub/herb rule; never implicitly apply to tree labels.

    Use the effective fill, including retained patch components after grouping.
    Below one quarter does not trigger a dedicated supplement. A main label
    is still required for the planting group, independently of this test.
    """
    if region.is_empty or region.area<=0:
        raise ValueError("Effective planting area is empty")
    fraction=region.intersection(viewport).area/region.area
    return fraction+1e-9>=minimum_fraction


def occupied_architecture(components, connection_gap, clearance):
    """Build separate occupied footprints from nearby architectural components.

    Supplying wall lines alone leaves rooms falsely available for annotation.
    Include windows, columns, equipment and preserved building geometry; block
    references need their transformed geometric bounds. The caller binds the
    semantic inventory and local grouping distances to the actual drawing.
    Terrain, GRASS and grid entities must never enter this component collection.
    """
    from shapely.ops import unary_union
    items=[g for g in components if not g.is_empty]
    if not items:return unary_union([])
    connected=unary_union([g.buffer(connection_gap/2) for g in items])
    groups=list(connected.geoms) if hasattr(connected,"geoms") else [connected]
    return unary_union([
        unary_union([g for g in items if group.intersects(g)]).convex_hull.buffer(clearance)
        for group in groups
    ])
