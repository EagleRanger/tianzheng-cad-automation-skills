#!/usr/bin/env python3
"""Accumulate tree counts and groundcover areas from Tianzheng annotations."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, asdict
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP
from pathlib import Path


AREA_RE = re.compile(r"^(?P<item>.+?)\s+(?P<value>\d+(?:\.\d+)?)m(?:\^U2\^U|\\U\+00B2|²|2)$", re.I)
TREE_RE = re.compile(r"^(?P<item>[\u3400-\u9fffA-Za-z][\u3400-\u9fffA-Za-z0-9（）()·\-]*?)\s+(?P<value>\d+(?:\.\d+)?)$")


@dataclass
class Annotation:
    handle: str
    source_type: str
    raw_text: str
    item: str
    category: str
    value: float
    x: float
    y: float
    cluster_id: int = -1
    status: str = "UNCLASSIFIED"
    reason: str = ""


def read_tsv(path: Path) -> list[dict[str, str]]:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "gb18030", "cp936"):
        try:
            text = data.decode(encoding)
            return list(csv.DictReader(text.splitlines(), delimiter="\t"))
        except UnicodeDecodeError:
            pass
    raise UnicodeError(f"cannot decode {path}")


def clean_text(value: str) -> str:
    return " ".join((value or "").strip().split())


def parse_annotations(text_rows: list[dict[str, str]], leader_rows: list[dict[str, str]]) -> list[Annotation]:
    result: list[Annotation] = []
    for row in text_rows:
        text = clean_text(row.get("TEXT", ""))
        match = TREE_RE.match(text)
        if not match:
            continue
        result.append(
            Annotation(
                handle=row["HANDLE"], source_type="TCH_TEXT", raw_text=text,
                item=match.group("item"), category="TREE_COUNT", value=float(match.group("value")),
                x=float(row.get("CENTER_X") or 0), y=float(row.get("CENTER_Y") or 0),
            )
        )
    for row in leader_rows:
        texts = [clean_text(row.get("UP_TEXT", "")), clean_text(row.get("DOWN_TEXT", ""))]
        for text in filter(None, texts):
            match = AREA_RE.match(text)
            if not match:
                continue
            result.append(
                Annotation(
                    handle=row["HANDLE"], source_type="TCH_MULTILEADER", raw_text=text,
                    item=match.group("item"), category="GROUNDCOVER_AREA", value=float(match.group("value")),
                    x=float(row.get("CENTER_X") or 0), y=float(row.get("CENTER_Y") or 0),
                )
            )
    return result


def euclidean(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def spatial_components(items: list[Annotation], radius: float) -> list[list[int]]:
    remaining = set(range(len(items)))
    components: list[list[int]] = []
    while remaining:
        seed = remaining.pop()
        component = [seed]
        queue = [seed]
        while queue:
            current = queue.pop()
            attached = [
                candidate for candidate in remaining
                if euclidean((items[current].x, items[current].y), (items[candidate].x, items[candidate].y)) <= radius
            ]
            for candidate in attached:
                remaining.remove(candidate)
                component.append(candidate)
                queue.append(candidate)
        components.append(component)
    return components


def load_plant_points(path: Path, statuses: set[str]) -> list[tuple[float, float]]:
    points = []
    for row in read_tsv(path):
        if row.get("status") in statuses:
            points.append((float(row["x"]), float(row["y"])))
    return points


def choose_primary_cluster(items: list[Annotation], components: list[list[int]], plant_points: list[tuple[float, float]]) -> tuple[int, list[dict[str, object]]]:
    metrics = []
    for cluster_id, indices in enumerate(components):
        distances = []
        if plant_points:
            for index in indices:
                distances.append(min(euclidean((items[index].x, items[index].y), point) for point in plant_points))
        metric = {
            "cluster_id": cluster_id,
            "annotation_count": len(indices),
            "median_nearest_plant_distance": statistics.median(distances) if distances else None,
            "min_x": min(items[index].x for index in indices),
            "max_x": max(items[index].x for index in indices),
            "min_y": min(items[index].y for index in indices),
            "max_y": max(items[index].y for index in indices),
        }
        metrics.append(metric)
    if plant_points:
        primary = min(metrics, key=lambda row: (row["median_nearest_plant_distance"], -row["annotation_count"]))["cluster_id"]
    else:
        primary = max(metrics, key=lambda row: row["annotation_count"])["cluster_id"]
    return int(primary), metrics


def summarize(items: list[Annotation], category: str) -> list[dict[str, object]]:
    totals: dict[str, float] = defaultdict(float)
    counts: dict[str, int] = defaultdict(int)
    for item in items:
        if item.status == "COUNTED" and item.category == category:
            totals[item.item] += item.value
            counts[item.item] += 1
    return [
        {"item": item, "annotation_count": counts[item], "total": int(value) if value.is_integer() else value}
        for item, value in sorted(totals.items())
    ]


def write_csv(path: Path, rows: list[dict[str, object]], category: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if category == "TREE_COUNT":
        fieldnames = ["苗木项目", "标注条数", "累计数量（株）"]
        converted = [
            {"苗木项目": row["item"], "标注条数": row["annotation_count"], "累计数量（株）": row["total"]}
            for row in rows
        ]
    else:
        fieldnames = ["地被项目", "标注条数", "累计面积（m2）"]
        converted = [
            {"地被项目": row["item"], "标注条数": row["annotation_count"], "累计面积（m2）": row["total"]}
            for row in rows
        ]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(converted)
        writer.writerow({fieldnames[0]: "合计", fieldnames[1]: sum(row["annotation_count"] for row in rows), fieldnames[2]: sum(row["total"] for row in rows)})


def write_detail(path: Path, items: list[Annotation]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        fields = list(asdict(items[0]).keys()) if items else ["handle", "source_type", "raw_text", "item", "category", "value", "x", "y", "cluster_id", "status", "reason"]
        writer = csv.DictWriter(handle, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(asdict(item) for item in items)


def compare_blocks(tree_summary: list[dict[str, object]], plant_detail: Path, mappings: dict[str, list[str]]) -> list[dict[str, object]]:
    block_counts: dict[str, int] = defaultdict(int)
    for row in read_tsv(plant_detail):
        if row.get("status") in {"COUNTED", "REVIEW"}:
            block_counts[row["species"]] += 1
    annotation_totals = {row["item"]: int(row["total"]) for row in tree_summary}
    return [
        {
            "block_item": block_item,
            "annotation_items": "+".join(annotation_items),
            "block_count": block_counts.get(block_item, 0),
            "annotation_count": sum(annotation_totals.get(item, 0) for item in annotation_items),
            "difference_annotation_minus_block": sum(annotation_totals.get(item, 0) for item in annotation_items) - block_counts.get(block_item, 0),
        }
        for block_item, annotation_items in mappings.items()
    ]


def extract_groundcover_table(
    inventory_path: Path,
    title: str,
    name_header: str = "名称",
    area_header: str = "面积",
    x_tolerance: float = 2.0,
    y_tolerance: float = 1.0,
) -> list[dict[str, object]]:
    """Read the native MTEXT groundcover table without modifying the DWG."""
    rows = [row for row in read_tsv(inventory_path) if row.get("RECORD") == "TEXT"]
    title_rows = [row for row in rows if clean_text(row.get("ATTRIBUTES_OR_TEXT", "")) == title]
    if not title_rows:
        return []
    title_row = title_rows[0]
    name_headers = [row for row in rows if clean_text(row.get("ATTRIBUTES_OR_TEXT", "")) == name_header]
    area_headers = [row for row in rows if clean_text(row.get("ATTRIBUTES_OR_TEXT", "")) == area_header]
    if not name_headers or not area_headers:
        return []
    name_x = float(name_headers[0]["X"])
    area_x = float(area_headers[0]["X"])
    header_y = float(name_headers[0]["Y"])
    areas = [
        row for row in rows
        if float(row.get("Y") or 0) < header_y
        and abs(float(row.get("X") or 0) - area_x) <= x_tolerance
        and re.fullmatch(r"\d+(?:\.\d+)?", clean_text(row.get("ATTRIBUTES_OR_TEXT", "")))
    ]
    result = []
    for area in areas:
        area_y = float(area["Y"])
        name_parts = [
            row for row in rows
            if float(row.get("Y") or 0) < header_y
            and abs(float(row.get("X") or 0) - name_x) <= x_tolerance
            and abs(float(row.get("Y") or 0) - area_y) <= y_tolerance
            and not clean_text(row.get("ATTRIBUTES_OR_TEXT", "")).isdigit()
        ]
        if not name_parts:
            continue
        name_parts.sort(key=lambda row: float(row["X"]))
        item = "".join(clean_text(row["ATTRIBUTES_OR_TEXT"]) for row in name_parts)
        value = float(clean_text(area["ATTRIBUTES_OR_TEXT"]))
        result.append(
            {
                "item": item,
                "total": int(value) if value.is_integer() else value,
                "name_handle": "+".join(row.get("HANDLE", "") for row in name_parts),
                "area_handle": area.get("HANDLE", ""),
            }
        )
    return sorted(result, key=lambda row: str(row["item"]))


def compare_groundcover_table(
    ground_summary: list[dict[str, object]],
    table_rows: list[dict[str, object]],
    aliases: dict[str, list[str]],
) -> list[dict[str, object]]:
    table_by_item = {str(row["item"]): row for row in table_rows}
    comparisons = []
    matched_table_items: set[str] = set()
    for row in ground_summary:
        annotation_item = str(row["item"])
        candidates = [annotation_item, *aliases.get(annotation_item, [])]
        table_item = next((candidate for candidate in candidates if candidate in table_by_item), "")
        table_total = table_by_item[table_item]["total"] if table_item else None
        if table_item:
            matched_table_items.add(table_item)
        comparisons.append(
            {
                "annotation_item": annotation_item,
                "table_item": table_item,
                "name_relation": "同名" if table_item == annotation_item else ("名称不同（配置对照）" if table_item else "现有表未找到"),
                "annotation_total": row["total"],
                "table_total": table_total,
                "difference_annotation_minus_table": row["total"] - table_total if table_total is not None else None,
            }
        )
    for table_item, table_row in sorted(table_by_item.items()):
        if table_item not in matched_table_items:
            comparisons.append(
                {
                    "annotation_item": "",
                    "table_item": table_item,
                    "name_relation": "仅现有表存在",
                    "annotation_total": None,
                    "table_total": table_row["total"],
                    "difference_annotation_minus_table": None,
                }
            )
    return comparisons


def run(
    text_path: Path,
    leader_path: Path,
    plant_detail: Path,
    config_path: Path,
    output_dir: Path,
    prefix: str,
    table_inventory: Path | None = None,
) -> dict[str, object]:
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    items = parse_annotations(read_tsv(text_path), read_tsv(leader_path))
    components = spatial_components(items, float(config["cluster_radius"]))
    plant_points = load_plant_points(plant_detail, set(config["plant_reference_statuses"]))
    primary, cluster_metrics = choose_primary_cluster(items, components, plant_points)
    for cluster_id, indices in enumerate(components):
        for index in indices:
            items[index].cluster_id = cluster_id
            if cluster_id == primary:
                items[index].status = "COUNTED"
                items[index].reason = "annotation cluster overlaps actual planting symbols"
            else:
                items[index].status = "AUXILIARY_CLUSTER_EXCLUDED"
                items[index].reason = "spatially isolated copied/summary annotation cluster"

    tree_summary = summarize(items, "TREE_COUNT")
    ground_summary = summarize(items, "GROUNDCOVER_AREA")
    comparisons = compare_blocks(tree_summary, plant_detail, config["tree_block_groups"])
    table_rows = []
    ground_table_comparisons = []
    if table_inventory:
        table_rows = extract_groundcover_table(
            table_inventory,
            config.get("groundcover_table_title", "灌木地被面积表"),
        )
        ground_table_comparisons = compare_groundcover_table(
            ground_summary,
            table_rows,
            config.get("groundcover_table_aliases", {}),
        )
    tree_path = output_dir / f"{prefix}_乔木标注累计.csv"
    ground_path = output_dir / f"{prefix}_地被面积累计.csv"
    detail_path = output_dir / f"{prefix}_标注明细.tsv"
    comparison_path = output_dir / f"{prefix}_乔木标注与块计数对照.csv"
    ground_comparison_path = output_dir / f"{prefix}_地被标注与现有表对照.csv"
    manifest_path = output_dir / f"{prefix}_manifest.json"
    write_csv(tree_path, tree_summary, "TREE_COUNT")
    write_csv(ground_path, ground_summary, "GROUNDCOVER_AREA")
    write_detail(detail_path, items)
    with comparison_path.open("w", encoding="utf-8-sig", newline="") as handle:
        fields = ["block_item", "annotation_items", "block_count", "annotation_count", "difference_annotation_minus_block"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(comparisons)
    if table_inventory:
        with ground_comparison_path.open("w", encoding="utf-8-sig", newline="") as handle:
            fields = ["标注项目", "现有表项目", "名称关系", "标注累计面积(m2)", "现有表面积(m2)", "标注减现有表(m2)"]
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            for row in ground_table_comparisons:
                writer.writerow(
                    {
                        "标注项目": row["annotation_item"],
                        "现有表项目": row["table_item"],
                        "名称关系": row["name_relation"],
                        "标注累计面积(m2)": row["annotation_total"],
                        "现有表面积(m2)": row["table_total"],
                        "标注减现有表(m2)": row["difference_annotation_minus_table"],
                    }
                )
    manifest = {
        "schema_version": 1,
        "mode": "read_only_tianzheng_annotation_accumulation",
        "parsed_annotation_count": len(items),
        "primary_cluster_id": primary,
        "cluster_metrics": cluster_metrics,
        "tree_summary": tree_summary,
        "groundcover_summary": ground_summary,
        "tree_block_comparison": comparisons,
        "groundcover_table_rows": table_rows,
        "groundcover_table_comparison": ground_table_comparisons,
        "outputs": {
            "tree_csv": str(tree_path.resolve()),
            "groundcover_csv": str(ground_path.resolve()),
            "detail_tsv": str(detail_path.resolve()),
            "comparison_csv": str(comparison_path.resolve()),
            "groundcover_table_comparison_csv": str(ground_comparison_path.resolve()) if table_inventory else None,
        },
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


PLANT_ROLE_ORDER = {"乔木": 0, "灌木": 1, "地被": 2}
PLANT_ROUNDING = {"ceil": ROUND_CEILING, "half_up": ROUND_HALF_UP}


def positive_measure(value: object) -> Decimal:
    try:
        measure = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError(f"无效种植计量值 {value!r}") from error
    if not measure.is_finite() or measure <= 0:
        raise ValueError(f"种植计量值须为正数 {value!r}")
    return measure


def planting_schedule(sources: list[dict]) -> list[dict]:
    """Group one measured revision of confirmed physical sources, independent of drawing annotations."""
    seen = {}
    groups = defaultdict(list)
    for source in sources:
        object_id, node, role, species = (source[key].strip() for key in ("object_id", "node", "role", "species"))
        spec = source.get("spec", "").strip()
        unit = source["unit"]
        if not all((object_id, node, species)) or role not in PLANT_ROLE_ORDER or unit not in ("株", "㎡"):
            raise ValueError(f"种植计量对象缺少身份、项目或有效单位 {source!r}")
        if role == "乔木" and unit != "株":
            raise ValueError(f"乔木按实际种植实例计株 {object_id}")
        area = None if role == "乔木" else positive_measure(source["net_area_m2"])
        density = source.get("density_plants_m2")
        density = positive_measure(density) if density is not None else None
        basis = source.get("density_source", "").strip()
        rounding = source.get("rounding")
        key = (node, PLANT_ROLE_ORDER[role], role, species, spec, unit)
        measurement = (area, density, basis, rounding)
        if object_id in seen:
            if seen[object_id] != (key, measurement):
                raise ValueError(f"同一工程对象有冲突的计量记录 {object_id}")
            continue
        seen[object_id] = (key, measurement)
        groups[key].append((object_id, *measurement))

    rows = []
    for (node, _, role, species, spec, unit), records in sorted(groups.items()):
        ids, areas, densities, bases, roundings = zip(*records)
        net = None if role == "乔木" else sum(areas)
        quantity = len(ids) if role == "乔木" else net
        status = "已计量"
        if role != "乔木" and unit == "株":
            quantity = None
            if None in densities or not all(bases) or any(mode not in PLANT_ROUNDING for mode in roundings):
                status = "待核密度依据或取整规则"
            elif len(set(densities)) != 1 or len(set(roundings)) != 1:
                status = "待核同项密度或取整规则不一致"
            else:
                quantity = int((net * densities[0]).to_integral_value(rounding=PLANT_ROUNDING[roundings[0]]))
        rows.append({
            "节点": node, "类别": role, "品种": species, "规格": spec,
            "数量": str(quantity) if quantity is not None else None, "单位": unit,
            "净面积（㎡）": str(net) if net is not None else None,
            "密度（株/㎡）": "、".join(sorted({str(d) for d in densities if d is not None})),
            "密度依据": "、".join(sorted(set(filter(None, bases)))),
            "取整": "、".join(sorted({mode for mode in roundings if mode in PLANT_ROUNDING})),
            "计量状态": status, "源对象": "、".join(sorted(ids)),
        })
    return rows


def write_planting_schedule(source_path: Path, output_dir: Path, prefix: str) -> dict:
    source = json.loads(source_path.read_text(encoding="utf-8-sig"), parse_float=Decimal)
    if not source["revision"].strip() or not source["sources"]:
        raise ValueError("种植计量需要同一已核版本及其实际种植对象")
    rows = planting_schedule(source["sources"])
    output_dir.mkdir(parents=True, exist_ok=True)
    table = output_dir / f"{prefix}_苗木计量.csv"
    with table.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return {"mode": "physical_planting_sources", "revision": source["revision"], "table": str(table.resolve()), "rows": rows}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--text-inventory", type=Path)
    parser.add_argument("--leader-inventory", type=Path)
    parser.add_argument("--plant-detail", type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--table-inventory", type=Path)
    parser.add_argument("--prefix", default="annotation_count")
    parser.add_argument("--planting-sources", type=Path, help="同一DWG修订版的已核种植区及实种乔木对象")
    args = parser.parse_args()
    legacy_options = (args.text_inventory, args.leader_inventory, args.plant_detail, args.config)
    if args.planting_sources:
        if any(legacy_options) or args.table_inventory:
            parser.error("--planting-sources cannot be combined with annotation inventory options")
        result = write_planting_schedule(args.planting_sources, args.output_dir, args.prefix)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if not all(legacy_options):
        parser.error("annotation audit requires --text-inventory, --leader-inventory, --plant-detail and --config")
    manifest = run(
        args.text_inventory,
        args.leader_inventory,
        args.plant_detail,
        args.config,
        args.output_dir,
        args.prefix,
        args.table_inventory,
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
