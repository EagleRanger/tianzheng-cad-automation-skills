"""Cut terrain surfaces in source metres and build an editable verification section."""

import argparse
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
import csv
import hashlib
import json
import math
from pathlib import Path
import sys


ROLES = ("existing", "design")
ROLE_LABELS = {"existing": "现状", "design": "设计"}
XY_TOL = 2e-6
Z_TOL = 1e-6


@dataclass(frozen=True)
class Span:
    start: float
    end: float
    z0: float
    z1: float
    method: str

    def at(self, station):
        fraction = (station - self.start) / (self.end - self.start)
        return self.z0 + fraction * (self.z1 - self.z0)


def coordinates(values, size):
    if not isinstance(values, (tuple, list)) or len(values) != size:
        raise ValueError(f"Expected {size} coordinates, got {values!r}.")
    if any(isinstance(value, bool) for value in values):
        raise ValueError("Booleans are not coordinates.")
    result = tuple(float(value) for value in values)
    if not all(map(math.isfinite, result)):
        raise ValueError("Nonfinite coordinate or elevation.")
    return result


def read_input(data):
    if isinstance(data, list):
        return {"existing": data}, {}, [], "XYZ 米制", {}
    if "surfaces" in data:
        if data.get("coordinate_units", "m") != "m":
            raise ValueError("Recognized section input must use metres for coordinates and elevations.")
        roles = {role: data["surfaces"][role] for role in ROLES if data["surfaces"].get(role)}
        contours = data.get("contours", [])
        for item in contours:
            role = item["surface"]
            if role not in ROLES:
                raise ValueError(f"Unknown contour surface {role!r}.")
            roles.setdefault(role, [])
        return roles, data.get("grid", {}), contours, data.get("coordinate_basis", "识别结果原坐标（m）"), data
    if "points" in data:
        pairs = [coordinates(point, 4) for point in data["points"]]
        roles = {"existing": [(x, y, existing) for x, y, existing, _ in pairs],
                 "design": [(x, y, design) for x, y, _, design in pairs]}
        grid = {"rings": [{"role": item["role"], "points": item["points"]} for item in data.get("boundary", [])]}
        return roles, grid, [], data.get("coordinate_basis", "原点对坐标（m）"), data
    raise ValueError("Expected surfaces, a legacy points array, or a single XYZ array.")


class SectionLine:
    def __init__(self, start, end):
        from shapely.geometry import LineString

        self.start = coordinates(start, 2)
        self.end = coordinates(end, 2)
        dx, dy = self.local(self.end)
        self.length = math.hypot(dx, dy)
        if self.length <= XY_TOL:
            raise ValueError("The section needs distinct start and end points.")
        self.direction = (dx / self.length, dy / self.length)
        self.line = LineString([(0.0, 0.0), (dx, dy)])

    def local(self, xy):
        return (xy[0] - self.start[0], xy[1] - self.start[1])

    def world(self, station):
        return tuple(origin + station * unit for origin, unit in zip(self.start, self.direction))

    def station(self, xy):
        return max(0.0, min(self.length, xy[0] * self.direction[0] + xy[1] * self.direction[1]))


def local_domain(section, grid):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    def polygon(points):
        shape = Polygon([section.local(coordinates(point, 2)) for point in points])
        if shape.is_empty or not shape.is_valid or shape.area <= 0:
            raise ValueError("Invalid grid cell or boundary polygon.")
        return shape

    domains = []
    if grid.get("cells"):
        cells = []
        for item in grid["cells"]:
            if item.get("polygon"):
                shape=polygon(item["polygon"])
                for hole in item.get("holes",[]):shape=shape.difference(polygon(hole))
                cells.append(shape)
        if cells:
            domains.append(unary_union(cells))
    rings = grid.get("rings", [])
    if rings:
        exteriors = [polygon(item["points"]) for item in rings if item["role"] == "exterior"]
        holes = [polygon(item["points"]) for item in rings if item["role"] == "hole"]
        if not exteriors or len(exteriors) + len(holes) != len(rings):
            raise ValueError("Provide exterior and hole ring roles with at least one exterior.")
        domains.append(unary_union(exteriors).difference(unary_union(holes)))
    if not domains:
        groups=grid.get("groups",[grid])
        if grid.get("coverage_unresolved") or any(g.get("listed_cells",0)>0 for g in groups):
            raise ValueError("The recognized grid has no verified footprint in this range.")
        return None, None
    domain = domains[0] if len(domains) == 1 else domains[0].intersection(domains[1])
    holes = [Polygon(ring) for part in geometry_parts(domain, "Polygon") for ring in part.interiors]
    return domain, unary_union(holes)


def geometry_parts(geometry, *types):
    if geometry.is_empty:
        return
    if geometry.geom_type in types:
        yield geometry
    elif hasattr(geometry, "geoms"):
        for item in geometry.geoms:
            yield from geometry_parts(item, *types)


def triangle_z(xy, corners, heights):
    (ax, ay), (bx, by), (cx, cy) = corners
    u, v = bx - ax, by - ay
    w, t = cx - ax, cy - ay
    area = u * t - v * w
    dx, dy = xy[0] - ax, xy[1] - ay
    b = (dx * t - dy * w) / area
    c = (u * dy - v * dx) / area
    return heights[0] + b * (heights[1] - heights[0]) + c * (heights[2] - heights[0])


def triangle_matches_domain(face, domain):
    from shapely.geometry import LineString, Point

    included = list(geometry_parts(face.intersection(domain), "Polygon"))
    if len(included) != 1 or included[0].interiors:
        return False
    corners = list(face.exterior.coords)
    for left, right in zip(corners, corners[1:]):
        edge = LineString([left, right])
        if domain.covers(Point(left)) and domain.covers(Point(right)) and not domain.covers(edge):
            return False
    return True


def tin_spans(section, points, domain, holes, *, support=None):
    from shapely.geometry import MultiPoint, Point
    from shapely.ops import triangulate

    values = {}
    for point in points:
        x, y, z = coordinates(point, 3)
        local = section.local((x, y))
        if holes is not None and holes.contains(Point(local)):
            continue
        if local in values and abs(values[local] - z) > Z_TOL:
            raise ValueError(f"Conflicting elevations at the same WCS location {(x, y)}.")
        values.setdefault(local, z)
    cut = section.line if domain is None else section.line.intersection(domain)
    if support is not None:
        # Measure the finite cut itself. Densification must never add observations.
        distances = [] if cut.is_empty else [cut.distance(Point(xy)) for xy in values]
        support.update(unique_samples=len(values),nearest_m=min(distances, default=None),
                       on_cut=sum(d<=XY_TOL for d in distances),
                       within_m={str(radius):sum(d<=radius for d in distances) for radius in (2,5)},
                       faces=[],source_points=0)
        used=set()
    if cut.is_empty:
        return [], []
    aligned = [(section.station(xy), z) for xy, z in values.items() if cut.distance(Point(xy)) <= XY_TOL]
    if len(values) < 3:
        return [], aligned
    tolerated_domain = domain.buffer(XY_TOL) if domain is not None else None
    spans = []
    for face in triangulate(MultiPoint(sorted(values))):
        traces = list(geometry_parts(face.intersection(cut), "LineString"))
        if not traces or (tolerated_domain is not None and not triangle_matches_domain(face, tolerated_domain)):
            continue
        corners = list(face.exterior.coords)[:3]
        heights = [values[point] for point in corners]
        used_span = False
        for trace in traces:
            left, right = sorted((trace.coords[0], trace.coords[-1]), key=section.station)
            start, end = section.station(left), section.station(right)
            if end - start > XY_TOL:
                used_span = True
                spans.append(Span(start, end, triangle_z(left, corners, heights),
                                  triangle_z(right, corners, heights), "TIN内插"))
        if support is not None and used_span:
            used.update(corners)
            support["faces"].append([[*xy,values[xy]] for xy in corners])
    if support is not None:
        support["source_points"]=len(used)
        support["basis"]="local XYZ relative to section start in XY, elevations unchanged"
    return spans, aligned


def contour_controls(section, contours, domain):
    from shapely.geometry import LineString, Point

    anchors, spans, sources = [], [], []
    cut = section.line if domain is None else section.line.intersection(domain)
    for record in contours:
        points = [coordinates(point, 3) for point in record["points_m"]]
        line_hits = []
        if record.get("closed") and len(points) > 2 and points[0] != points[-1]:
            points.append(points[0])
        for (x0, y0, z0), (x1, y1, z1) in zip(points, points[1:]):
            segment = LineString([section.local((x0, y0)), section.local((x1, y1))])
            if segment.length <= XY_TOL:
                continue
            for item in geometry_parts(cut.intersection(segment), "Point", "LineString"):
                ends = [item] if item.geom_type == "Point" else [Point(item.coords[0]), Point(item.coords[-1])]
                hits = sorted((section.station(point.coords[0]),
                               z0 + segment.project(point, normalized=True) * (z1 - z0)) for point in ends)
                line_hits.extend(hits)
                if len(hits) == 2 and hits[1][0] - hits[0][0] > XY_TOL:
                    spans.append(Span(hits[0][0], hits[1][0], hits[0][1], hits[1][1], "识别地形线路径"))
        if line_hits:
            anchors.extend(line_hits)
            source = {key: value for key, value in record.items() if key != "points_m"}
            source["section_hits_m"] = sorted(set(line_hits))
            sources.append(source)
    return anchors, spans, sources


def unique_stations(stations, length):
    positions = [0.0]
    for station in sorted(stations):
        if station - positions[-1] > XY_TOL and length - station > XY_TOL:
            positions.append(station)
    return positions + [length]


def close_height(values, station):
    if max(values) - min(values) > Z_TOL:
        raise ValueError(f"Conflicting terrain controls at station {station:.6f} m: {values}.")
    return values[0]


def section_intervals(section, roles, grid=None, contours=(), step=None, *, support=None):
    if step is not None and (not math.isfinite(step) or step <= XY_TOL):
        raise ValueError("Use a positive, finite station interval.")
    if not roles:
        raise ValueError("The source has no named terrain surface.")
    domain, holes = local_domain(section, grid or {})
    meshes, anchors, aligned, contour_sources = {}, {}, {}, []
    sample_count = math.ceil(section.length / step) if step else 1
    if sample_count > 100000:
        raise ValueError("The station interval requests more than 100,000 samples.")
    native_stations = []
    for role, points in roles.items():
        hits, overlaps, sources = contour_controls(section, [item for item in contours if item["surface"] == role], domain)
        anchors[role] = hits
        contour_sources.extend(sources)
        triangles, aligned[role] = tin_spans(section, points, domain, holes,
            support=None if support is None else support.setdefault(role, {}))
        meshes[role] = sorted(overlaps + triangles, key=lambda span: span.start)
        native_stations.extend(station for span in meshes[role] for station in (span.start, span.end))
        native_stations.extend(station for station, _ in hits)
        native_stations.extend(station for station, _ in aligned[role])
    native = unique_stations(native_stations, section.length)

    # Controls are resolved at native TIN edge crossings before adding optional
    # output stations so a different sampling interval never changes area.
    def group_heights(hits):
        grouped = {}
        for station, z in hits:
            index = bisect_right(native, station + XY_TOL) - 1
            grouped.setdefault(native[index], []).append(z)
        return {station: close_height(values, station) for station, values in grouped.items()}

    contour_heights = {role: group_heights(hits) for role, hits in anchors.items()}
    input_heights = {role: group_heights(hits) for role, hits in aligned.items()}
    station_lookup = {role: group_heights(anchors[role] + aligned[role]) for role in roles}

    spans_by_role = {role: [] for role in roles}
    for role, spans in meshes.items():
        active = []
        pending = iter(spans)
        next_span = next(pending, None)
        for left, right in zip(native, native[1:]):
            mid = (left + right) / 2
            active = [span for span in active if span.end >= mid]
            while next_span is not None and next_span.start <= mid:
                if next_span.end >= mid:
                    active.append(next_span)
                next_span = next(pending, None)
            coverage = [span for span in active if span.method == "识别地形线路径"] or active
            if not coverage:
                continue
            z_values = []
            has_anchor = False
            for station in (left, right):
                z = station_lookup[role].get(station)
                if z is None:
                    z = close_height([span.at(station) for span in coverage], station)
                else:
                    has_anchor = has_anchor or station in contour_heights[role]
                z_values.append(z)
            method = coverage[0].method
            if has_anchor and method == "TIN内插":
                method = "识别地形线路径交点约束TIN内插"
            spans_by_role[role].append(Span(left, right, *z_values, method))

    intervals = []
    ends = {role: [span.end for span in spans] for role, spans in spans_by_role.items()}
    stations = native.copy()
    for index in range(1, sample_count):
        station = index * step
        nearest = bisect_left(native, station)
        if min(station - native[nearest - 1], native[nearest] - station) > XY_TOL:
            stations.append(station)
    stations.sort()
    for left, right in zip(stations, stations[1:]):
        mid = (left + right) / 2
        selected = {}
        for role, spans in spans_by_role.items():
            index = bisect_right(ends[role], mid)
            if index < len(spans) and spans[index].start <= mid:
                selected[role] = spans[index]
        split = [left, right]
        if all(role in selected for role in ROLES):
            d0, d1 = (selected["design"].at(s) - selected["existing"].at(s) for s in split)
            if d0 * d1 < 0 and min(abs(d0), abs(d1)) > 1e-12:
                root = left - d0 * (right - left) / (d1 - d0)
                if left < root < right:
                    split.insert(1, root)
        for a, b in zip(split, split[1:]):
            levels = {role: [span.at(a), span.at(b)] for role, span in selected.items()}
            area = None
            if all(role in levels for role in ROLES):
                area = (sum(levels["design"]) - sum(levels["existing"])) * (b - a) / 2
            intervals.append({"start_m": a, "end_m": b, "levels_m": levels,
                              "methods": {role: span.method for role, span in selected.items()}, "area_m2": area})
    return intervals, contour_heights, input_heights, contour_sources, domain is not None


def calculate_section(start, end, roles, grid=None, contours=(), step=None, *, support=None):
    section = SectionLine(start, end)
    intervals, anchors, input_heights, contour_sources, bounded = section_intervals(section, roles, grid, contours, step, support=support)
    valid = [interval for interval in intervals if interval["area_m2"] is not None]
    has_coverage = any(interval["levels_m"] for interval in intervals)
    if not has_coverage and not any(anchors.values()) and not any(input_heights.values()):
        raise ValueError("No supported terrain interval, source point or contour crossing at the specified section.")
    gaps = {}
    for role in roles:
        gaps[role] = []
        for interval in intervals:
            if role in interval["levels_m"]:
                continue
            start, end = interval["start_m"], interval["end_m"]
            if gaps[role] and gaps[role][-1][1] == start:
                gaps[role][-1][1] = end
            else:
                gaps[role].append([start, end])
    crossings = [right["start_m"] for left, right in zip(intervals, intervals[1:])
                 if left["area_m2"] and right["area_m2"] and left["area_m2"] * right["area_m2"] < 0]
    coverage_status = "point_only"
    if has_coverage:
        coverage_status = "partial" if any(gaps.values()) else "continuous"
    return {"section": section, "intervals": intervals, "contour_anchors_m": anchors,
            "contour_sources": contour_sources,
            "input_control_stations_m": input_heights, "explicit_domain": bounded,
            "coverage_status": coverage_status,
            "fill_cut_crossings_m": crossings,
            "gaps_m": gaps, "common_coverage_m": math.fsum(item["end_m"] - item["start_m"] for item in valid),
            "fill_m2": math.fsum(max(0, item["area_m2"]) for item in valid) if valid else None,
            "cut_m2": math.fsum(max(0, -item["area_m2"]) for item in valid) if valid else None}


def profile_traces(result, role):
    pieces = []
    for interval in result["intervals"]:
        if role not in interval["levels_m"]:
            continue
        z0, z1 = interval["levels_m"][role]
        start, end = interval["start_m"], interval["end_m"]
        if pieces and pieces[-1][-1][0] == start:
            pieces[-1].append((end, z1))
        else:
            pieces.append([(start, z0), (end, z1)])
    return pieces


def legacy_section(a, b, existing, design):
    result = calculate_section(tuple(a), tuple(b), {"existing": [tuple(row) for row in existing],
                                                     "design": [tuple(row) for row in design]})
    if any(result["gaps_m"].values()):
        raise ValueError("The section needs measured coverage on both surfaces.")
    traces = [profile_traces(result, role)[0] for role in ROLES]
    points = [[s, *result["section"].world(s), z, p, p - z] for (s, z), (_, p) in zip(*traces)]
    return points, result["fill_m2"], result["cut_m2"]


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def output_records(path, result):
    section = result["section"]
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["始桩_m", "止桩_m", "始X_m", "始Y_m", "止X_m", "止Y_m", "始现状Z_m", "止现状Z_m",
                         "始设计Z_m", "止设计Z_m", "现状来源", "设计来源", "填面积_m2", "挖面积_m2"])
        for interval in result["intervals"]:
            start, end = interval["start_m"], interval["end_m"]
            levels, methods = interval["levels_m"], interval["methods"]
            area = interval["area_m2"]
            writer.writerow([start, end, *section.world(start), *section.world(end),
                             *levels.get("existing", [None, None]), *levels.get("design", [None, None]),
                             methods.get("existing"), methods.get("design"),
                             max(0, area) if area is not None else None, max(0, -area) if area is not None else None])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="recognized terrain or legacy point-pair JSON")
    parser.add_argument("--start", type=float, nargs=2, required=True, metavar=("X", "Y"))
    parser.add_argument("--end", type=float, nargs=2, required=True, metavar=("X", "Y"))
    parser.add_argument("--step", type=float, help="optional station interval in metres")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--title", default="A–A′ 地形断面")
    parser.add_argument("--layer-profile", type=Path, help="confirmed project section_layers role mapping")
    parser.add_argument("--layer-template", type=Path, help="project layer DXF or exact DWG for a native readback catalog")
    parser.add_argument("--layer-catalog", type=Path, help="verified native layer catalog for the project template DWG")
    parser.add_argument("--python-packages", type=Path, default=Path(__file__).resolve().parents[1]/".tools"/"terrain-python", help="directory with ezdxf, shapely and PyMuPDF")
    args = parser.parse_args(argv)
    if args.python_packages:
        sys.path.insert(0, str(args.python_packages.resolve()))
    from terrain_section_plot import write_plot

    source_path = args.source.resolve()
    data = json.loads(source_path.read_text(encoding="utf-8-sig"))
    roles, grid, contours, coordinate_basis, metadata = read_input(data)
    result = calculate_section(args.start, args.end, roles, grid, contours, args.step)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    drawings = write_plot(args.out_dir, args.title, result, profile_traces,
                          args.layer_profile, args.layer_template, args.layer_catalog)
    csv_path = args.out_dir / "断面分段.csv"
    output_records(csv_path, result)
    record = {key: value for key, value in result.items() if key != "section"}
    source_keys = ("sources", "review", "drawing", "drawing_sha256", "coordinate_units", "world_offset_m", "source_dwg", "source_dwg_sha256")
    record.update({"source": str(source_path), "source_sha256": checksum(source_path),
                   "source_metadata": {key: metadata[key] for key in source_keys if key in metadata},
                   "coordinate_basis": coordinate_basis, "start_m": args.start, "end_m": args.end,
                   "length_m": result["section"].length, "step_m": args.step,
                   "input_vertices": {role: len(points) for role, points in roles.items()},
                   "input_cells": len(grid.get("cells", [])), "input_rings": len(grid.get("rings", [])),
                   "contours": len(contours), "drawing": drawings, "csv_sha256": checksum(csv_path)})
    receipt = args.out_dir / "断面回执.json"
    receipt.write_text(json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"receipt": str(receipt.resolve()), "section_length_m": record["length_m"],
                      "fill_m2": record["fill_m2"], "cut_m2": record["cut_m2"], "gaps_m": record["gaps_m"]},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
