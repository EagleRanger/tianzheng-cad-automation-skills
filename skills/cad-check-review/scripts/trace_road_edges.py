"""Saved-outline mode for both physical sides of an approved raster road."""
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

from trace_outline_audit import bound_file, bound_json, deviations, saved_parts, xy


MODE = "bilateral_visible_road_edges"
SIDES = ("left", "right")
SEPARATE_KINDS = ("occluded", "width_exception", "endpoint_exception")


def finite_interval(bounds):
    lo, hi = bounds
    if any(type(x) not in (int, float) or not math.isfinite(x) for x in (lo, hi)) or lo >= hi:
        raise ValueError("Need an increasing finite station interval")
    return lo, hi


def trim_native_ends(vertices, fractions):
    from fit_source_edges import geometry

    start, stop = fractions
    if (any(type(x) not in (int, float) or not math.isfinite(x) for x in fractions)
            or not 0 <= start < 1 or not 0 < stop <= 1
            or (len(vertices) == 2 and start >= stop)):
        raise ValueError("Invalid fractional endpoints on the named native segments")
    clipped = vertices.copy()
    ends = {0: [start, 1.], len(vertices)-2: [0., stop]}
    if len(vertices) == 2:
        ends = {0: [start, stop]}
    for i, (lo, hi) in ends.items():
        if lo == 0. and hi == 1.:
            continue
        a, b = vertices[i:i+2, :2]
        curve = geometry(a, b, vertices[i, 2])
        if curve:
            center, radius, angle, sweep = curve
            t = angle + sweep*np.array([lo, hi])
            clipped[i:i+2, :2] = center + radius*np.stack((np.cos(t), np.sin(t)), axis=1)
            clipped[i, 2] = math.tan(sweep*(hi-lo)/4)
        else:
            clipped[i:i+2, :2] = a + np.array([[lo], [hi]])*(b-a)
    return clipped


def native_portions(parts, curves):
    """Interval coordinates are native segment index plus fraction, never generated chords."""
    result = []
    for part in parts:
        if not isinstance(part, dict) or not {"handle", "segment_range"} <= part.keys():
            raise ValueError("Name a saved handle and its half-open segment range")
        handle = part["handle"]
        if handle not in curves:
            raise ValueError(f"Native edge was not found on reopening: {handle}")
        first, last = part["segment_range"]
        start, end = part.get("end_fractions", (0., 1.))
        result.append((handle, first + start, last - 1 + end))
    return result


def same_scope(evidence, source_id, road, side, interval):
    return (evidence.get("source_id") == source_id and evidence.get("road_id") == road
            and evidence.get("side") == side and evidence.get("station_range_m") == list(interval))


def separate_evidence(row, record, declared, key, road, side, interval, image_sha, drawing_sha):
    """Local exceptions and inferred geometry can have a separate decision, never a raster pass."""
    kind = row["visibility"]
    evidence = row.get("location_evidence")
    if not evidence:
        return {"visibility": kind, "reason": "missing_location_evidence", "verified": False}
    location = bound_json(evidence)
    located = (location.get("image_sha256") == image_sha and location.get("kind") == kind
               and same_scope(location, key, road, side, interval) and bool(location.get("reason")))
    if located:
        locator = location["location"]
        bound_file(locator)
    if not located:
        return {"visibility": kind, "reason": "wrong_local_scope_or_source", "verified": False}
    decision_ref = record.get("separate_validation")
    verified = False
    approved_scope = declared.get("kind") == kind and same_scope(declared, key, road, side, interval)
    if decision_ref and approved_scope:
        decision = bound_json(decision_ref)
        checked = decision.get("evidence")
        verified = (decision.get("drawing_sha256") == drawing_sha and decision.get("image_sha256") == image_sha
                    and decision.get("kind") == kind and same_scope(decision, key, road, side, interval)
                    and decision.get("status") == "verified" and bool(decision.get("criterion"))
                    and bool(checked) and checked["sha256"] not in (image_sha, drawing_sha, locator["sha256"]))
        if verified:
            bound_file(checked)
    return {"visibility": kind, "reason": location["reason"], "location_evidence": evidence,
            "in_planned_separate_scope": approved_scope,
            "separate_validation": decision_ref, "measured": False, "verified": bool(verified)}


def source_signature(raw):
    points = [tuple(point) for point in raw[np.r_[True, np.any(np.diff(raw, axis=0) != 0., axis=1)]]]
    return min(tuple(points), tuple(reversed(points)))


def matching_source_trace(raw, interval, prior, prior_interval):
    lo = max(interval[0], prior_interval[0])
    hi = min(interval[1], prior_interval[1])
    if hi <= lo + 1e-8:
        return False

    def station_points(points, bounds):
        length = np.r_[0., np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))]
        if length[-1] == 0.:
            raise ValueError("The source edge has no finite extent")
        stations = bounds[0] + length/length[-1]*(bounds[1]-bounds[0])
        requested = np.linspace(lo, hi, 5)
        return np.column_stack([np.interp(requested, stations, axis) for axis in points.T])

    current = station_points(raw, interval)
    return any(np.allclose(current, station_points(points, prior_interval), rtol=0., atol=1e-7)
               for points in (prior, prior[::-1]))


def scope_digest(scope):
    raw = json.dumps(scope, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf8")).hexdigest()


def reopen_verified(case, native, native_version):
    version = case["drawing_sha256"]
    drawing = case.get("drawing")
    receipt_ref = case.get("readback_receipt")
    if not drawing or not receipt_ref or drawing["sha256"] != version:
        return False
    actual = bound_file(drawing)
    receipt = bound_json(receipt_ref)
    if native.get("document") and Path(native["document"]).resolve() != actual.resolve():
        return False
    return (native["status"] in ("READ", "READ_ONLY") and native_version in (None, version)
            and receipt.get("reopened") is True and receipt.get("drawing_sha256") == version
            and receipt.get("native_sha256") == case["native"]["sha256"])


def audit_road_edges(case, image_sha, native, native_version, observed_sha, samples, curves, project, registration):
    plan = case["road_edge_scope"]["runs"]
    planned_separate = case["road_edge_scope"].get("separate_intervals", {})
    bindings = case["runs"]
    version = case["drawing_sha256"]
    observation_sha = case["observations"]["sha256"]
    if observed_sha != image_sha or not plan:
        raise ValueError("Bilateral audit needs an archived original raster hash and a planned road scope")
    with Image.open(case["source_image"]["path"]) as source:
        pixel_size = np.asarray(source.size)
    reopened = reopen_verified(case, native, native_version)
    review = bound_json(case["review"]) if case.get("review") else {}
    review_current = (review.get("drawing_sha256") == version and review.get("image_sha256") == image_sha
                      and review.get("observations_sha256") == observation_sha)
    if review_current:
        bound_file(review["overlay"])
        review_current = review["overlay"]["sha256"] != image_sha
    measured, coverage, signatures, used_parts, used_geometry = {}, {}, {}, {}, {}
    required, unresolved, separate = set(), set(), {}
    for road, item in plan.items():
        start, stop = finite_interval(item["station_range_m"])
        sides = item["sides"]
        if set(sides) != set(SIDES) or not all(sides.values()):
            raise ValueError(f"Both physical sides must cover the planned scope of {road}")
        coverage[road] = {"station_range_m": [start, stop], "sides": {}}
        left_traces = []
        for side in SIDES:
            cursor = start
            gaps, verified_ids, visible_ids, separate_ids = [], [], [], []
            for key in sides[side]:
                if key in required or key not in samples:
                    raise ValueError(f"Source interval identity is missing or reused: {key}")
                required.add(key)
                row = samples[key]
                lo, hi = interval = finite_interval(row["station_range_m"])
                if row.get("road_id") != road or row.get("side") != side:
                    raise ValueError(f"Source interval has the wrong assigned road or physical side: {key}")
                if lo < cursor-1e-8 or hi > stop+1e-8:
                    raise ValueError(f"Source interval overlaps or leaves the planned station range: {key}")
                if lo > cursor+1e-8:
                    gaps.append([cursor, lo])
                cursor = hi
                rec = review.get("runs", {}).get(key, {}) if review_current else {}
                if row.get("visibility") in SEPARATE_KINDS:
                    if key in bindings:
                        raise ValueError(f"A separate local check cannot be a raster measurement: {key}")
                    separate_ids.append(key)
                    separate[key] = {**separate_evidence(row, rec, planned_separate.get(key, {}),
                                                        key, road, side, interval, image_sha, version),
                                     "road_id": road, "side": side, "station_range_m": [lo, hi]}
                    if not separate[key]["verified"]:
                        unresolved.add(key)
                    continue
                if row.get("visibility") != "visible" or row.get("origin") != "approved_raster_boundary":
                    raise ValueError(f"Use the visible physical border from the approved raster: {key}")
                visible_ids.append(key)
                raw_pixels = xy(row["pixels"])
                if (raw_pixels < 0.).any() or (raw_pixels >= pixel_size).any():
                    raise ValueError(f"Sample pixels fall outside the original approved raster: {key}")
                signature = source_signature(raw_pixels)
                if signature in signatures:
                    raise ValueError(f"Source pixels are reused by {signatures[signature]} and {key}")
                signatures[signature] = key
                if side == "left":
                    left_traces.append((key, raw_pixels, interval))
                for other, other_pixels, other_interval in (left_traces if side == "right" else ()):
                    if matching_source_trace(raw_pixels, interval, other_pixels, other_interval):
                        raise ValueError(f"Resampled source trace is reused by {other} and {key}")
                parts = bindings.get(key)
                if not parts:
                    unresolved.add(key)
                    continue
                pieces = saved_parts(parts, curves)
                for piece, (handle, first, last) in zip(pieces, native_portions(parts, curves)):
                    prior = used_parts.setdefault(handle, [])
                    for previous, a, b in prior:
                        if min(last, b) - max(first, a) > 1e-9:
                            raise ValueError(f"A finite native border is reused by {previous} and {key}: {handle}")
                    prior.append((key, first, last))
                    for a, b in zip(piece, piece[1:]):
                        forward = (a[0], a[1], b[0], b[1], a[2])
                        reverse = (b[0], b[1], a[0], a[1], -a[2])
                        edge = min(forward, reverse)
                        if edge in used_geometry:
                            raise ValueError(f"Copied native geometry is shared by {used_geometry[edge]} and {key}")
                        used_geometry[edge] = key
                errors = deviations(project(raw_pixels), pieces, case["tolerance_m"])
                material = (same_scope(rec, key, road, side, interval) and rec.get("true_boundary") is True
                            and bool(rec.get("material_or_side")) and parts == rec.get("parts")
                            and not rec.get("changes"))
                endpoints = rec.get("endpoints_verified") is True
                verified = reopened and registration["verified"] and material and endpoints and errors["within_budget"]
                errors["raw_peak_pixel"] = raw_pixels[errors["raw_peak_index"]].tolist()
                errors["reverse_peak_part"] = parts[errors["reverse_part_index"]]
                measured[key] = {"road_id": road, "side": side, "station_range_m": [lo, hi],
                                 "handles": [p["handle"] for p in parts], "parts": parts,
                                 "original": errors, "final": errors, "material_verified": material,
                                 "endpoints_reviewed": endpoints, "verified": verified}
                if verified:
                    verified_ids.append(key)
                else:
                    unresolved.add(key)
            if cursor < stop-1e-8:
                gaps.append([cursor, stop])
            passed = bool(visible_ids and not gaps and not (unresolved & set(sides[side])))
            coverage[road]["sides"][side] = {"visible_source_ids": visible_ids, "verified_source_ids": verified_ids,
                                              "separate_source_ids": separate_ids, "gaps_m": gaps,
                                              "verified": passed}
    if set(bindings) - required or ("required_source_ids" in case and set(case["required_source_ids"]) != required):
        raise ValueError("Extra native bindings or attempted substitution of the planned road scope")
    if set(planned_separate) - required:
        raise ValueError("A separately reviewed area must belong to the planned road scope")
    verified = all(coverage[road]["sides"][side]["verified"] for road in coverage for side in SIDES)
    return {"audit": "saved_outline", "verification_mode": MODE, "drawing_sha256": version,
            "image_sha256": image_sha, "observations_sha256": observation_sha, "native_sha256": case["native"]["sha256"],
            "native_version_verified": reopened, "geometry_reopened_verified": reopened, "registration": registration,
            "tolerance_m": case["tolerance_m"], "required_source_ids": sorted(required),
            "unmapped": sorted(required - measured.keys() - separate.keys()), "unresolved_source_ids": sorted(unresolved),
            "road_edge_scope": case["road_edge_scope"], "road_edge_scope_sha256": scope_digest(case["road_edge_scope"]),
            "road_edge_coverage": coverage, "runs": measured, "separate_intervals": separate, "run_bindings": bindings,
            "evidence": {key: case[key] for key in ("source_image", "observations", "native", "drawing", "controls",
                                                     "review", "readback_receipt") if case.get(key)},
            "verified": verified, "all_sides_measured": verified and not separate}


def verify_bilateral_receipt(audit, expected_scope):
    from trace_outline_audit import audit_saved_outline

    if (audit.get("verification_mode") != MODE or audit.get("verified") is not True
            or audit.get("road_edge_scope_sha256") != scope_digest(expected_scope)):
        return False
    case = dict(audit["evidence"], road_edge_scope=expected_scope, runs=audit["run_bindings"],
                tolerance_m=audit["tolerance_m"], drawing_sha256=audit["drawing_sha256"])
    return audit_saved_outline(case) == audit
