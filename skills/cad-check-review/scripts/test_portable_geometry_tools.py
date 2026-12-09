"""Offline portable method fixtures. Synthetic input only, no CAD or project file."""
import json
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image

from cad_review_tiles import render
from diagnose_polyline_joins import check_formula, run
from fit_fewer_tangent_arcs import reduce_run
from fit_source_edges import end_angles, fit_run, geometry, wrap
from native_curve_parts import lengths, slice_curve, station
from plan_trace_geometry import self_test as trace_self_test
from road_endpoint_contacts import (
    audit_center_arc_lineage,
    center_contact,
    classify_shared_source_width_step,
    merge_tangent_segment,
    same_primitive_contact,
    select_approach_edge,
)
from round_native_road_joins import fillet
from source_edge_shape_review import self_test as source_shape_self_test
from specified_radius_fillet import exact_fillet


def point(x, y, bulge=0):
    return {"x": x, "y": y, "bulge": bulge}


class PortableGeometryTests(unittest.TestCase):
    def test_existing_formula_regressions(self):
        trace_self_test()
        source_shape_self_test()
        check_formula()

    def test_fitting_line_and_arc_without_flattening(self):
        xs = np.linspace(0, 10, 201)
        fitted = fit_run(np.column_stack((xs, 0 * xs)), tolerance=0.08)
        self.assertEqual(fitted["mode"], "single_line")
        angles = np.linspace(-0.4, 0.9, 201)
        circle = 5 * np.column_stack((np.cos(angles), np.sin(angles)))
        fitted = fit_run(circle, tolerance=0.10, curve_intent="curved")
        self.assertEqual(fitted["mode"], "single_arc_preserving_source_curvature")
        self.assertAlmostEqual(fitted["vertices"][0]["bulge"], math.tan(1.3 / 4))

    def test_s_curve_uses_portable_biarc(self):
        xs = np.linspace(0, 12, 181)
        points = np.column_stack((xs, 1.0 * np.sin(2 * np.pi * xs / 12)))
        fitted = fit_run(points, tolerance=0.11, anchor_count=16)
        self.assertEqual(fitted["mode"], "candidate_graph_minimum_then_cocircular_merge")
        self.assertLessEqual(fitted["conservative_sampling_bound_m"], 0.11)
        vertices = [(p["x"], p["y"], p["bulge"]) for p in fitted["vertices"]]
        for i in range(1, len(vertices) - 1):
            incoming = end_angles(vertices[i - 1:i + 1])[1]
            outgoing = end_angles(vertices[i:i + 2])[0]
            self.assertLess(abs(wrap(incoming - outgoing)), 1e-6)

    def test_curve_reducer_preserves_endpoint_with_independent_reference(self):
        base = [(2 * math.cos(a), 2 * math.sin(a)) for a in (0, 0.3, 0.6, 0.9)]
        vertices = [point(x, y, math.tan(0.3 / 4)) for x, y in base]
        vertices[-1]["bulge"] = 0.0
        angles = np.linspace(0, 0.9, 151)
        reference = 2 * np.column_stack((np.cos(angles), np.sin(angles)))
        reference[-1] += np.array([0.002, 0])
        reduced = reduce_run(vertices, 3, tolerance=0.10, end_tangent=0.9 + math.pi / 2,
                             reference_points=reference)
        self.assertLessEqual(len(reduced["vertices"]), 3)
        self.assertAlmostEqual(reduced["vertices"][-1]["x"], base[-1][0])
        self.assertAlmostEqual(reduced["vertices"][-1]["y"], base[-1][1])

    def test_station_slice_preserves_original_circle(self):
        original = [(1, 0, math.tan(math.pi / 8)), (0, 1, 0), (0, 2, 0)]
        partial = slice_curve(original, math.pi / 8, 3 * math.pi / 8)
        g = geometry(partial[0][:2], partial[1][:2], partial[0][2])
        np.testing.assert_allclose(g[0], [0, 0], atol=1e-9)
        self.assertAlmostEqual(g[1], 1)
        self.assertAlmostEqual(lengths(partial)[0], math.pi / 4)
        self.assertAlmostEqual(station(original, partial[-1][:2]), 3 * math.pi / 8)

    def test_near_edge_and_same_primitive_contact(self):
        run_vertices = [(0, 0, 0), (4, 0, 0)]
        edge_a = [(3, -1, 0), (3, 1, 0)]
        edge_b = [(4.5, -1, 0), (4.5, 1, 0)]
        approach = select_approach_edge(run_vertices, [{"id": "far", "vertices": edge_b},
                                                      {"id": "near", "vertices": edge_a}])
        self.assertEqual(approach["selected_id"], "near")
        result, _, extra = center_contact(run_vertices, edge_b, edge_a)
        self.assertEqual(tuple(result[-1]), (4.5, 0, 0))
        self.assertIsNone(extra)
        self.assertEqual(len(result), 2)

        arc = [(1, 0, math.tan(math.pi / 16)), (math.sqrt(0.5), math.sqrt(0.5), 0)]
        target = [(0, 0.8, 0), (0, 1.2, 0)]
        extended, info = same_primitive_contact(arc, target)
        self.assertEqual(info["mode"], "extend")
        g = geometry(extended[0][:2], extended[1][:2], extended[0][2])
        np.testing.assert_allclose(g[0], [0, 0], atol=1e-9)
        self.assertAlmostEqual(g[1], 1)

    def test_tangent_connector_and_arc_lineage(self):
        body = [(0, 0, math.tan(math.pi / 8)), (1, 1, -0.44)]
        merged = merge_tangent_segment(body, {"start": [1, 1], "end": [1, 2]})
        self.assertEqual(merged[1][2], 0)
        self.assertLess(abs(wrap(end_angles(merged[:2])[1] - end_angles(merged[1:])[0])), 1e-9)
        self.assertEqual(audit_center_arc_lineage([{"id": "source", "vertices": body}],
                                                 [{"id": "readback", "vertices": merged}])["status"],
                         "ARC_LINEAGE_MATCHED")
        unsupported = [(0, 0, 0.5), (1, 1, 0)]
        self.assertEqual(audit_center_arc_lineage([{"id": "source", "vertices": body}],
                                                 [{"id": "other curve", "vertices": unsupported}])["status"],
                         "UNSOURCED_CENTER_ARCS")

    def test_shared_source_width_step_remains_unedited(self):
        edge_a = [(-4, 0, 0), (0, 0, 0)]
        edge_b = [(0, 0, 0), (4, 0, 0)]
        ca = [(-4, 0.75, 0), (0, 0.75, 0)]
        cb = [(0, 1, 0), (4, 1, 0)]
        result = classify_shared_source_width_step(edge_a, ca, 1.5, edge_b, cb, 2)
        self.assertEqual(result["classification"], "expected_half_width_step")
        self.assertAlmostEqual(result["expected_half_width_gap_m"], 0.25)
        self.assertFalse(result["automatic_geometry_change"])

    def test_exact_fillet_respects_radius_and_available_length(self):
        a = [(-5, 0, 0), (0, 0, 0)]
        b = [(0, 0, 0), (0, 5, 0)]
        result = exact_fillet(a, b, 1.25)
        self.assertEqual(result["status"], "exact_radius_fillet")
        v = result["vertices"]
        self.assertAlmostEqual(geometry(v[0][:2], v[1][:2], v[0][2])[1], 1.25)
        self.assertLess(result["tangent_vector_error"], 1e-9)
        with self.assertRaisesRegex(ValueError, "DOES_NOT_FIT"):
            exact_fillet(a, b, 6, max_trim=4)
        with self.assertRaisesRegex(ValueError, "POSITIVE"):
            exact_fillet(a, b, 0)
        self.assertIsNotNone(fillet(a[0][:2], a[-1][:2], b[-1][:2], 0, 0))

    def test_join_diagnostics_can_reuse_same_handle_from_hatch_readback(self):
        entity = {"handle": "SYNTH", "closed": False,
                  "vertices": [point(0, 0), point(1, 0), point(1, 1)]}
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "readback.json"
            source.write_text(json.dumps({"objects": [entity], "rows": [{"handle": "HATCH",
                                                                         "bounds": [entity]}]}), "utf8")
            report = run(source)
            self.assertEqual(len(report["objects"]), 1)
            self.assertAlmostEqual(report["objects"][0]["joins"][0]["tangent_jump_deg"], 90)
            self.assertEqual(report["status"], "CANDIDATE_DIAGNOSTICS_NOT_ACCEPTANCE")

    def test_paving_short_link_counts_only_reliable_interior(self):
        from check_paving_road_context import check_case

        def target(x):
            return {"id": str(x), "vertices": [point(x, -1), point(x, 1)]}

        case = {"plaza": [point(0.2, 0), point(9.9, 0)],
                "targets": {"start": target(0), "end": target(10)},
                "confirmed_link": [point(-1, 2), point(11, 2)],
                "islands": [{"id": "synthetic", "outer": [point(2, 0), point(8, 0), point(8, 4), point(2, 4)],
                             "holes": [[point(4, 1), point(6, 1), point(6, 3), point(4, 3)]]}],
                "sampling_sag_m": 0.005}
        result = check_case(case)
        self.assertAlmostEqual(result["endpoint_contacts"]["start"]["gap_m"], 0.2)
        self.assertAlmostEqual(result["endpoint_contacts"]["end"]["gap_m"], 0.1)
        self.assertAlmostEqual(result["link_in_grass_interior_m"], 3.96)
        case["confirmed_link"] = [point(2, 0), point(8, 0)]
        self.assertEqual(check_case(case)["link_in_grass_interior_m"], 0)

    def test_registered_tiles_preserve_pixels_and_pairing(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, reference = root / "overlay.png", root / "raw.png"
            Image.new("RGB", (740, 680), (20, 30, 40)).save(source)
            Image.new("RGB", (740, 680), (50, 60, 70)).save(reference)
            output = render(source, reference, root / "tiles")
            info = json.loads((output / "index.json").read_text("utf8"))
            self.assertEqual(info["size"], [740, 680])
            self.assertEqual(len(info["tiles"]), 4)
            self.assertEqual(info["tiles"][-1]["source_box"], [100, 40, 740, 680])
            with Image.open(output / info["tiles"][0]["file"]) as tile:
                self.assertEqual(tile.getpixel((0, 0)), (50, 60, 70))
                self.assertEqual(tile.getpixel((640, 0)), (20, 30, 40))
            self.assertEqual(render(source, reference, root / "tiles"), output)


if __name__ == "__main__":
    unittest.main()
