"""Verify requested section dependencies from bound native and paper observations."""

from decimal import Decimal, ROUND_HALF_UP
import math
import re

from annotation_clearance import _inside, _point_segment, intersects, part


ROLES = {"dimension", "slope", "material_note", "coverage", "sheet"}
NUMERIC_EPSILON = 1e-9
PAPER_READBACK_EPSILON_MM = 1e-6


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _number(value):
    _require(type(value) in (int, float) and math.isfinite(value), "需要有限数值")
    return value


def _positive(value):
    value = _number(value)
    _require(value > 0, "需为正值")
    return value


def _pair(value):
    _require(isinstance(value, (list, tuple)) and len(value) == 2, "需要同坐标系二维点或数值对")
    return tuple(map(_number, value))


def _path(value, *, count=None):
    _require(isinstance(value, list) and len(value) >= 2, "需要有限路径的实测点")
    _require(count is None or len(value) == count, "真控制点数量不一致")
    points = list(map(_pair, value))
    _require(all(a != b for a, b in zip(points, points[1:])), "有限路径存在重合测点")
    return points


def _box(value):
    _require(isinstance(value, (list, tuple)) and len(value) == 4, "需要实测矩形范围")
    box = tuple(map(_number, value))
    _require(box[0] <= box[2] and box[1] <= box[3], "实测范围端点颠倒")
    return box


def _boxes(values):
    _require(isinstance(values, list), "需要范围列表，查实没有对象时提供空列表")
    return list(map(_box, values))


def _contains(outer, inner, margin=0):
    return (outer[0] + margin - NUMERIC_EPSILON <= inner[0]
            and outer[1] + margin - NUMERIC_EPSILON <= inner[1]
            and inner[2] <= outer[2] - margin + NUMERIC_EPSILON
            and inner[3] <= outer[3] - margin + NUMERIC_EPSILON)


def _margin(spec, field, default=0):
    value = _number(spec.get(field, default))
    _require(value >= 0, f"{field} 需要非负")
    return value


def _check_display(printed, expected, decimals):
    _require(isinstance(printed, str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", printed),
             "缺实际实显数字或数字格式不符")
    _require(math.isfinite(expected), "实算量值超范围")
    if decimals is None:
        _require(math.isclose(float(printed), expected, rel_tol=0, abs_tol=NUMERIC_EPSILON),
                 f"实显 {printed}，几何复算 {expected}")
        return
    places = len(printed.partition(".")[2])
    _require(places == decimals, f"实显 {printed} 的小数位数应为 {decimals}")
    quantum = Decimal(1).scaleb(-decimals)
    rounded = Decimal(str(expected)).quantize(quantum, rounding=ROUND_HALF_UP)
    _require(Decimal(printed) == rounded, f"实显 {printed}，几何舍入后应为 {rounded}")


def _dimension(spec, fact):
    source = _path(fact["source_points"], count=2)
    tips = _path(fact["dimension_points"], count=2)
    tol = _margin(spec, "coordinate_tolerance", NUMERIC_EPSILON)
    same_pair = any(all(math.dist(a, b) <= tol for a, b in zip(source, ordered))
                    for ordered in (tips, tips[::-1]))
    _require(same_pair, "尺寸界线端未接现行两个真控制点")
    axis = spec.get("measure_axis")
    if axis:
        delta = [abs(b - a) for a, b in zip(*source)]
        measure = {"x": delta[0], "z": delta[1], "aligned": math.hypot(*delta)}[axis]
        _require(measure > 0, "目标量测方向没有有效工程距离")
        _check_display(fact["display_value"], measure * spec.get("display_multiplier", 1),
                       spec.get("display_decimals"))


def _slope(spec, fact):
    points = _path(fact["source_points"], count=2)
    dx, dz = [abs(b - a) * scale for (a, b), scale in
              zip(zip(*points), spec.get("source_scale", (1, 1)))]
    convention = spec.get("ratio_convention", "rise:run")
    _require(fact["value_unit"] == convention, "实显坡值单位与本图坡比表达不一致")
    _require(isinstance(fact["display"], str), "缺纸面实显坡值")
    display = fact["display"].strip()
    if convention == "rise:run":
        _require(dx > 0 and dz > 0, "没有同单位的有效斜坡水平距和高差")
        match = re.fullmatch(r"1\s*[:：]\s*([0-9]+(?:\.[0-9]+)?)", display)
        _require(match is not None, "实显坡比须为 1:水平距/高差")
        value, expected = match[1], dx / dz
    else:
        _require(dx > 0 and display.endswith(("%", "％")), "缺有效长度或实显百分号")
        value, expected = display[:-1].rstrip(), 100 * dz / dx
    _check_display(value, expected, spec.get("display_decimals"))
    if spec.get("require_slope_placement"):
        distance = _point_segment(_pair(fact["slope_anchor"]), *points)
        _require(distance <= _margin(spec, "coordinate_tolerance", NUMERIC_EPSILON),
                 "坡注未落在真实有限坡段")


def _paper_ink(raw):
    if isinstance(raw, list):
        raw = {"kind": "leader", "points": raw}
    return part(raw)


def _material_note(spec, fact):
    leader = _path(fact["leader_points"])
    region = fact.get("target_region")
    target = _path(region if region is not None else fact["target_path"])
    inside = False
    if region is not None:
        _require(len(set(target)) >= 3, "缺有效构造区域环")
        inside = _inside(leader[0], target)
        if target[0] != target[-1]:
            target.append(target[0])
    distance = min(_point_segment(leader[0], a, b) for a, b in zip(target, target[1:]))
    _require(inside or distance <= _margin(spec, "coordinate_tolerance", NUMERIC_EPSILON),
             "做法引注未落回对应构件的有限区段")
    note = list(map(_paper_ink, fact["note_ink"]))
    _require({"leader", "text"} <= {item.kind for item in note}, "缺实际纸面引线或字形")
    _require(isinstance(fact["neighboring_ink"], list), "缺范围内邻注及新增线的纸面几何")
    neighbors = list(map(_paper_ink, fact["neighboring_ink"]))
    gap = _margin(spec, "paper_gap")
    _require(not any(intersects(a, b, gap) for a in note for b in neighbors),
             "实际引线或文字触及需避让的邻注或新增线")


def _coverage(spec, fact):
    bounds = _boxes(fact["affected_bounds"])
    frames = _boxes(fact["frames"])
    _require(len(bounds) == len(spec["controls"]), "实改范围未逐一绑定要求的几何和联动标注")
    if spec.get("frame_mode", "cover") == "remove":
        _require(not frames, "已销项的图位仍有审阅红框")
    else:
        for control, box in zip(spec["controls"], bounds):
            _require(any(_contains(frame, box, _margin(spec, "margin_mm")) for frame in frames),
                     f"红框未完整覆盖 {control}")


def _sheet(spec, fact):
    intended = _pair(spec["page_mm"])
    actual = _pair(fact["page_mm"])
    tolerance = _margin(spec, "paper_tolerance_mm", PAPER_READBACK_EPSILON_MM)
    equal_size = all(abs(a - b) <= tolerance for a, b in zip(intended, actual))
    if not equal_size and spec.get("allow_enlargement"):
        width = _positive(fact["required_width_mm"])
        equal_size = (intended[0] + tolerance < width <= actual[0] + tolerance
                      and abs(actual[1] - intended[1]) <= tolerance)
    _require(equal_size, f"实际出图幅面为 {actual} mm，要求 {intended} mm")
    if "section_scale" in spec:
        _require(abs(_positive(fact["section_scale"]) - spec["section_scale"]) <= NUMERIC_EPSILON,
                 "断面出图实际比例改变")
    frame = _box(fact["print_bounds"])
    content = _box(fact["content_bounds"])
    _require(_contains(frame, content, _margin(spec, "margin_mm")), "实际线、字或尺寸超出有效印刷框")
    required = _boxes(fact["required_regions"])
    visible = _boxes(fact["visible_regions"])
    _require(len(required) == len(visible) == len(spec["controls"]), "必需构造实印范围未逐一绑定")
    for control, need, shown in zip(spec["controls"], required, visible):
        _require(_contains(shown, need) and _contains(frame, shown), f"{control} 实印范围缺损")
    if spec.get("require_break"):
        _require(isinstance(fact["breaks"], list) and fact["breaks"], "缺母样对应的实际折断符号")
        for mark in fact["breaks"]:
            p, q = _pair(mark["start"]), _pair(mark["end"])
            _require(p != q and all(_contains(frame, (*v, *v)) for v in (p, q)),
                     "折断符号无有效端点或超出图框")


CHECKS = {"dimension": _dimension, "slope": _slope, "material_note": _material_note,
          "coverage": _coverage, "sheet": _sheet}


def _validate_spec(spec):
    role = spec["role"]
    _require(role in ROLES, "未知断面联动角色")
    _require(isinstance(spec["feature"], str) and spec["feature"].strip(), "缺同址构件定位")
    controls = spec["controls"]
    _require(isinstance(controls, list) and controls and all(isinstance(v, str) and v.strip() for v in controls),
             "缺可定位的现行控制及受影响范围")
    _require(len(set(controls)) == len(controls), "控制重复")
    if role in {"dimension", "slope"}:
        _require(len(controls) == 2, "需要两个现行真控制")
    if "display_decimals" in spec:
        decimals = spec["display_decimals"]
        _require(type(decimals) is int and 0 <= decimals <= 12, "显示小数位数超范围")
    if role == "dimension":
        _require(spec.get("measure_axis") in {None, "x", "z", "aligned"}, "尺寸量测方向未识别")
        _positive(spec.get("display_multiplier", 1))
    if role == "slope":
        _require(spec.get("ratio_convention", "rise:run") in {"rise:run", "percent"}, "坡比表达未识别")
        for scale in _pair(spec.get("source_scale", (1, 1))):
            _positive(scale)
    if role == "coverage":
        _require(spec.get("frame_mode", "cover") in {"cover", "remove"}, "审阅红框用途未识别")
    if role == "sheet":
        for length in _pair(spec["page_mm"]):
            _positive(length)
        if "section_scale" in spec:
            _positive(spec["section_scale"])


def check_linkage(required_dependencies, facts, *, stage):
    """Return validated dependency plan and pending reasons for prepare/execution/review.

    Callers bind the revision, evidence source and view before supplying observations.
    Every dependency has an ID, role, native feature locator and ordered control locators.
    Execution and independent review use their own same-role observations.
    """
    _require(stage in {"prepare", "execution", "review"}, "断面联动阶段未识别")
    plan = {"required_dependencies": [], "verified_dependencies": []}
    if not isinstance(required_dependencies, list) or not required_dependencies:
        return plan, ["断面联动缺所需实物、控制或受影响范围"]
    expected, reasons = {}, []
    for spec in required_dependencies:
        key = spec.get("id") if isinstance(spec, dict) else None
        try:
            _require(isinstance(key, str) and key.strip() and key not in expected, "依赖 ID 缺失或重复")
            _validate_spec(spec)
        except (ValueError, KeyError, TypeError, ArithmeticError) as error:
            reasons.append(f"{key or '断面联动'}｜{error}")
            continue
        expected[key] = spec
        plan["required_dependencies"].append(spec)
    if stage == "prepare":
        return plan, reasons
    observations = {key: [] for key in expected}
    for fact in facts if isinstance(facts, list) else []:
        if isinstance(fact, dict) and isinstance(fact.get("id"), str) and fact["id"] in observations:
            observations[fact["id"]].append(fact)
    for key, spec in expected.items():
        try:
            _require(len(observations[key]) == 1, "缺唯一同版观察记录")
            fact = observations[key][0]
            _require(all(fact.get(field) == spec[field] for field in ("role", "feature", "controls")),
                     "观察记录的对象角色或现行控制不对应")
            CHECKS[spec["role"]](spec, fact)
        except KeyError as error:
            reasons.append(f"{key}｜缺实测字段 {error.args[0]}")
        except (ValueError, TypeError, ArithmeticError, AttributeError) as error:
            reasons.append(f"{key}｜{error}")
        else:
            plan["verified_dependencies"].append(key)
    return plan, reasons
