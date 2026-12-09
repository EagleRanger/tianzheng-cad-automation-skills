"""Compare two plaza tips to assigned CAD curbs and a confirmed path to grass islands.

Read-only. Coordinates share one metric plane. Each curve has 'vertices' of
{x,y,bulge} and optional 'closed'. Each island has 'outer' and optional 'holes'
(lists of closed-ring vertices). The source reviewer supplies object roles.
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from fit_source_edges import dense
from road_endpoint_contacts import closest


def check_case(case):
    origin = np.array([case["plaza"][0]["x"], case["plaza"][0]["y"]], dtype=float)
    sag = float(case["sampling_sag_m"])
    if not math.isfinite(sag) or sag <= 0:
        raise ValueError("sampling_sag_m must be positive")

    def vertices(raw, closed=False):
        points = [(p["x"] - origin[0], p["y"] - origin[1], p["bulge"]) for p in raw]
        if closed and points[-1][:2] != points[0][:2]:
            points.append((*points[0][:2], 0.0))
        return points

    def ring(raw):
        path = dense(vertices(raw, closed=True), sag=sag)
        path[-1] = path[0]
        return path

    tips = vertices(case["plaza"])
    contacts = {}
    for end, point in (("start", tips[0]), ("end", tips[-1])):
        target = case["targets"][end]
        projection, segment = closest(vertices(target["vertices"], target["closed"]), point[:2])
        contacts[end] = {"target": target["id"], "segment": segment,
                         "gap_m": math.dist(point[:2], projection),
                         "nearest_xy": (projection + origin).tolist()}

    center = LineString(dense(vertices(case["confirmed_link"]), sag=sag))
    islands = []
    for item in case["islands"]:
        polygon = Polygon(ring(item["outer"]), [ring(h) for h in item.get("holes", [])])
        if not polygon.is_valid:
            raise ValueError(f"Invalid island ring: {item['id']}")
        islands.append(polygon)
    # A shared boundary is not a crossing. Work only in the reliable interior;
    # both sampled curves may depart from their analytic arcs by up to sag.
    inside = center.intersection(unary_union(islands).buffer(-2 * sag))
    return {"endpoint_contacts": contacts, "source_link_length_m": center.length,
            "link_in_grass_interior_m": inside.length, "sampling_sag_m": sag,
            "inspect": ("check_missing_link_or_stale_island_first" if inside.length > 0
                        else "compare_plaza_tips_with_assigned_curbs")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    print(json.dumps(check_case(json.loads(args.input.read_text(encoding="utf-8-sig"))),
                     ensure_ascii=False, indent=2))
