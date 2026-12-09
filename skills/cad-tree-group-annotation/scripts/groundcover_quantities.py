"""Reconcile effective native planting areas, visible text runs and scoped table rows."""
from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re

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
