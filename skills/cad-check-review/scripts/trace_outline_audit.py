"""Compare an adopted raster's archived, unfiltered picks to the saved finite CAD curves."""
import hashlib
import json
import math
import re
from pathlib import Path

import numpy as np

def bound_file(ref):
    from cad_saved_file import verify
    path = Path(ref["path"])
    if not path.is_file() or not verify(path, ref["sha256"])["matches"]:
        raise ValueError(f"Evidence file changed or missing: {path}")
    return path


def bound_json(ref):
    path = Path(ref["path"])
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != ref["sha256"]:
        raise ValueError(f"Evidence file changed: {path}")
    return json.loads(raw)


def xy(values):
    points = np.asarray(values, dtype=float)
    if points.ndim != 2 or points.shape[1] != 2 or not len(points) or not np.isfinite(points).all():
        raise ValueError("Expected finite ordered XY or pixel pairs")
    return points


def pixel_map(mapping):
    matrix = xy(mapping["matrix"])
    origin = xy([mapping["top_left"]])[0]
    if matrix.shape != (2, 2) or np.linalg.matrix_rank(matrix) != 2:
        raise ValueError("Singular raster to world transform")
    return lambda pixels: xy(pixels) @ matrix.T + origin


def registration_audit(case):
    bound_file(case["source_image"])
    image_sha = case["source_image"]["sha256"]
    mapping = bound_json(case["transform"])
    if mapping.get("image_sha256") != image_sha:
        raise ValueError("Transform belongs to a different image")
    check = absolute_registration(case.get("controls"), pixel_map(mapping), image_sha)
    return {"audit":"trace_registration", "image_sha256":image_sha, "source_image":case["source_image"],
            "transform":case["transform"], "controls":case.get("controls"), "registration":check,
            "verified":check["verified"]}


def absolute_registration(ref, transform, image_sha):
    if not ref:
        return {"verified": False, "reason": "missing_independent_controls"}
    controls = bound_json(ref)
    checks = controls["checks"]
    names = [p["id"] for p in checks]
    if (controls.get("image_sha256") != image_sha or not all(names) or len(set(names)) != len(names)
            or set(names).intersection(controls["fit_ids"]) or len(checks) < 3):
        return {"verified": False, "reason": "independent_named_controls_required"}
    if not controls.get("world_controls"):
        return {"verified": False, "reason": "world_positions_not_independently_sourced"}
    source = bound_json(controls["world_controls"])
    if source.get("origin") not in ("survey", "design_control", "independent_reference"):
        return {"verified": False, "reason": "world_positions_not_independently_sourced"}
    fixed = {r["id"]: r["world"] for r in source["points"]}
    if len(fixed) != len(source["points"]) or not set(names) <= fixed.keys():
        return {"verified": False, "reason": "unresolved_named_world_control"}
    pixels = xy([p["pixel"] for p in checks])
    world = xy([fixed[name] for name in names])
    if np.linalg.matrix_rank(pixels - pixels[0]) < 2 or np.linalg.matrix_rank(world - world[0]) < 2:
        return {"verified": False, "reason": "controls_do_not_span_two_dimensions"}
    limit = controls["tolerance_m"]
    if not math.isfinite(limit) or limit <= 0:
        raise ValueError("Supply the project's registration tolerance")
    residual = np.linalg.norm(transform(pixels) - world, axis=1)
    return {"verified": bool(max(residual) <= limit), "tolerance_m": limit,
            "residual_m": dict(zip(names, residual.tolist()))}


def deviations(trace, pieces, limit):
    from fit_source_edges import dense
    from road_endpoint_contacts import closest
    # Primitives are independent. A road opening between two pieces is not a chord.
    error = [min(math.dist(closest(piece, point)[0], point) for piece in pieces) for point in trace]
    # Distance to a set is 1-Lipschitz. Sample both directions with a bounded cover radius.
    step = min(.05, limit / 5)
    sag = min(.002, limit / 10)
    measured = trace[np.r_[True, np.any(np.diff(trace, axis=0) != 0., axis=1)]]
    if len(measured) < 2:
        raise ValueError("The source edge has no finite extent")
    trace_line = [(x, y, 0.) for x, y in measured]
    reference = dense(trace_line, step)
    sampled = [dense(piece, step, sag) for piece in pieces]
    reverse_peaks = []
    # Forward intermediate points use sampled finite curves; include chord sag in the bound.
    forward = np.full(len(reference), np.inf)
    for piece in sampled:
        forward = np.minimum(forward, point_to_polyline(reference, piece))
        reverse = point_to_polyline(piece, measured)
        index = int(np.argmax(reverse))
        reverse_peaks.append((float(reverse[index]), piece[index].tolist()))
    reverse_part = max(range(len(reverse_peaks)), key=lambda i: reverse_peaks[i][0])
    backward, reverse_xy = reverse_peaks[reverse_part]
    forward_idx = int(np.argmax(forward))
    forward_peak = float(forward[forward_idx])
    forward_upper = forward_peak + sag + step/2
    reverse_upper = backward + step/2
    bound = max(forward_upper, reverse_upper)
    peak = int(np.argmax(error))
    return {"sample_count": len(trace), "raw_peak_m": error[peak], "raw_peak_index": peak,
            "raw_peak_xy": trace[peak].tolist(), "forward_sample_peak_m": forward_peak,
            "forward_peak_xy": reference[forward_idx].tolist(), "forward_upper_m": forward_upper,
            "reverse_peak_m": backward, "reverse_peak_xy": reverse_xy, "reverse_part_index": reverse_part,
            "reverse_upper_m": reverse_upper,
            "two_way_upper_m": bound, "within_budget": bound <= limit}


def point_to_polyline(points, line):
    starts = line[:-1]
    vectors = np.diff(line, axis=0)
    lengths = np.sum(vectors*vectors, axis=1)
    if (lengths == 0).any():
        raise ValueError("Degenerate sample in the finite comparison")
    result = np.empty(len(points))
    for lo in range(0, len(points), 128):
        delta = points[lo:lo+128, None, :] - starts
        along = np.clip(np.sum(delta*vectors, axis=2)/lengths, 0., 1.)
        distance = np.linalg.norm(delta-along[:, :, None]*vectors, axis=2).min(axis=1)
        result[lo:lo+len(distance)] = distance
    return result


def saved_parts(parts, curves):
    pieces = []
    for part in parts:
        handle = part["handle"]
        cv = curves[handle]
        vertices = np.asarray(cv["vertex"], dtype=float)
        if vertices.ndim != 2 or vertices.shape[1] != 3 or len(vertices) < 2 or not np.isfinite(vertices).all():
            raise ValueError("Need XY and bulge for each saved vertex")
        if cv.get("Closed"):
            vertices = np.vstack((vertices, vertices[0]))
        if "segment_range" in part:
            start, stop = part["segment_range"]
            if type(start) is not int or type(stop) is not int or not 0 <= start < stop < len(vertices):
                raise ValueError("Invalid native half-open segment range in " + handle)
            vertices = vertices[start:stop+1]
        if (np.linalg.norm(np.diff(vertices[:, :2],axis=0),axis=1) <= 1e-10).any():
            raise ValueError("Degenerate saved primitive in " + handle)
        if "end_fractions" in part:
            from trace_road_edges import trim_native_ends
            vertices = trim_native_ends(vertices, part["end_fractions"])
        pieces.append(vertices)
    return pieces


def audit_saved_outline(case):
    from cad_saved_file import verify
    image = bound_file(case["source_image"])
    image_sha = case["source_image"]["sha256"]
    observations = bound_json(case["observations"])
    observed_sha = observations.get("image_sha256")
    if observed_sha and observed_sha != image_sha:
        raise ValueError("Picks belong to a different raster")
    if not observed_sha and Path(observations["source_image"]).resolve() != image.resolve():
        if not Path(observations["source_image"]).is_file() or not verify(Path(observations["source_image"]), image_sha)["matches"]:
            raise ValueError("Picks belong to a different raster")
    project = pixel_map(observations["transform"])

    version = case["drawing_sha256"]
    native = bound_json(case["native"])
    native_version = native.get("drawing_sha256") or native.get("sha256") or native.get("sha")
    if not re.fullmatch(r"[0-9a-f]{64}", version):
        raise ValueError("Need the saved drawing SHA-256")
    native_bound = native_version == version
    if not native_version:
        document = Path(native.get("document") or ".")
        if case.get("readback_receipt"):
            receipt = bound_json(case["readback_receipt"])
            native_bound = (receipt.get("drawing_sha256") == version
                            and receipt.get("native_sha256") == case["native"]["sha256"])
        elif document.is_file():
            native_bound = verify(document, version)["matches"]
    if native.get("status") not in ("READ", "READ_ONLY", "SAVED", "VERIFIED"):
        raise ValueError("Need saved native geometry")
    registration = absolute_registration(case.get("controls"), project, image_sha)
    samples = {row["id"]: row for row in observations["curves"]}
    curves = {row["h"]: row for row in native["curves"]}
    scope = case["runs"]
    if len(samples) != len(observations["curves"]) or len(curves) != len(native["curves"]):
        raise ValueError("Empty scope or ambiguous source/native identity")
    limit = case["tolerance_m"]
    if not math.isfinite(limit) or limit <= 0:
        raise ValueError("Supply the project's edge tolerance")
    if "road_edge_scope" in case:
        from trace_road_edges import audit_road_edges
        return audit_road_edges(case, image_sha, native, native_version, observed_sha, samples,
                                curves, project, registration)
    required = set(case.get("required_source_ids", samples))
    if not scope or not required or not required <= samples.keys() or set(scope) - required:
        raise ValueError("Source scope conflicts with the archived observations")
    review = bound_json(case["review"]) if case.get("review") else {}
    review_current = (review.get("drawing_sha256") == version and review.get("image_sha256") == image_sha
                      and review.get("observations_sha256") == case["observations"]["sha256"])
    if review_current:
        bound_file(review["overlay"])
        review_current = review["overlay"]["sha256"] != image_sha
    results = {}
    for key, bindings in scope.items():
        parts = [dict(handle=b) if isinstance(b, str) else b for b in bindings]
        handles = [part["handle"] for part in parts]
        if not parts or len({json.dumps(p, sort_keys=True) for p in parts}) != len(parts):
            raise ValueError("Need named finite native portions for " + key)
        raw = project(samples[key]["pixels"])
        pieces = saved_parts(parts, curves)
        original = deviations(raw, pieces, limit)
        rec = review.get("runs", {}).get(key, {}) if review_current else {}
        reviewed_parts = rec.get("parts", [dict(handle=h) for h in rec.get("handles", ())])
        material = (rec.get("true_boundary") is True and bool(rec.get("material_or_side"))
                    and parts == reviewed_parts)
        final = original
        # Correcting a stripe pick or clipping at a later road junction requires a located,
        # independently reviewed replacement. Always retain the error against the full original.
        changes = rec.get("changes", [])
        if changes:
            adjusted = []
            stop = 0
            for change in changes:
                lo, hi = change["raw_indices"]
                if not (type(lo) is int and type(hi) is int and stop <= lo <= hi < len(raw)):
                    raise ValueError("Unlocated or overlapping source correction in " + key)
                basis = bound_json(change["basis"])
                if (basis.get("image_sha256") != image_sha
                        or basis.get("observations_sha256") != case["observations"]["sha256"]):
                    raise ValueError("Correction belongs to a different source release")
                selected = [v for v in basis["changes"] if v.get("source_id") == key
                            and v.get("raw_indices") == [lo, hi]]
                if (len(selected) != 1 or selected[0].get("kind") not in
                        ("material_repick","junction_trim","approved_design_change")
                        or not selected[0].get("control_or_material") or not selected[0].get("reason")):
                    raise ValueError("Correction lacks the named material or junction and its original interval")
                located = selected[0]
                bound_file(located["location_evidence"])
                adjusted.extend(raw[stop:lo])
                if ("replacement_pixels" in located) == ("replacement_world" in located):
                    raise ValueError("Specify exactly one measured replacement coordinate system")
                if "replacement_world" in located:
                    if (located["kind"] == "material_repick" or located.get("world_origin") not in
                            ("survey", "design_control", "approved_native_junction")):
                        raise ValueError("World-space replacement needs an independently located road or design control")
                    adjusted.extend(xy(located["replacement_world"]))
                else:
                    adjusted.extend(project(located["replacement_pixels"]))
                stop = hi + 1
            adjusted.extend(raw[stop:])
            if len(adjusted) < 2:
                raise ValueError("Correction removed the measured edge")
            final = deviations(np.asarray(adjusted), pieces, limit)
        results[key] = {"handles": handles, "parts": parts, "original": original, "final": final, "localized_changes": len(changes),
                        "material_verified": material, "endpoints_reviewed": rec.get("endpoints_verified") is True,
                        "verified": bool(native_bound and registration["verified"] and material and final["within_budget"]
                                         and rec.get("endpoints_verified") is True)}
    return {"audit": "saved_outline", "drawing_sha256": version, "image_sha256": image_sha,
            "evidence": {key: case[key] for key in ("source_image", "observations", "native", "controls", "review",
                                                    "readback_receipt") if case.get(key)},
            "observations_sha256": case["observations"]["sha256"], "native_sha256": case["native"]["sha256"],
            "tolerance_m": limit, "native_version_verified": native_bound, "registration": registration, "runs": results,
            "required_source_ids": sorted(required), "unmapped": sorted(required - results.keys()),
            "verified": required == results.keys() and all(r["verified"] for r in results.values())}
