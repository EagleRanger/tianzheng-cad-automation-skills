"""Identify engineering surfaces by object role, retaining native source identities."""

from collections import defaultdict
import argparse
import json
import math
import re
from pathlib import Path

from grid_formats import read_grids, tags

SURFACES = ("existing", "design")
TF = {
    "TF-网格线": "grid_line",
    "TF-方格编号": "cell_id",
    "TF-标高差值": "grid_difference",
    "TF-现状标高": "existing_grid_label",
    "TF-设计标高": "design_grid_label",
    "TF-土方量": "cell_quantity",
    "TF-统计表": "statistics",
}
NUMBER = re.compile(r"^(?:[HhZz]\s*=\s*|标高\s*[：:]?\s*)?([+−-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(?:[mM米])?$")
CURVES = {"polyline", "line", "arc", "spline", "polyline3d"}
TEXT = {"text", "mtext"}


def numeric(value):
    if isinstance(value, bool):
        return None
    literal=str(value).strip()
    unsigned=re.fullmatch(r"(?:%%[pP]|±)(0+(?:[.]0+)?)",literal)
    if unsigned:
        return 0.0
    m = NUMBER.fullmatch(literal)
    if m:
        n = float(m[1].replace("−", "-"))
        return n if math.isfinite(n) else None
    return None


def identity(row):
    return row.get("instance_id") or "/".join([*row.get("block_path", []), row["handle"]])


def match(row, rule):
    allowed = {"layer", "type", "raw_type", "block_name", "instance_id", "handle"}
    if not rule or set(rule) - allowed:
        raise ValueError("Unsupported or empty source selector")
    return all(str(row.get(k, "")).casefold() == str(v).casefold() for k, v in rule.items())


def role(row, cfg):
    hits = {r["role"] for r in cfg.get("rules", []) if match(row, r["match"])}
    if len(hits) > 1:
        return "ambiguous_role"
    if hits:
        return hits.pop()
    ty, layer = row["type"], row["layer"]
    native_layer = re.sub(r"^(?:\$\d+\$)+", "", layer)
    if ty == "insert" and native_layer in ("高程点", "GCD") and any(k.upper() == "HEIGHT" for k in row.get("attributes", {})):
        return "existing_spot"
    if ty == "tianzheng_elevation":
        return (
            "design_spot"
            if cfg.get("drawing_context") == "plan"
            and (not row.get("block_path") or row.get("root_handle") in cfg.get("plan_block_roots", []))
            else "unknown_elevation_context"
        )
    if (
        ty == "polyline"
        and layer == "DGX"
        and any(str(v) in ("201101", "201102") for v in tags(row, "SOUTH"))
    ):
        return "existing_contour"
    if (
        ty == "insert"
        and native_layer in ("YD-原始标高", "YD-设计标高")
        and "标高" in row.get("attributes", {})
    ):
        return "existing_spot" if native_layer == "YD-原始标高" else "design_spot"
    if layer in TF and (
        (ty in TEXT and TF[layer] != "grid_line") or (ty in CURVES and TF[layer] == "grid_line")
    ):
        return TF[layer]
    if ty == "insert" and str(next(iter(tags(row, "SFEntityType")), "")) == "2038":
        return "yida_grid"
    return None


class Terrain:
    def __init__(self, inventory, cfg):
        self.cfg = cfg
        self.units = float(cfg.get("units_per_metre") or inventory.get("units_per_metre") or 0)
        if self.units <= 0 or not math.isfinite(self.units):
            raise ValueError("Provide verified XY units_per_metre for this drawing")
        if (
            cfg.get("units_per_metre")
            and inventory.get("units_per_metre") not in (None, self.units)
            and not cfg.get("units_basis")
        ):
            raise ValueError("Conflicting drawing units require the project's unit basis")
        self.zunits = float(
            cfg.get("geometry_z_units_per_metre") or inventory.get("z_units_per_metre") or self.units
        )
        self.xy_tol = float(cfg.get("xy_tolerance_m", 1e-5))
        self.z_tol = float(cfg.get("z_tolerance_m", 1e-4))
        if not all(math.isfinite(x) and x > 0 for x in (self.xy_tol, self.z_tol, self.zunits)):
            raise ValueError("Unit factors and tolerances must be finite and positive")
        self.window = None
        if cfg.get("terrain_window_m") is not None:
            from shapely.geometry import box

            bounds = cfg["terrain_window_m"]
            if (
                len(bounds) != 4
                or not all(math.isfinite(n) for n in bounds)
                or bounds[0] >= bounds[2]
                or bounds[1] >= bounds[3]
            ):
                raise ValueError("Invalid terrain_window_m")
            self.window = box(*bounds)
        self.origin = cfg.get("world_offset_m", [0, 0])
        if len(self.origin) != 2 or not all(math.isfinite(float(v)) for v in self.origin):
            raise ValueError("Invalid world_offset_m")
        self.rows = []
        self.review = []
        self.source = []
        self.contours = []
        self.plan = []
        self.samples = {surface: defaultdict(list) for surface in SURFACES}
        self.index = {}
        raw = inventory["entities"]
        for row in raw:
            if row.get("space", row.get("layout", "Model")) not in (None, "Model", "ModelSpace", "模型"):
                continue
            r = dict(row)
            r["instance_id"] = identity(r)
            if r["instance_id"] in self.index:
                raise ValueError("Duplicate instance_id " + r["instance_id"])
            self.index[r["instance_id"]] = r
            self.rows.append(r)
        selected = cfg.get("grid_roots")
        if selected:
            parents = {tuple(self.index[k].get("block_path", [])) for k in selected if k in self.index}
            if len([k for k in selected if k in self.index]) != len(selected):
                raise ValueError("请求的网格根未全部找到")
            if len(parents) == 1 and () not in parents:
                parent = next(iter(parents))
                self.rows = [r for r in self.rows if tuple(r.get("block_path", []))[: len(parent)] == parent]

    def xy(self, point):
        x, y = (float(v) / self.units + float(offset) for v, offset in zip(point[:2], self.origin))
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError("Invalid XY")
        return (x, y)

    def issue(self, row, why):
        self.review.append({"source": row["instance_id"], "layer": row["layer"], "reason": why})

    def add(self, surface, xy, z, row, basis):
        if z is None or not math.isfinite(z):
            self.issue(row, "缺有效高程")
            return
        if self.window is not None:
            x0, y0, x1, y1 = self.window.bounds
            if not (x0 <= xy[0] <= x1 and y0 <= xy[1] <= y1):
                return
        family = (
            "grid"
            if basis in ("grid_phase_and_height_difference", "yida_2010_point")
            else "contour"
            if basis in ("labelled_contour", "native_contour_z")
            else "spot"
        )
        selected = self.cfg.get("surface_inputs", {}).get(surface)
        if selected is not None and family not in selected:
            return
        self.samples[surface][xy].append((z, row, basis))

    def classify(self):
        for r in self.rows:
            r["role"] = role(r, self.cfg)
            kind = r["role"]
            if kind in ("ambiguous_role", "unknown_elevation_context"):
                self.issue(r, kind)
            elif kind in ("existing_spot", "design_spot", "existing_spot_z", "design_spot_z"):
                self.spot(r, kind.split("_")[0])

    def spot(self, r, surface):
        ty = r["type"]
        if ty == "tianzheng_elevation":
            if r.get("paired_elevation") or r.get("elevation_unit", "m") != "m":
                self.issue(r, "多值天正标高或高程单位未证实")
                return
            pt = r.get("anchor") or r.get("xy")
            val = numeric(r.get("elevation"))
            if not pt or not r.get("anchor_kind") or val is None:
                self.issue(r, "天正原生测点或工程标高未证实")
                return
            basis = r["anchor_kind"]
        elif ty == "insert" and r["role"].endswith("_z"):
            pt = r.get("anchor")
            val = float(pt[2]) / self.zunits if pt and len(pt) > 2 else None
            basis = "verified_survey_block_wcs_z"
        elif ty == "insert":
            props = r.get("attributes", {})
            attr = self.cfg.get("spot_attribute", {}).get(r["layer"])
            keys = [attr.upper()] if attr else ["HEIGHT", "标高"]
            values = {numeric(v) for k, v in props.items() if k.upper() in keys}
            if len(values) != 1 or None in values:
                ambiguous=any(str(v).strip().startswith(("%%P","%%p","±")) for k,v in props.items() if k.upper() in keys)
                self.issue(r,"非零正负号标高需核原始有符号数值" if ambiguous else "测点块高程属性缺失或冲突")
                return
            val = values.pop()
            pt = r.get("xy")
            basis = "block_attribute"
        elif ty == "point":
            pt = r.get("xy")
            z = r.get("geometry_z", r.get("z", r.get("elevation")))
            if z is None and len(r.get("anchor") or []) > 2:
                z = r["anchor"][2]
            val = None if z is None else float(z) / self.zunits
            basis = "survey_point_wcs_z"
        elif ty in TEXT and r.get("anchor_kind") and r.get("anchor"):
            pt = r["anchor"]
            val = numeric(r.get("text"))
            basis = r["anchor_kind"]
        else:
            self.issue(r, "独立数值文字或未识别图例缺真实测点")
            return
        if pt is None or val is None:
            self.issue(r, "缺测点或数值")
            return
        self.add(surface, self.xy(pt), val, r, basis)

    def read_contours(self):
        from shapely.geometry import LineString, Point
        from shapely import STRtree

        lookup = {}
        labels = defaultdict(list)
        for r in self.rows:
            if r["role"] not in ("existing_contour", "design_contour"):
                continue
            if "contour" not in self.cfg.get("surface_inputs", {}).get(r["role"].split("_")[0], ["contour"]):
                continue
            if r["type"] not in CURVES:
                self.issue(r, "等高线类型与几何不符")
                continue
            points = r.get("points") or []
            if len(points) < 2:
                self.issue(r, "等高线缺WCS几何")
                continue
            coords = [self.xy(p) for p in points]
            if r.get("closed") and coords[0] != coords[-1]:
                coords.append(coords[0])
            line = LineString(coords)
            if not line.length:
                self.issue(r, "等高线退化")
                continue
            if self.window is None or self.window.intersects(line):
                lookup[r["instance_id"]] = (r, line)
        ids = list(lookup)
        tree = STRtree([lookup[k][1] for k in ids]) if ids else None
        tol = self.cfg.get("label_tolerance_m")
        for r in self.rows:
            if r["role"] not in ("existing_contour_label", "design_contour_label"):
                continue
            surface = r["role"].split("_")[0]
            value = numeric(r.get("text", r.get("value")))
            if value is None:
                self.issue(r, "等高注记数值未识别")
                continue
            prefix = r.get("block_path", [])

            def local_ref(ref):
                ref = str(ref)
                return "/".join([*prefix, ref]) if "/" not in ref else ref

            hints = []
            ref = self.cfg.get("label_links", {}).get(r["instance_id"], r.get("contour_handle"))
            if ref:
                hints.append({local_ref(ref)})
            for app in self.cfg.get("contour_link_apps", []):
                refs = {
                    local_ref(tag["value"])
                    for tag in r.get("xdata", {}).get(app, [])
                    if tag.get("code") == 1005
                }
                if refs:
                    hints.append(refs)
            gids = set(r.get("group_ids", []))
            if gids:
                group = {
                    k
                    for k, (candidate, _) in lookup.items()
                    if candidate.get("block_path", []) == prefix
                    and gids.intersection(candidate.get("group_ids", []))
                }
                if group:
                    hints.append(group)
            if hints:
                candidates = [
                    k
                    for k in set.intersection(*hints)
                    if k in lookup and lookup[k][0]["role"] == surface + "_contour"
                ]
            elif tol and tree is not None and (r.get("anchor") or r.get("xy")):
                point = Point(self.xy(r.get("anchor") or r["xy"]))
                candidates = [
                    ids[int(i)]
                    for i in tree.query(point, predicate="dwithin", distance=float(tol))
                    if lookup[ids[int(i)]][0]["role"] == surface + "_contour"
                    and lookup[ids[int(i)]][0].get("block_path", []) == prefix
                ]
            else:
                candidates = []
            if len(candidates) == 1:
                labels[candidates[0]].append((value, r["instance_id"]))
            elif (
                candidates
                or self.window is None
                or (r.get("xy") and self.window.covers(Point(self.xy(r["xy"]))))
            ):
                self.issue(r, "等高注记有多个候选线" if candidates else "等高注记未绑定线")
        for key, (r, line) in lookup.items():
            points = r["points"]
            heights = [float(p[2]) / self.zunits for p in points if len(p) > 2]
            if len(heights) not in (0, len(points)):
                self.issue(r, "等高线部分顶点缺Z")
                continue
            if not heights and r.get("elevation") is not None:
                heights = [float(r["elevation"]) / self.zunits]
            if heights and (
                not all(math.isfinite(z) for z in heights) or max(heights) - min(heights) > self.z_tol
            ):
                self.issue(r, "等高线几何Z不恒定")
                continue
            geom = heights[0] if heights else None
            values = [z for z, _ in labels[key]]
            if geom is not None and (
                abs(geom) > self.z_tol or self.cfg.get("zero_contour_is_elevation", False)
            ):
                values.append(geom)
            if not values or max(values) - min(values) > self.z_tol:
                self.issue(r, "等高线缺可证高程" if not values else "等高线注值与同线依据有冲突")
                continue
            z = values[0]
            surf = r["role"].split("_")[0]
            clipped = line if self.window is None else line.intersection(self.window)
            pieces = (
                [clipped]
                if clipped.geom_type == "LineString"
                else [part for part in getattr(clipped, "geoms", []) if part.geom_type == "LineString"]
            )
            for piece in pieces:
                xyz = [[x, y, z] for x, y in piece.coords]
                self.contours.append(
                    {
                        "surface": surf,
                        "source": key,
                        "layer": r["layer"],
                        "points_m": xyz,
                        "labels": [label for _, label in labels[key]],
                        "geometry_basis": r.get(
                            "geometry_basis",
                            "WCS采样路径" if r.get("vertices") and r["vertices"] != points else "WCS原生顶点",
                        ),
                        "sampling_tolerance_m": r.get("sampling_tolerance_m", r.get("chord_tolerance_m")),
                    }
                )
                for x, y, _ in xyz:
                    self.add(surf, (x, y), z, r, "labelled_contour" if labels[key] else "native_contour_z")

    def finish(self, inventory, grid):
        surfaces = {}
        selection = {}
        for surface, buckets in self.samples.items():
            kept = []
            # Merge coincident controls across import formats without conflating independently surveyed surfaces.
            bins = defaultdict(list)
            merged = {}
            grid_bases = {"grid_phase_and_height_difference", "yida_2010_point"}
            has_direct = any(basis not in grid_bases for group in buckets.values() for _, _, basis in group)
            explicit = self.cfg.get("surface_inputs", {}).get(surface)
            direct_only = explicit is None and has_direct
            selection[surface] = (
                explicit if explicit is not None else (["spot", "contour"] if direct_only else ["grid"])
            )
            for xy, group in sorted(buckets.items()):
                if direct_only:
                    group = [r for r in group if r[2] not in grid_bases]
                if not group:
                    continue
                key = tuple(math.floor(c / self.xy_tol) for c in xy)
                near = [
                    p
                    for di in (-1, 0, 1)
                    for dj in (-1, 0, 1)
                    for p in bins[key[0] + di, key[1] + dj]
                    if math.dist(p, xy) <= self.xy_tol
                ]
                if len(near) > 1:
                    for _, r, _ in group:
                        self.issue(r, "位置容差内有多个控制点")
                    continue
                if near:
                    merged[near[0]].extend(group)
                else:
                    bins[key].append(xy)
                    merged[xy] = list(group)
            unusable = set()
            ambiguous = set()
            for xy, values in merged.items():
                if max(v[0] for v in values) - min(v[0] for v in values) > self.z_tol:
                    ambiguous.add(xy)
                    for _, r, basis in values:
                        self.issue(r, "同一平面位置的同面标高冲突")
                        if basis in ("labelled_contour", "native_contour_z"):
                            unusable.add(r["instance_id"])
            for xy, group in merged.items():
                if xy in ambiguous:
                    continue
                values = [v for v in group if v[1]["instance_id"] not in unusable]
                if not values:
                    continue
                z = values[0][0]
                kept.append([*xy, z])
                # Contour geometry and label provenance are already retained once per source curve.
                distinct = [
                    (r, basis)
                    for _, r, basis in values
                    if basis not in ("labelled_contour", "native_contour_z")
                ]
                if distinct:
                    self.source.append(
                        {
                            "surface": surface,
                            "xyz_m": [*xy, z],
                            "evidence": [
                                {"source": r["instance_id"], "layer": r["layer"], "basis": basis}
                                for r, basis in distinct
                            ],
                        }
                    )
            surfaces[surface] = kept
        issues = {i["source"] for i in self.review}
        accepted = {e["source"] for entry in self.source for e in entry["evidence"]}
        for contour in self.contours:
            accepted.add(contour["source"])
            accepted.update(contour["labels"])
        for r in self.rows:
            if not r["role"] or r["instance_id"] in issues:
                continue
            if (
                r["role"].endswith(("_spot", "_spot_z", "_contour", "_contour_label"))
                and r["instance_id"] not in accepted
            ):
                continue
            if self.window is not None:
                from shapely.geometry import Point, LineString

                points = r.get("points", [])
                point = r.get("anchor") or r.get("xy")
                if len(points) >= 2:
                    shape = LineString([self.xy(p) for p in points])
                elif point:
                    shape = Point(self.xy(point))
                else:
                    continue
                if not self.window.intersects(shape):
                    continue
            tgt = self.cfg.get("target_layers", {}).get(r["role"])
            if not tgt and r["type"] == "tianzheng_elevation" and r["role"] == "design_spot":
                tgt = self.cfg.get("plan_elevation_default_layer", "DIM_ELEV")
            if tgt and r["layer"] != tgt:
                self.plan.append(
                    {
                        "source": r["instance_id"],
                        "handle": r["handle"],
                        "role": r["role"],
                        "source_layer": r["layer"],
                        "target_layer": tgt,
                        "top_level": not r.get("block_path"),
                    }
                )
        src = inventory.get("source", {})
        src = src if isinstance(src, dict) else {"drawing": src}
        unresolved = defaultdict(int)
        for r in self.rows:
            if r["role"] is None:
                unresolved[r["layer"]] += 1
        valid_contours = [c for c in self.contours if c["source"] not in issues]
        return {
            "schema_version": 1,
            "drawing": inventory.get("drawing", src.get("drawing")),
            "drawing_sha256": inventory.get(
                "drawing_sha256", inventory.get("source_sha256", src.get("source_sha256"))
            ),
            "unit_basis": self.cfg.get("units_basis", inventory.get("units_basis")),
            "geometry_z_units_per_metre": self.zunits,
            "terrain_window_m": self.cfg.get("terrain_window_m"),
            "coordinate_units": "m",
            "world_offset_m": self.origin,
            "surface_inputs": selection,
            "surfaces": surfaces,
            "grid": grid,
            "native_issues": inventory.get("native_receipt", {}).get("issues", []),
            "contours": valid_contours,
            "unclassified_layer_counts": dict(sorted(unresolved.items())),
            "sources": self.source,
            "review": self.review,
            "layer_plan": self.plan,
        }


def recognize(inventory, profile):
    src = inventory.get("source", {})
    sha = (
        inventory.get("drawing_sha256")
        or inventory.get("source_sha256")
        or (src.get("source_sha256") if isinstance(src, dict) else None)
    )
    if profile.get("drawing_sha256") and profile["drawing_sha256"] != sha:
        raise ValueError("图元映射与来源图版本不一致")
    if profile.get("label_tolerance_m") is not None and not (
        math.isfinite(float(profile["label_tolerance_m"])) and float(profile["label_tolerance_m"]) > 0
    ):
        raise ValueError("Specify a positive finite label association distance in metres")
    allowed = set(TF.values()) | {
        "existing_spot",
        "design_spot",
        "existing_spot_z",
        "design_spot_z",
        "existing_contour",
        "design_contour",
        "existing_contour_label",
        "design_contour_label",
        "yida_grid",
        "area_boundary",
        "area_hole",
        "ignore",
    }
    for rule in profile.get("rules", []):
        if rule["role"] not in allowed:
            raise ValueError("Unknown source role " + str(rule["role"]))
        if ("handle" in rule["match"] or "instance_id" in rule["match"]) and not profile.get(
            "drawing_sha256"
        ):
            raise ValueError("Object-based rules need the source DWG revision")
    if (
        profile.get("label_links") or profile.get("grid_roots") or profile.get("plan_block_roots")
    ) and not profile.get("drawing_sha256"):
        raise ValueError("Object-based contour links need the source DWG revision")
    for side, kinds in profile.get("surface_inputs", {}).items():
        if side not in SURFACES or set(kinds) - {"spot", "contour", "grid"}:
            raise ValueError("Unknown surface sources")
    t = Terrain(inventory, profile)
    t.classify()
    t.read_contours()
    grid = read_grids(t)
    return t.finish(inventory, grid)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inventory", type=Path)
    ap.add_argument("--profile", type=Path)
    ap.add_argument("--output", type=Path, required=True)
    a = ap.parse_args()
    data = json.loads(a.inventory.read_text("utf-8-sig"))
    profile = json.loads(a.profile.read_text("utf-8-sig")) if a.profile else {}
    result = recognize(data, profile)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    tmp = a.output.with_suffix(".tmp." + str(__import__("uuid").uuid4()) + ".json")
    tmp.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), "utf8")
    tmp.replace(a.output)
    print(
        json.dumps(
            {
                "existing": len(result["surfaces"]["existing"]),
                "design": len(result["surfaces"]["design"]),
                "cells": len(result["grid"]["cells"]),
                "review": len(result["review"]),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
