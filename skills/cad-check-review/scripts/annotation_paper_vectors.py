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
