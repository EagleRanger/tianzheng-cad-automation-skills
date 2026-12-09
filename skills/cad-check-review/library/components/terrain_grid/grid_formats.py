"""Read verified Xiangyuan line/label grids and YiDa native indexed grid blocks."""

import math
from collections import defaultdict
from statistics import median


def tags(row, key):
    return [tag["value"] for tag in row.get("xdata", {}).get(key, []) if tag.get("code") != 1001]


def lattice(t, segments):
    if not segments:
        raise ValueError("缺少已识别的格网线")
    start, end = max(segments, key=lambda s: math.dist(*s))
    angle = (math.atan2(end[1] - start[1], end[0] - start[0]) + math.pi / 4) % (math.pi / 2) - math.pi / 4
    ca, sa = math.cos(angle), math.sin(angle)

    def local(p):
        dx, dy = p[0] - start[0], p[1] - start[1]
        return (dx * ca + dy * sa, -dx * sa + dy * ca)

    ticks = [[], []]
    for a, b in segments:
        p, q = local(a), local(b)
        if math.dist(p, q) <= t.xy_tol:
            continue
        if abs(p[0] - q[0]) <= t.xy_tol:
            ticks[0].append((p[0] + q[0]) / 2)
        elif abs(p[1] - q[1]) <= t.xy_tol:
            ticks[1].append((p[1] + q[1]) / 2)
        else:
            raise ValueError("格网线不属于同一正交方向组")
    spacing = []
    low = []
    for axis, values in enumerate(ticks):
        ordered = []
        for v in sorted(values):
            if not ordered or v - ordered[-1] > t.xy_tol:
                ordered.append(v)
        if len(ordered) < 2:
            raise ValueError("可证格网线不足")
        steps = [b - a for a, b in zip(ordered, ordered[1:])]
        step = min(steps)
        if "spacing_m" in t.cfg:
            step = float(t.cfg["spacing_m"][axis])
        if step <= 0 or any(abs(v - round(v / step) * step) > t.xy_tol * 2 for v in steps):
            raise ValueError("多个格距或网格原点不一致")
        spacing.append(step)
        low.append(ordered[0])

    def fractional(p):
        u, v = local(p)
        return ((u - low[0]) / spacing[0], (v - low[1]) / spacing[1])

    def world(i, j):
        u, v = low[0] + i * spacing[0], low[1] + j * spacing[1]
        return (start[0] + u * ca - v * sa, start[1] + u * sa + v * ca)

    return (
        fractional,
        world,
        {"origin_m": world(0, 0), "spacing_m": spacing, "rotation_degrees": math.degrees(angle)},
    )


def xiangyuan(t, rows):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    from recognize_terrain import numeric

    lines = [r for r in rows if r["role"] == "grid_line"]
    fractional, world, grid = lattice(
        t, [(t.xy(a), t.xy(b)) for r in lines for a, b in zip(r["points"], r["points"][1:])]
    )
    grid["format"] = "xiangyuan"
    labels = defaultdict(dict)
    measures = defaultdict(dict)
    ids = {}
    roles = ("existing_grid_label", "design_grid_label", "grid_difference")
    phases = defaultdict(list)
    for r in rows:
        name = r["role"]
        if name not in (*roles, "cell_id", "cell_quantity"):
            continue
        p = r.get("align_xy") if r.get("has_explicit_alignment") else r.get("xy")
        val = numeric(r.get("text"))
        if val is None or p is None:
            t.issue(r, "格网注值或对齐点无效")
            continue
        u, v = fractional(t.xy(p))
        if name in roles:
            i, j = round(u), round(v)
            phases[name].append((u - i, v - j, (i, j), val, r))
        else:
            ij = (math.floor(u), math.floor(v))
            if name == "cell_id":
                if val != int(val) or ij in ids:
                    raise ValueError("格号或格号对应位置不唯一")
                ids[ij] = (int(val), r)
            else:
                area = tags(r, "TuFang")
                sign = (
                    "fill"
                    if r["text"].lstrip().startswith("+")
                    else "cut"
                    if r["text"].lstrip().startswith("-")
                    else None
                )
                if len(area) == 1 and sign:
                    if sign in measures[ij]:
                        raise ValueError("格内同类带面积方量重复")
                    measures[ij][sign] = abs(float(area[0]))
    for name, group in phases.items():
        offsets = [median(x[0] for x in group), median(x[1] for x in group)]
        for u, v, ij, val, r in group:
            if (
                max(abs((a - b) * step) for a, b, step in zip((u, v), offsets, grid["spacing_m"]))
                > t.xy_tol * 2
            ):
                t.issue(r, "同类格点文字偏位与原网不符")
                continue
            if ij in labels[name]:
                raise ValueError("同类格点有重复标注")
            labels[name][ij] = (val, r)
    if len(set(v[0] for v in ids.values())) != len(ids):
        raise ValueError("格号重复")
    area_tol = float(t.cfg.get("area_tolerance_m2", 0.0011))
    if not math.isfinite(area_tol) or area_tol <= 0:
        raise ValueError("有效面积容差无效")
    paths = [r for r in rows if r["role"] in ("area_boundary", "area_hole")]
    clip = None
    for role in ("area_boundary", "area_hole"):
        for path in paths:
            if path["role"] != role:
                continue
            if not path.get("closed"):
                raise ValueError("计量边界未闭合")
            geometry = (
                path.get("vertices") if t.cfg.get("clip_geometry") == "vertex_chords" else path.get("points")
            )
            poly = Polygon([t.xy(v) for v in geometry])
            if not poly.is_valid or poly.area <= 0:
                raise ValueError("计量边界无效")
            if role == "area_boundary":
                clip = poly if clip is None else clip.union(poly)
            elif clip is None or not clip.covers(poly):
                raise ValueError("岛孔未被有效外环包含")
            else:
                clip = clip.difference(poly)
    cells = []
    verified_ids = set()
    full_area = math.prod(grid["spacing_m"])
    expected = set()
    for (i, j), (number, r) in ids.items():
        keys = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
        expected.update(keys)
        quantities = measures.get((i, j), {})
        if set(quantities) != {"fill", "cut"}:
            t.issue(r, "缺逐格有效面积")
            continue
        area = sum(quantities.values())
        square = Polygon([world(*k) for k in keys])
        shape = square if clip is None else square.intersection(clip)
        if shape.is_empty or abs(shape.area - area) > max(area_tol, full_area * 1e-7):
            t.issue(r, "裁边格需按真实边界及岛孔核定有效多边形")
            continue
        parts = (
            [shape] if shape.geom_type == "Polygon" else [g for g in shape.geoms if g.geom_type == "Polygon"]
        )
        for part in parts:
            cells.append(
                {
                    "id": number,
                    "polygon": list(part.exterior.coords)[:-1],
                    "holes": [list(h.coords)[:-1] for h in part.interiors],
                    "source": r["instance_id"],
                }
            )
        if parts:
            verified_ids.add(number)
    nodes = []
    for key in sorted(expected | set().union(*(set(labels[n]) for n in roles))):
        quartet = [labels[r].get(key) for r in roles]
        if key not in expected or not all(quartet):
            for item in filter(None, quartet):
                t.issue(item[1], "角点缺格号覆盖或三类标高未齐")
            continue
        (e, er), (d, dr), (delta, rr) = quartet
        if abs(d - e - delta) > float(t.cfg.get("display_z_tolerance_m", 0.0150001)):
            t.issue(rr, "角点设计减现状与独立差值矛盾")
            continue
        node = world(*key)
        nodes.append(
            {
                "ij": key,
                "xy_m": node,
                "existing_m": e,
                "design_m": d,
                "difference_m": delta,
                "sources": [er["instance_id"], dr["instance_id"], rr["instance_id"]],
            }
        )
        for side, z, row in [("existing", e, er), ("design", d, dr)]:
            t.add(side, node, z, row, "grid_phase_and_height_difference")
    grid.update(
        cells=cells,
        nodes=nodes,
        rings=rings_from(unary_union([Polygon(c["polygon"], c.get("holes", [])) for c in cells])),
        listed_cells=len(ids),
        complete_footprints=len(verified_ids) == len(ids) and bool(cells),
    )
    return grid


def rings_from(shape):
    if shape.is_empty:
        return []
    polys = [shape] if shape.geom_type == "Polygon" else [g for g in shape.geoms if g.geom_type == "Polygon"]
    return [
        {"role": role, "polygon_id": i, "points": list(ring.coords)[:-1]}
        for i, polygon in enumerate(polys)
        for role, ring in [("exterior", polygon.exterior), *(("hole", r) for r in polygon.interiors)]
    ]


def yida(t, root, children):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    from recognize_terrain import numeric

    def direct(row):
        return children.get(tuple(row.get("block_path", [])) + (row["handle"],), [])

    members = direct(root)
    pts = {}
    cells = []
    gridlines = []
    rings = []
    nodes = []
    for r in members:
        kind = str(next(iter(tags(r, "SFEntityType")), ""))
        if r["type"] == "polyline":
            coords = [t.xy(p) for p in r["points"]]
            if r.get("closed") and kind in ("2036", "2037"):
                if len(coords) >= 3:
                    rings.append(Polygon(coords))
            elif not r.get("closed") and kind in ("2034", "2035"):
                gridlines.extend(zip(coords, coords[1:]))
        if kind in ("2034", "2035"):
            r["role"] = "grid_line"
        elif kind == "2036":
            r["role"] = "area_boundary"
        elif kind == "2037":
            r["role"] = "area_hole"
        elif kind == "2014":
            r["role"] = "cut_fill_zero_line"
        if kind != "2010":
            continue
        subs = direct(r)
        anchors = [row for row in subs if row["type"] == "point"]
        values = defaultdict(list)
        for row in subs:
            if row["type"] == "mtext":
                payload = str(next(iter(tags(row, "SFEntityType")), ""))
                slot = {"2008": 1, "2007": 2, "2009": 3}.get(payload)
                if slot is not None:
                    values[slot].append((numeric(row.get("text")), row))
        indices = tags(r, "SFEntityValue")
        if (
            len(anchors) != 1
            or not indices
            or any(len(values[c]) != 1 or values[c][0][0] is None for c in (1, 2, 3))
        ):
            t.issue(r, "易达格点载荷未证实")
            continue
        (e, er), (d, dr), (delta, rr) = [values[c][0] for c in (1, 2, 3)]
        if abs(d - e - delta) > float(t.cfg.get("display_z_tolerance_m", 0.0150001)):
            t.issue(rr, "易达格点高差矛盾")
            continue
        xy = t.xy(anchors[0]["xy"])
        if math.dist(xy, t.xy(r["xy"])) > t.xy_tol:
            t.issue(r, "格点原生POINT与组基点不一致")
            continue
        if indices[0] in pts:
            raise ValueError("场区内易达节点索引重复")
        pts[indices[0]] = xy
        er["role"], dr["role"], rr["role"] = "existing_grid_label", "design_grid_label", "grid_difference"
        nodes.append(
            {
                "index": indices[0],
                "xy_m": xy,
                "existing_m": e,
                "design_m": d,
                "difference_m": delta,
                "sources": [er["instance_id"], dr["instance_id"], rr["instance_id"]],
            }
        )
        t.add("existing", xy, e, er, "yida_2010_point")
        t.add("design", xy, d, dr, "yida_2010_point")
    expected = 0
    for r in members:
        if str(next(iter(tags(r, "SFEntityType")), "")) != "2029":
            continue
        expected += 1
        r["role"] = "cell_quantity"
        idx = tags(r, "2031")
        count = tags(r, "2030")
        rc = tags(r, "2033")
        if len(rc) != 2 or count != [len(idx)] or len(idx) < 3 or not all(k in pts for k in idx):
            t.issue(r, "方量块节点索引不完整")
            continue
        coords = [pts[k] for k in idx]
        polygon = Polygon(coords)
        if not polygon.is_valid or polygon.area <= 0:
            t.issue(r, "无效裁边多边形")
            continue
        cells.append({"id": rc, "polygon": coords, "source": r["instance_id"]})
    _, _, grid = lattice(t, gridlines)
    values = tags(root, "SFEntityValue")
    mat = root.get("block_transform")
    if values and mat:
        # A definition's units and an enclosing reference's scale may differ.
        scale = [math.hypot(mat[i], mat[4 + i]) for i in (0, 1)]
        nominal = [float(values[0]) * s / t.units for s in scale]
        if not all(abs(a - b) <= t.xy_tol * 2 for a, b in zip(sorted(nominal), sorted(grid["spacing_m"]))):
            raise ValueError("易达XDATA格距与WCS实测不符")
    coverage = unary_union([Polygon(c["polygon"], c.get("holes", [])) for c in cells])
    # Closed paths inside the grid block describe its perimeter and exclusion islands.
    if rings:
        area = rings[0]
        for ring in rings[1:]:
            area = area.symmetric_difference(ring)
        coverage = coverage.intersection(area)
        # Remove excluded islands from individual footprints as well as the site mask.
        if any(Polygon(c["polygon"]).difference(area).area > t.xy_tol**2 for c in cells):
            trimmed = []
            for c in cells:
                valid = Polygon(c["polygon"]).intersection(area)
                parts = (
                    [valid]
                    if valid.geom_type == "Polygon"
                    else [g for g in getattr(valid, "geoms", []) if g.geom_type == "Polygon"]
                )
                trimmed.extend(
                    {
                        **c,
                        "polygon": list(part.exterior.coords)[:-1],
                        "holes": [list(h.coords)[:-1] for h in part.interiors],
                    }
                    for part in parts
                    if part.area > 0
                )
            cells = trimmed
    grid.update(
        nodes=nodes,
        format="yida",
        source=root["instance_id"],
        grid_pick_m=t.xy(root["xy"]),
        cells=cells,
        rings=rings_from(coverage),
        listed_cells=expected,
        complete_footprints=len(cells) == expected and bool(cells),
    )
    return grid


def read_grids(t):
    children = defaultdict(list)
    groups = defaultdict(list)
    grids = []
    for row in t.rows:
        path = tuple(row.get("block_path", []))
        children[path].append(row)
        if row["role"] in (
            "grid_line",
            "cell_id",
            "grid_difference",
            "existing_grid_label",
            "design_grid_label",
            "cell_quantity",
            "area_boundary",
            "area_hole",
        ):
            groups[path].append(row)
    jobs = [
        (next(r for r in rows if r["role"] == "grid_line"), xiangyuan, rows)
        for rows in groups.values()
        if any(r["role"] == "grid_line" for r in rows)
    ]
    jobs += [(r, yida, r) for r in t.rows if r["role"] == "yida_grid"]
    for root, method, arg in jobs:
        if t.cfg.get("grid_roots") is not None and root["instance_id"] not in t.cfg["grid_roots"]:
            continue
        before = {k: {xy: len(v) for xy, v in b.items()} for k, b in t.samples.items()}
        try:
            grid = method(t, arg, children) if method == yida else method(t, arg)
            if t.window is not None:
                from shapely.geometry import Polygon
                from shapely.ops import unary_union

                retained = []
                for cell in grid["cells"]:
                    intersection = Polygon(cell["polygon"], cell.get("holes", [])).intersection(t.window)
                    parts = (
                        [intersection]
                        if intersection.geom_type == "Polygon"
                        else list(getattr(intersection, "geoms", []))
                    )
                    for part in parts:
                        if part.geom_type == "Polygon" and part.area > 0:
                            retained.append(
                                {
                                    **cell,
                                    "polygon": list(part.exterior.coords)[:-1],
                                    "holes": [list(h.coords)[:-1] for h in part.interiors],
                                }
                            )
                grid["cells"] = retained
                grid["rings"] = rings_from(
                    unary_union([Polygon(c["polygon"], c.get("holes", [])) for c in retained])
                )
                x0, y0, x1, y1 = t.window.bounds
                grid["nodes"] = [
                    n for n in grid["nodes"] if x0 <= n["xy_m"][0] <= x1 and y0 <= n["xy_m"][1] <= y1
                ]
            grids.append(grid)
        except (ValueError, KeyError, TypeError, IndexError) as err:
            for side, b in t.samples.items():
                for xy in list(b):
                    del b[xy][before[side].get(xy, 0) :]
                    if not b[xy]:
                        del b[xy]
            t.issue(root, str(err))
    if len(grids) == 1:
        return grids[0]
    # Each area retains its own grid alignment; consumer uses the cells' WCS coverage.
    return {
        "groups": grids,
        "coverage_unresolved": bool(jobs and not grids),
        "cells": [c for grid in grids for c in grid["cells"]],
        "rings": [r for grid in grids for r in grid["rings"]],
        "complete_footprints": bool(grids) and all(g["complete_footprints"] for g in grids),
    }
