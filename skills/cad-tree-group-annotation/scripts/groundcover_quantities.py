"""Reconcile effective native planting areas, visible text runs and scoped table rows."""
from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
import math

UNIT = r"(?:㎡|m²|m2|m\^U2\^U)"
AREA = re.compile(r"(?<![\d.])([+-]?\d+(?:\.\d+)?)\s*"+UNIT+r"(?![a-zA-Z0-9²])",re.IGNORECASE)


def number(value):
    try:
        result = Decimal(str(value))
    except (TypeError, ValueError, InvalidOperation):
        raise ValueError("净面积需要有限的平方米数值") from None
    if not result.is_finite() or result < 0:
        raise ValueError("净面积需要有限的非负数值")
    return result


def formatted(value, places):
    if type(places) is not int or not 0 <= places <= 12:
        raise ValueError("按本次表或标注给出实际小数位")
    return format(value.quantize(Decimal(1).scaleb(-places),rounding=ROUND_HALF_UP),"f")


def compact(text):
    return "".join(text.split())


def check_area_partitions(partitions, regions, issue):
    """Compare unrounded native areas with the independently approved outer domain."""
    for part in partitions:
        ids = part["region_ids"]
        if (not part.get("basis") or not ids or len(set(ids)) != len(ids)
                or any(rid not in regions or regions[rid].get("net_m2") is None for rid in ids)):
            issue("AREA_PARTITION_INCOMPLETE", partition=part["id"])
            continue
        total = sum((number(regions[rid]["net_m2"]) for rid in ids), Decimal(0))
        delta = total - number(part["area_m2"])
        if abs(delta) > number(part["tolerance_m2"]):
            issue("AREA_PARTITION_MISMATCH", partition=part["id"], difference_m2=str(delta))


def check_pa(region, label, view, parts, issue, loc):
    # Rings are supplied by the same native export, in model XY, including islands.
    from preflight_tree_groups import _point, _inside, _point_segment
    boundary = region.get("anchor_boundary", {})
    rings = [[_point(p) for p in ring] for ring in boundary.get("rings", [])]
    point = label.get("world_anchor")
    if (not boundary.get("basis") or not rings or any(len(set(r)) < 3 for r in rings)
            or point is None or boundary.get("error") is None):
        issue("PA_ANCHOR_GEOMETRY_MISSING", **loc)
    else:
        anchor = _point(point)
        error = float(number(boundary["error"]))
        dist = min(_point_segment(anchor,a,b) for ring in rings for a,b in zip(ring,ring[1:]+ring[:1]))
        if dist <= error or sum(_inside(anchor, ring) for ring in rings) % 2 != 1:
            issue("PA_ANCHOR_OUTSIDE_OR_ON_EDGE", **loc)
    expected = view.get("pa_direction") or {}
    if not expected.get("basis") or not parts:
        issue("PA_PAPER_DIRECTION_MISSING", **loc)
        return
    target = float(expected["degrees"])
    tolerance = float(number(expected["tolerance_deg"]))
    if not math.isfinite(target) or tolerance >= 180:
        raise ValueError("PA 纸面读向及母样角差范围无效")
    for part in parts:
        baseline = part.get("paper_baseline")
        if not baseline or len(baseline) != 2:
            issue("PA_BASELINE_MISSING", **loc)
            continue
        a, b = map(_point, baseline)
        angle = math.degrees(math.atan2(b[1]-a[1], b[0]-a[0]))
        if a == b or abs(math.remainder(angle-target,360)) > tolerance + 1e-9:
            issue("PA_PAPER_DIRECTION_MISMATCH", **loc)


def audit_groundcover(scope, views, version):
    if scope is None:
        return {"status":"NOT_CHECKED","issues":[]}
    issues = []
    def issue(kind, **where):
        issues.append({"kind":kind,**where})
    if not isinstance(version,str) or not re.fullmatch("[0-9a-fA-F]{64}",version) or scope.get("drawing_sha256") != version:
        issue("SOURCE_VERSION_UNVERIFIED")
    regions = {}
    required = set()
    for row in scope["regions"]:
        rid = row["id"]
        if not rid or rid in regions or not row.get("name") or not row.get("required_views"):
            raise ValueError("分区须有独立身份、品种及真实图幅职责")
        if not isinstance(row["required_views"], list) or not all(isinstance(v,str) and v for v in row["required_views"]):
            raise ValueError("职责视口须为图位 ID 数组")
        regions[rid] = row
        required.update((rid,v) for v in row["required_views"])
        if not row.get("basis") or row.get("net_m2") is None:
            issue("NET_AREA_BASIS_MISSING",region=rid)
        else:
            formatted(number(row["net_m2"]),row["decimals"])
    check_area_partitions(scope.get("area_partitions", []), regions, issue)
    for rid,row in regions.items():
        sample = row.get("sample_hatch")
        if sample is not None:
            fields = sample.get("fields", {})
            if not sample.get("basis") or not fields or not {"pattern", "layer"} <= fields.keys():
                issue("HATCH_SAMPLE_MISSING", region=rid)
            elif any(row.get("actual_hatch", {}).get(k) != v for k,v in fields.items()):
                issue("HATCH_DIFFERS_FROM_SAMPLE", region=rid)
    observed = Counter()
    view_ids = [v["id"] for v in views]
    if len(view_ids) != len(set(view_ids)):
        raise ValueError("视口 ID 重复")
    if not regions and not scope.get("basis"):
        issue("EMPTY_SOURCE_SCOPE_UNVERIFIED")
    required_views = {vid for _,vid in required}
    for view in views:
        vid = view["id"]
        if vid in required_views and (not view.get("inventory_basis") or "groundcover" not in view.get("inventory_families", ())):
            issue("VIEW_READBACK_MISSING",view=vid)
        for label in view["labels"]:
            if label["family"] != "groundcover":
                continue
            rid = label.get("region_id")
            loc = {"view":vid,"label":label["id"],"region":rid}
            if rid not in regions:
                issue("REGION_BINDING_UNKNOWN",**loc)
                continue
            observed[rid,vid] += 1
            row = regions[rid]
            parts = [x for x in label["parts"] if x["kind"]=="text"]
            if scope.get("native_pa"):
                check_pa(row, label, view, parts, issue, loc)
            if row.get("sample_hatch") is not None and rid not in view.get("visible_hatch_ids", []):
                issue("HATCH_NOT_VISIBLE_IN_ASSIGNED_VIEW", **loc)
            area_text = "".join(x.get("display_text","") for x in parts if "area" in x.get("roles",()))
            name_text = "".join(x.get("display_text","") for x in parts if "name" in x.get("roles",()))
            found = AREA.findall(area_text)
            if len(found)!=1:
                issue("AREA_TEXT_OR_UNIT_INVALID",**loc)
            elif row.get("net_m2") is not None and found[0] != formatted(number(row["net_m2"]),row["decimals"]):
                issue("DISPLAY_NET_AREA_MISMATCH",**loc)
            display_name = AREA.sub("",name_text).strip(" ：:，,")
            if compact(display_name) != compact(row["name"]):
                issue("SPECIES_MISMATCH",**loc)
    for rid,vid in sorted(required | observed.keys()):
        if observed[rid,vid]>1:
            issue("DUPLICATE_REGION_IN_VIEW",region=rid,view=vid)
        if (rid,vid) not in required:
            issue("UNASSIGNED_DISPLAY",region=rid,view=vid)
        elif not observed[rid,vid]:
            issue("EXPECTED_REGION_LABEL_ABSENT",region=rid,view=vid)
    if "table_rows" in scope or scope.get("table_region_ids"):
        if "table_rows" not in scope:
            issue("TABLE_READBACK_MISSING")
        expected = set(scope.get("table_region_ids",regions))
        counted = Counter()
        for table in scope.get("table_rows",()):
            ids = table["region_ids"]
            if not ids or len(ids) != len(set(ids)) or not set(ids) <= expected & regions.keys():
                issue("TABLE_REGION_BINDING_INVALID",row=table["id"])
                continue
            counted.update(ids)
            if not re.fullmatch(UNIT,table.get("unit","").strip(),re.IGNORECASE):
                issue("TABLE_AREA_UNIT_INVALID",row=table["id"])
            if any(compact(regions[k]["name"])!=compact(table["name"]) for k in ids):
                issue("TABLE_SPECIES_MISMATCH",row=table["id"])
            if all(regions[k].get("net_m2") is not None for k in ids):
                net=sum((number(regions[k]["net_m2"]) for k in ids),Decimal(0))
                if str(table["value"]).strip()!=formatted(net,table["decimals"]):
                    issue("TABLE_NET_AREA_MISMATCH",row=table["id"])
        for rid in sorted(expected):
            if counted[rid]!=1:
                issue("TABLE_REGION_MISSING_OR_REPEATED",region=rid)
    return {"status":"NEEDS_REVIEW" if issues else "MATCH","issues":issues,
            "physical_regions":len(regions),"expected_occurrences":len(required),
            "table_checked":"table_rows" in scope or bool(scope.get("table_region_ids"))}
