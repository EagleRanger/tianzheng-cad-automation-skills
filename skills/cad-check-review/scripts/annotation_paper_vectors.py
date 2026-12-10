"""Paper-plane checks on measured CAD records. No DWG I/O or drawing defaults."""
from math import dist, hypot, isfinite


def xy(point):
    x, y = map(float, point[:2])
    if not (isfinite(x) and isfinite(y)):
        raise ValueError("non-finite point")
    return x, y


def frame_axes(corners):
    """Ordered inner-frame vertices: datum, x-neighbor, opposite, y-neighbor."""
    o, a, c, b = map(xy, corners)
    u = (a[0]-o[0], a[1]-o[1])
    v = (b[0]-o[0], b[1]-o[1])
    w, h = hypot(*u), hypot(*v)
    if min(w, h) == 0:
        raise ValueError("degenerate frame")
    e = (u[0]/w, u[1]/w)
    f = (v[0]/h, v[1]/h)
    if abs(e[0]*f[0]+e[1]*f[1]) > 1e-8 or dist(c, (a[0]+v[0], a[1]+v[1])) > max(w,h)*1e-8:
        raise ValueError("frame corners do not define a rectangle")
    return o, e, f, w, h


def role_position(point, sample, target, x_rule, y_rule):
    """Transfer measured paper offsets. Alignment rules come from the selected mother sheet."""
    def transfer(value, old, new, rule):
        if rule == "near":
            return value
        if rule == "far":
            return new - (old-value)
        if rule == "center":
            return new/2 + (value-old/2)
        if rule == "fraction":
            return new*value/old
        raise ValueError("unknown role alignment: " + str(rule))
    p = xy(point)
    o, e, f, w, h = frame_axes(sample)
    a, u, v, width, height = frame_axes(target)
    dx, dy = p[0]-o[0], p[1]-o[1]
    x = transfer(dx*e[0]+dy*e[1], w, width, x_rule)
    y = transfer(dx*f[0]+dy*f[1], h, height, y_rule)
    return a[0]+x*u[0]+y*v[0], a[1]+x*u[1]+y*v[1]


def coverage_delta(required_keys, observations, tolerance):
    """Compare (source, viewport, span) requirements to resolved native arrows.
    Caller derives eligible visible spans and the closest point on the intended real curve.
    The two XY inputs use the same model units. No nearest unrelated line substitution.
    """
    return _coverage_delta(required_keys, observations, tolerance, 3)


def measure_coverage_delta(required_labels, observations, tolerance):
    """Compare source-linked native dot/row pairs against this viewport's measures.
    Keys are (viewport, measure role, source, occurrence); id identifies one native branch.
    Text is the assembled native row. Only leading/trailing whitespace is immaterial.
    """
    keyed = {}
    prepared = []
    for obs in observations:
        k = tuple(obs["key"])
        keyed.setdefault(obs["id"], set()).add(k)
        name = required_labels.get(k)
        same_label = name is None or obs["native_row"].strip() == name.strip()
        prepared.append(dict(obs, semantics_verified=obs["semantics_verified"] is True and same_label))
    for obs in prepared:
        if len(keyed[obs["id"]]) > 1:
            obs["semantics_verified"] = False
    return _coverage_delta(required_labels, prepared, tolerance, 4)


def _coverage_delta(required_keys, observations, tolerance, key_size):
    if not isfinite(tolerance) or tolerance < 0:
        raise ValueError("invalid model tolerance")
    def key(value):
        if not isinstance(value, (tuple, list)) or len(value) != key_size or not all(isinstance(v, str) and v.strip() for v in value):
            raise ValueError("incomplete or invalid coverage key")
        return tuple(value)
    required = {key(k) for k in required_keys}
    matched = {}
    rejected = []
    for obs in observations:
        k = key(obs["key"])
        if obs["semantics_verified"] is not True or dist(xy(obs["arrow_world"]), xy(obs["nearest_on_source"])) > tolerance:
            rejected.append(obs["id"])
            continue
        matched.setdefault(k, set()).add(obs["id"])
    return {"missing": sorted(required-matched.keys()), "matched": sorted(required & matched.keys()),
            "unexpected": sorted(matched.keys()-required), "rejected": rejected,
            "duplicates": sorted(k for k, ids in matched.items() if len(ids)>1)}

def paper_north_angle(center, datum_tip, north_tip):
    """Signed CCW angle from the paper datum to projected survey north; both in one paper XY system."""
    from math import atan2, degrees
    c=xy(center)
    a=tuple(x-y for x,y in zip(xy(datum_tip),c))
    b=tuple(x-y for x,y in zip(xy(north_tip),c))
    if min(hypot(*a),hypot(*b))==0:
        raise ValueError("north or datum direction missing")
    return degrees(atan2(a[0]*b[1]-a[1]*b[0],a[0]*b[0]+a[1]*b[1]))


def north_label_position(center, radius_to_label, direction):
    """Radius is the approved label anchor radius, not a global paper-mm offset."""
    c=xy(center);u=xy(direction);length=hypot(*u)
    if not isfinite(radius_to_label) or radius_to_label<=0 or length==0:
        raise ValueError("need positive measured radius and a label direction")
    return [c[0]+radius_to_label*u[0]/length,c[1]+radius_to_label*u[1]/length]


def native_style_delta(required, observations):
    """required maps each in-scope handle to its mother layer and resolved plotted colour."""
    by_handle={}
    for row in observations:
        handle=row["handle"]
        if handle in by_handle:raise ValueError("duplicate object in model inventory")
        by_handle[handle]=row
    issues={}
    for h,rule in required.items():
        row=by_handle.get(h,{})
        delta=[key for key in ("layer","effective_colour") if rule.get(key) is None or row.get(key)!=rule[key]]
        if delta:issues[h]=delta
    return issues


def map_target_delta(required, observations):
    """For each coverage frame compare the target sequence and symbol topology to the approved donor."""
    seen={}
    for row in observations:
        seen.setdefault(row["frame"],[]).append((row["symbol_type"],tuple(row["target_codes"])))
    errors={}
    for frame in required.keys() | seen.keys():
        rule=required.get(frame)
        if rule is None or seen.get(frame)!=[(rule["symbol_type"],tuple(rule["target_codes"]))]:
            errors[frame]=seen.get(frame,[])
    return errors

def colour_chain_result(donor, actual):
    """Two distinct observations. Missing colour view or print evidence cannot produce a full match."""
    keys=("colour_method","raw_colour","layer_colour","block_inheritance","viewport_override","display_parts","effective_screen","printed")
    missing=[k for k in keys if k not in donor or k not in actual]
    if any(not row.get(k) for row in (donor,actual) for k in ("screen_evidence","plot_evidence")):
        missing.append("colour_view_and_plot_evidence")
    if any(row.get("screen_evidence")==row.get("plot_evidence") for row in (donor,actual)):
        missing.append("distinct_colour_view")
    different=[k for k in keys if k not in missing and donor[k]!=actual[k]]
    return {"missing":missing,"different":different,"matches":not missing and not different}
