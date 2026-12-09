"""Order dependent CAD checks after a real change. Pure: no drawing writes or approval steps."""
from collections import defaultdict
import math
import ntpath

ORDER=("viewport_scale","paper_annotation_style","source_control","grade_value","slope_segment","grade_display","dimension_value",
       "continuous_dimension_layout","continuous_visual","radius_layout","radius_visual","coordinate_layout","joint_display","saved_sheet")
START={
    "site_geometry": ("source_control",),
    "grade_basis": ("grade_value",), "grade_value": ("grade_value",),
    "grade_role": ("source_control",), "grade_display": ("grade_display",),
    "slope_display": ("grade_display",), "slope_controls": ("slope_segment",),
    "dimension_measure": ("dimension_value",),
    "continuous_layout": ("continuous_dimension_layout",),
    "radius_layout": ("radius_layout",), "coordinate_layout": ("coordinate_layout",),
    "viewport": ("viewport_scale","paper_annotation_style","grade_display","continuous_dimension_layout"),
    "viewport_scale": ("viewport_scale","paper_annotation_style","grade_display","continuous_dimension_layout"),
    "viewport_display": ("grade_display","continuous_dimension_layout","joint_display"),
    "paper_annotation_style": ("viewport_scale","paper_annotation_style"),
    "text_style": ("viewport_scale","paper_annotation_style","grade_display","continuous_dimension_layout"),
}
PAPER_CHANGES = {"viewport", "viewport_scale", "viewport_display", "paper_annotation_style", "text_style"}
PAPER_FAMILIES = {"grade", "dimension", "coordinate", "index", "text", "section",
                  "layout", "tree", "groundcover", "planting"}


def _matches_paper_size(sample, viewport_scale):
    actual = sample["effective_length"]
    target = sample["target_mm"]
    tolerance = sample["tolerance_mm"]
    scale = 1.0 if sample["space"] == "paper" else viewport_scale
    if (sample["space"] not in ("paper", "model")
            or not all(map(math.isfinite, (actual, target, tolerance, scale)))
            or min(actual, target, tolerance) < 0 or scale <= 0):
        raise ValueError("Invalid measured paper size, role target or viewport scale")
    return abs(actual * scale - target) <= tolerance


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def printed_height(sample):
    """Effective native text height already includes the object's own scaling."""
    height = sample.get("effective_height")
    factor = sample.get("plot_factor")
    if sample.get("space") not in ("model", "paper"):
        return None
    scale = 1.0 if sample["space"] == "paper" else sample.get("viewport_scale")
    if not all(_number(v) and v > 0 for v in (height, scale, factor)):
        return None
    return height * scale * factor


def glyph_mask(ink):
    """Encode a clean, upright glyph/run crop. Positive pixels are ink, zero is background."""
    from PIL import Image
    ink = ink.convert("L")
    bounds = ink.getbbox()
    if not bounds:
        raise ValueError("字形样本无可测笔画")
    reduced = ink.crop(bounds).resize((64, 64), Image.Resampling.BOX)
    return reduced.point(lambda value: 255 if value >= 128 else 0, mode="1").tobytes().hex()


def _ink_bits(value):
    if not isinstance(value, str) or len(value) != 1024:
        return None
    try:
        bits = int.from_bytes(bytes.fromhex(value), "big")
    except ValueError:
        return None
    return bits or None


def native_text_profiles(root, role, evidence):
    """Resolve each displayed text run through its own TextStyleId in this DWG."""
    profiles = []
    props = root.get("properties", {})
    for run_index, run in enumerate(root["texts"]):
        style = run.get("style") or {}
        mirrors = [run.get("mirror_x"), run.get("mirror_y")]
        tilt = run.get("oblique_radians")
        profiles.append({"evidence": evidence, "source_handle": root["handle"], "role": role,
                         "run_index":run_index, "root_text_count":len(root["texts"]),
                         "unreadable_branches":root.get("unavailable", []),
                         "native_type": root["type"], "root_font_selector": props.get("FontStyle"),
                         "display_path": run["chain"], "text": run["text"],
                         "style_handle": style.get("handle"), "style": style.get("name"),
                         "font": style.get("font"), "bigfont": style.get("bigfont"),
                         "style_width_factor": style.get("table_width"), "width_factor": run.get("object_width"),
                         "effective_height": run.get("effective_height"),
                         "oblique_deg": math.degrees(tilt) if _number(tilt) else None,
                         "mirrored": mirrors if None not in mirrors else None})
    return profiles


def read_native_text_sample(receipt, source_sha256, handle, role, evidence):
    if receipt.get("status") != "READ_ONLY":
        raise ValueError("需要已完成的原生读取回执")
    sources = [s for s in receipt["samples"] if s["source_sha256"] == source_sha256]
    if len(sources) != 1:
        raise ValueError("请指定本次读取的唯一源图版本")
    roots = [r for r in sources[0]["roots"] if r["handle"].casefold() == handle.casefold()]
    if len(roots) != 1:
        raise ValueError("该源图版本中没有唯一的对应标高或引出对象")
    root = roots[0]
    return {"source_sha256": source_sha256, "handle": root["handle"], "properties": root["properties"],
            "intermediate": root["intermediate"], "unavailable": root["unavailable"],
            "profiles": native_text_profiles(root, role, evidence)}


def paper_style_audit(reference, actual, tolerance_mm, max_shape_difference=None):
    """Compare a chosen same-role standard with one readback and its printed glyphs."""
    if not _number(tolerance_mm) or tolerance_mm < 0:
        raise ValueError("需要本次纸面量测容差（毫米）")
    if max_shape_difference is not None and (not _number(max_shape_difference)
                                             or not 0 <= max_shape_difference <= 1):
        raise ValueError("字形差异容差应为 0 到 1 之间的已定值")
    failed, missing = [], []
    shape_differences = {}

    def compare(name, a, b, numeric=False, tolerance=0.0):
        if a is None or b is None or (numeric and not (_number(a) and _number(b))):
            missing.append(name)
        elif numeric:
            if abs(a-b) > tolerance + 1e-9:
                failed.append(name)
        elif a != b:
            failed.append(name)

    def font_name(value):
        if isinstance(value, str):
            return ntpath.basename(value.strip()).casefold().removesuffix(".shx")
        return None

    for side, sample in (("reference", reference), ("actual", actual)):
        if not sample.get("evidence"):
            missing.append(side + ".evidence")
        resolved = sample.get("fonts_resolved")
        if resolved is False:
            failed.append(side + ".fonts_resolved")
        elif resolved is not True:
            missing.append(side + ".fonts_resolved")
    for key in ("role","native_type","style"):
        compare(key, reference.get(key) or None, actual.get(key) or None)
    compare("mirrored", reference.get("mirrored"), actual.get("mirrored"))
    for key in ("font","bigfont"):
        a, b = font_name(reference.get(key)), font_name(actual.get(key))
        compare(key, a if a or key == "bigfont" else None, b if b or key == "bigfont" else None)
    for key in ("width_factor","oblique_deg"):
        compare(key, reference.get(key), actual.get(key), numeric=True)
    if reference.get("native_type") in ("TDbSymbElevation", "TDbSymbMultiLeader"):
        for side,sample in (("reference",reference), ("actual",actual)):
            chain = sample.get("display_path") or []
            if (not sample.get("style_handle") or len(chain) < 2 or chain[0] != sample.get("native_type")
                    or chain[-1] not in ("AcDbText","AcDbMText")):
                missing.append(side + ".resolved_text_style")
        compare("style_width_factor", reference.get("style_width_factor"), actual.get("style_width_factor"), True)
        if reference.get("root_font_selector"):
            compare("root_font_selector", reference["root_font_selector"], actual.get("root_font_selector"))
        if reference.get("editor_style"):
            compare("editor_style", reference["editor_style"], actual.get("editor_style"))
            for side,sample in (("reference",reference), ("actual",actual)):
                if not sample.get("editor_evidence"):
                    missing.append(side + ".editor_evidence")
    target, measured = printed_height(reference), printed_height(actual)
    compare("printed_effective_height_mm", target, measured, True, tolerance_mm)
    probes = reference.get("glyphs_mm") or {}
    if not probes:
        missing.append("glyphs_mm")
    for text, expected in probes.items():
        observed = (actual.get("glyphs_mm") or {}).get(text)
        if not (text and isinstance(expected,(list,tuple)) and len(expected) == 2
                and isinstance(observed,(list,tuple)) and len(observed) == 2
                and all(_number(v) and v > 0 for v in (*expected, *observed))):
            missing.append("glyphs_mm." + text)
            continue
        for axis, a, b in zip(("width","height"), expected, observed):
            compare(f"glyphs_mm.{text}.{axis}", a, b, True, tolerance_mm)
        ref_ink = _ink_bits((reference.get("glyph_masks") or {}).get(text))
        cur_ink = _ink_bits((actual.get("glyph_masks") or {}).get(text))
        if ref_ink is None or cur_ink is None or max_shape_difference is None:
            missing.append("glyph_masks." + text)
        else:
            difference = (ref_ink ^ cur_ink).bit_count() / (ref_ink | cur_ink).bit_count()
            shape_differences[text] = difference
            if difference > max_shape_difference:
                failed.append("glyph_masks." + text)
    for key in ("baseline_offset_mm","line_spacing_mm"):
        if key in reference:
            compare(key, reference[key], actual.get(key), True, tolerance_mm)
    return {"status":"MISMATCH" if failed else "INCOMPLETE" if missing else "MATCH",
            "reference_printed_height_mm":target, "actual_printed_height_mm":measured,
            "shape_differences":shape_differences,"failed":failed, "missing":missing}

def recheck_plan(version, changes, observations=()):
    """Each change names its engineering source(s), involved families and affected actual views.
    Only same-version evidence for this exact change and stage can resolve the step.
    """
    changes = tuple(changes)
    if not changes:return dict(steps=[],pending=[],scope_unknown=[],complete=True)
    style_changes = {event["id"] for event in changes if event["changed"] == "text_style"}
    verified = {}
    viewport_scales = {}
    current = [row for row in observations if row.get("drawing_sha256") == version]
    for row in current:
        if row["stage"] == "viewport_scale" and row.get("passed") is True and row.get("evidence"):
            for view, scale in row.get("viewport_scales", {}).items():
                if view in row.get("views", ()) and type(scale) in (int, float) and math.isfinite(scale) and scale > 0:
                    viewport_scales[row["change"], view] = scale
    for x in current:
        samples = defaultdict(list)
        styles = defaultdict(list)
        run_coverage = defaultdict(dict)
        if x["stage"] == "paper_annotation_style":
            for sample in x.get("paper_sizes", ()):
                scale = viewport_scales.get((x["change"], sample["view"]))
                if scale is not None:
                    samples[sample["source"], sample["view"]].append(_matches_paper_size(sample, scale))
            for sample in x.get("style_comparisons", ()):
                actual = dict(sample["actual"])
                subject = (sample["source"], sample["view"])
                for side, profile in (("reference",sample["reference"]),("actual",actual)):
                    if "root_text_count" not in profile:
                        continue  # Existing single-run measurements retain their scope.
                    count, ordinal = profile["root_text_count"], profile.get("run_index")
                    if (type(count) is not int or type(ordinal) is not int or not 0 <= ordinal < count
                            or profile.get("unreadable_branches")):
                        styles[subject].append(False)
                        continue
                    key = (side, profile.get("evidence"), profile.get("source_handle"), count)
                    run_coverage[subject].setdefault(key,set()).add(ordinal)
                scale = viewport_scales.get((x["change"], sample["view"]))
                consistent = scale is not None
                if actual.get("space") == "model" and consistent:
                    reported = actual.get("viewport_scale", scale)
                    consistent = _number(reported) and math.isclose(reported, scale, rel_tol=1e-9)
                    actual["viewport_scale"] = scale
                matches = paper_style_audit(sample["reference"], actual, sample["tolerance_mm"],
                                            sample.get("max_shape_difference"))
                styles[sample["source"], sample["view"]].append(consistent and matches["status"] == "MATCH")
        for subject, roots in run_coverage.items():
            styles[subject].append(all(len(seen) == key[-1] for key, seen in roots.items()))
        for src in x.get("sources",[]):
            for view in x.get("views",[]):
                measured = samples.get((src, view))
                if x["stage"] == "paper_annotation_style":
                    paper_ok = bool(measured) and all(measured)
                    style = styles.get((src, view))
                    if x["change"] in style_changes or style is not None:
                        paper_ok = bool(style) and all(style) and all(measured or ())
                elif x["stage"] == "viewport_scale":
                    paper_ok = (x["change"], view) in viewport_scales
                else:
                    paper_ok = True
                verified[(x["change"],x["stage"],src,view)]=x.get("passed") is True and bool(x.get("evidence")) and paper_ok
    parents={"viewport_scale":(),"paper_annotation_style":("viewport_scale",),
             "source_control":(),"grade_value":("source_control",),"slope_segment":("source_control","grade_value"),
             "grade_display":("source_control","grade_value","slope_segment","paper_annotation_style"),
             "dimension_value":("source_control",),
             "continuous_dimension_layout":("dimension_value","source_control","paper_annotation_style"),
             "continuous_visual":("continuous_dimension_layout",),
             "radius_layout":("continuous_visual","continuous_dimension_layout","paper_annotation_style"),
             "radius_visual":("radius_layout",),"coordinate_layout":("radius_visual","paper_annotation_style"),
             "joint_display":("grade_display","radius_layout","coordinate_layout","radius_visual","paper_annotation_style"),
             "saved_sheet":("joint_display",)}
    steps=defaultdict(list);pending=[];unknown=[];seen=set()
    for event in changes:
        identity=event["id"];kind=event["changed"];families=set(event["families"])
        allowed = PAPER_FAMILIES if kind in PAPER_CHANGES else {"grade", "dimension"}
        if not identity or identity in seen or not families or families - allowed:
            raise ValueError("Distinct change identity and valid drawing families required")
        seen.add(identity)
        sources=sorted(set(event.get("sources",[])));views=sorted(set(event.get("views",[])))
        if not sources or not views:
            unknown.append(identity);continue
        entry = "viewport_display" if kind == "viewport" and event.get("scale_changed") is False else kind
        stages=set(START[entry])
        if "paper_annotation_style" in stages and "coordinate" in families:
            stages.add("coordinate_layout")
        if "source_control" in stages:
            if "grade" in families:stages.add("grade_value")
            if "dimension" in families:stages.add("dimension_value")
        if "grade" not in families:stages-= {"grade_value","slope_segment","grade_display"}
        if "dimension" not in families:stages-= {"dimension_value","continuous_dimension_layout","radius_layout"}
        if not stages:raise ValueError("Changed property and families do not agree")
        if "grade_value" in stages:
            stages.add("grade_display")
            if event.get("grade_role")!="position_only" or not event.get("role_evidence"):
                stages.add("slope_segment")
        # A change of slope role can remove previously existing segments, even if the new role is positioning only.
        if kind=="grade_role" and "grade" in families:stages.add("slope_segment")
        if "slope_segment" in stages:stages.add("grade_display")
        if "dimension_value" in stages:stages.add("continuous_dimension_layout")
        if "continuous_dimension_layout" in stages:stages.add("radius_layout")
        if event.get("mixed_dimension_sheet") is True:
            if "continuous_dimension_layout" in stages:stages.add("continuous_visual")
            if "radius_layout" in stages:stages.update(("radius_visual","coordinate_layout"))
        stages.update(("joint_display","saved_sheet"))
        done=set()
        for stage in ORDER:
            if stage not in stages:continue
            refs=sorted(set(event.get("dependents",{}).get(stage,sources)))
            if not refs:raise ValueError("Empty affected source scope")
            covered=all(verified.get((identity,stage,src,view),False) for src in refs for view in views)
            prior_open=bool((set(parents[stage]) & stages)-done)
            state="verified" if covered and not prior_open else ("after_upstream" if prior_open else "check")
            row=dict(change=identity,stage=stage,sources=refs,views=views,state=state)
            steps[stage].append(row)
            if state=="verified":done.add(stage)
            else:pending.append((identity,stage))
    return dict(steps=[row for stage in ORDER for row in steps[stage]],pending=pending,scope_unknown=unknown,
                complete=not pending and not unknown)


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path
    parser = argparse.ArgumentParser(description="按已选标准图母样核字体、字形及实际纸面大小")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--text-style", type=Path, help="对比同角色母样与当前字形")
    mode.add_argument("--native-text", type=Path, help="读取指定源图及原生对象的字体引用与各段字宽")
    parser.add_argument("--source-sha")
    parser.add_argument("--handle")
    parser.add_argument("--role")
    args = parser.parse_args()
    if args.native_text:
        if not all((args.source_sha, args.handle, args.role)):
            parser.error("--native-text 需要 --source-sha、--handle 和 --role")
        verdict = read_native_text_sample(json.loads(args.native_text.read_bytes()), args.source_sha,
                                          args.handle, args.role, str(args.native_text))
    else:
        verdict = paper_style_audit(**json.loads(args.text_style.read_bytes()))
    print(json.dumps(verdict, ensure_ascii=False, indent=2))
    raise SystemExit(0 if args.native_text or verdict["status"] == "MATCH" else 1)
