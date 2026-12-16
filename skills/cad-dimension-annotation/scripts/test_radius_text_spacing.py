import copy
import math
import unittest
import hashlib
import tempfile
from pathlib import Path
from radius_text_spacing import target,evaluate,audit_sheet
from sheet_annotation_roles import annotation_request


def ink(handle,x0,x1,y=0):
    return dict(handle=handle,ink_source="plotted_strokes",paths_mm=[[(x0,y),(x1,y)]],stroke_width_mm=.2)


def sample():
    return dict(calibration=dict(baseline_gap_mm=1.04125,digit_advances_mm=[2.003,2.003],
                                 baseline_ref="prior/reference",digit_ref="prior/two zero advances"),
                arrow_mm=[0,0],free_end_mm=[7.1,0],radius=ink("R",4,7),
                dimensions=[ink("D",1,3)],max_rod_length_mm=16,endpoint_tolerance_mm=.001)


def signed_sample(*, rod_sign=1, reading_sign=1, side="right", normal_in_reading=1, rod_length=7.1):
    s=sample()
    def point(x,y):
        return (x*rod_sign,y*rod_sign)
    baseline=(point(4,normal_in_reading*reading_sign),point(7,normal_in_reading*reading_sign))
    s["radius"]["paths_mm"]=[
        [point(a,normal_in_reading*reading_sign),point(b,normal_in_reading*reading_sign)]
        for a,b in ((4,5),(6,7))]
    s["dimensions"][0]["paths_mm"]=[[point(4,9),point(7,9)]]
    s["calibration"].update(baseline_gap_mm=1.041346,
        rod_alignment=dict(reference="same-view printed sample",reading_baseline_offset_mm=1,
                           reading_text_near_edge_mm=.9,
                           transverse_tolerance_mm=.02,reading_angle_tolerance_deg=1))
    s.update(free_end_mm=point(rod_length,0),reading_baseline_mm=baseline[::reading_sign],
             road_side=side,road_tangent_paper=(0,rod_sign*(1 if side=="right" else -1)),
             rod_stroke_width_mm=.2,linework_verified_on_sheet=True,linework=[],paper_y_axis="up")
    return s


class Spacing(unittest.TestCase):
    def test_pdf_y_down_preserves_physical_side_and_signed_gap(self):
        up=signed_sample(rod_sign=-1,reading_sign=-1,side="left",normal_in_reading=2)
        down=copy.deepcopy(up)
        def mirror(p):
            return (p[0],-p[1])
        for key in ("arrow_mm","free_end_mm","road_tangent_paper"):
            down[key]=mirror(up[key])
        down["reading_baseline_mm"]=[mirror(p) for p in up["reading_baseline_mm"]]
        for item in [down["radius"],*down["dimensions"]]:
            item["paths_mm"]=[[mirror(p) for p in path] for path in item["paths_mm"]]
        down["paper_y_axis"]="down"
        a,b=evaluate(up,plan=True),evaluate(down,plan=True)
        for key in ("road_side","expected_rod_normal_offset_mm","transverse_error_mm","reading_sign",
                    "expected_rod_normal_text_edge_mm","baseline_error_mm"):
            self.assertEqual(a[key],b[key])
        self.assertTrue(a["verified_on_candidate"] and b["verified_on_candidate"])
        self.assertEqual(mirror(a["paper_text_displacement_mm"]),tuple(b["paper_text_displacement_mm"]))
        down["paper_y_axis"]="up"
        self.assertEqual(evaluate(down,plan=True)["action"],"review_side_or_reading_direction")

    def test_both_rod_ends_road_sides_and_reading_directions(self):
        for rod in (1,-1):
            for side in ("left","right"):
                for reading in (1,-1):
                    with self.subTest(rod=rod,side=side,reading=reading):
                        good=signed_sample(rod_sign=rod,side=side,reading_sign=reading)
                        result=evaluate(good)
                        self.assertTrue(result["passes"])
                        self.assertEqual(result["road_side"],side)
                        self.assertEqual(result["expected_rod_normal_offset_mm"],reading)
                        self.assertEqual(result["reading_normal_offset_mm"],1)
                        self.assertAlmostEqual(result["endpoint_error_mm"],0)
                        self.assertAlmostEqual(result["target_gap_mm"],5.047346)
                        self.assertTrue(result["text_edge_passes"])
                        bad=signed_sample(rod_sign=rod,side=side,reading_sign=reading,
                                          normal_in_reading=2,rod_length=7.3)
                        result=evaluate(bad)
                        self.assertTrue(result["neighbour_text_passes"])
                        self.assertFalse(result["passes"])
                        self.assertAlmostEqual(result["transverse_error_mm"],reading)
                        self.assertAlmostEqual(result["baseline_error_mm"],reading)
                        self.assertAlmostEqual(result["endpoint_error_mm"],-.2)
                        plan=evaluate(bad,plan=True)
                        self.assertTrue(plan["verified_on_candidate"])
                        self.assertEqual(plan["new_free_end_mm"],list(bad["free_end_mm"]))
                        dx,dy=plan["paper_text_displacement_mm"]
                        self.assertAlmostEqual(dx,.2*rod)
                        self.assertAlmostEqual(dy,-reading*rod)
                        bad["reading_baseline_mm"]=[(x+dx,y+dy) for x,y in bad["reading_baseline_mm"]]
                        bad["radius"]["paths_mm"]=[[(x+dx,y+dy) for x,y in path] for path in bad["radius"]["paths_mm"]]
                        self.assertTrue(evaluate(bad)["passes"])

    def test_role_specific_lines_and_exempt_rod_over_continuous_digit(self):
        exempt=signed_sample(rod_length=10.1)
        exempt["radius"]["paths_mm"]=[[(x+3,y) for x,y in path] for path in exempt["radius"]["paths_mm"]]
        exempt["reading_baseline_mm"]=[(x+3,y) for x,y in exempt["reading_baseline_mm"]]
        exempt["dimensions"].append(ink("continuous crossed by rod",.5,1.2))
        self.assertTrue(evaluate(exempt)["passes"])
        s=signed_sample()
        s["linework"]=[
            dict(ink("arc",0,0),role="adjacent_arc",paths_mm=[[(5.5,.85),(5.5,1.15)]]),
            dict(ink("tick",2,2),role="extension_tick",paths_mm=[[(2,-.1),(2,.1)]]),
            dict(ink("heavy line",6.7,6.9,1.24),role="heavy_boundary",stroke_width_mm=.3),
        ]
        result=evaluate(s)
        self.assertTrue(result["neighbour_text_passes"])
        self.assertTrue(result["endpoint_passes"])
        self.assertTrue(result["transverse_passes"])
        self.assertFalse(result["passes"])
        contacts={row["role"]:row for row in result["linework_contacts"]}
        self.assertTrue(contacts["adjacent_arc"]["text_band_contact"])
        self.assertFalse(contacts["adjacent_arc"]["glyph_contact"])
        self.assertTrue(contacts["extension_tick"]["rod_contact"])
        self.assertTrue(contacts["heavy_boundary"]["glyph_contact"])
        self.assertEqual(evaluate(s,plan=True)["action"],"review_same_arc_linework")
        s["linework"]=[s["linework"][0]]
        plan=evaluate(s,plan=True)
        self.assertTrue(plan["verified_on_candidate"])
        self.assertAlmostEqual(plan["required_rod_length_mm"],8.8)

    def test_wrong_side_and_oblique_reading_require_review(self):
        s=signed_sample()
        s["road_side"]="left"
        self.assertEqual(evaluate(s,plan=True)["action"],"review_side_or_reading_direction")
        s["road_side"]="right"
        s["reading_baseline_mm"]=[(4,1),(7,1.5)]
        self.assertFalse(evaluate(s)["reading_angle_passes"])
        s["linework_verified_on_sheet"]=False
        self.assertEqual(evaluate(s)["action"],"measure_rod_alignment_and_linework")

    def test_near_ink_edge_is_checked_even_when_baseline_matches(self):
        s=signed_sample()
        s["radius"]["paths_mm"]=[[(x,-y) for x,y in path] for path in s["radius"]["paths_mm"]]
        result=evaluate(s,plan=True)
        self.assertTrue(result["baseline_offset_passes"])
        self.assertFalse(result["text_edge_passes"])
        self.assertEqual(result["action"],"select_same_ink_side_reference")
        del s["calibration"]["rod_alignment"]["reading_baseline_offset_mm"]
        plan=evaluate(s,plan=True)
        self.assertFalse(plan["verified_on_candidate"])
        self.assertNotIn("paper_text_displacement_mm",plan)

    def test_wrong_ink_side_never_passes_even_with_loose_tolerance(self):
        for road in ("left","right"):
            for reading in (-1,1):
                for ink_sign in (-1,1):
                    s=signed_sample(side=road,reading_sign=reading,normal_in_reading=ink_sign)
                    cal=s["calibration"]["rod_alignment"]
                    cal["transverse_tolerance_mm"]=5
                    cal["reading_text_near_edge_mm"]=-ink_sign*.9
                    for planning in (False,True):
                        result=evaluate(s,plan=planning)
                        self.assertEqual(result["ink_side"],reading*ink_sign)
                        self.assertEqual(result["action"],"select_same_ink_side_reference")
                        self.assertFalse(result["readback_passes"])
                        self.assertFalse(result["verified_on_candidate"])
                        self.assertNotIn("paper_text_displacement_mm",result)

    def test_straddling_printed_stroke_cannot_choose_side(self):
        s=signed_sample(normal_in_reading=.05)
        r=evaluate(s,plan=True)
        self.assertEqual(r["ink_side"],0)
        self.assertEqual(r["action"],"review_ink_on_rod")
        self.assertFalse(r["verified_on_candidate"])

    def test_touching_reference_preserves_negative_ink_side(self):
        s=signed_sample(normal_in_reading=-1)
        cal=s["calibration"]["rod_alignment"]
        cal["reading_text_near_edge_mm"]=0
        del cal["reading_baseline_offset_mm"]
        r=evaluate(s,plan=True)
        self.assertTrue(r["verified_on_candidate"])
        self.assertAlmostEqual(r["transverse_text_shift_mm"],.9)
        self.assertLessEqual(r["rod_normal_ink_interval_mm"][1]+r["transverse_text_shift_mm"],1e-8)

    def test_baseline_tolerance_cannot_pull_matching_side_ink_through_the_axis(self):
        s=signed_sample()
        s["calibration"]["rod_alignment"].update(reading_text_near_edge_mm=.01,
            reading_baseline_offset_mm=.067,transverse_tolerance_mm=.025)
        r=evaluate(s,plan=True)
        self.assertTrue(r["ink_side_passes"])
        self.assertEqual(r["action"],"review_transverse_shift_crosses_rod")
        self.assertFalse(r["verified_on_candidate"])
        self.assertNotIn("paper_text_displacement_mm",r)

    def test_oblique_minimum_avoids_unneeded_long_rod(self):
        s=sample();s["calibration"]=dict(s["calibration"],baseline_gap_mm=1,digit_advances_mm=[2])
        s["dimensions"]=[ink("D",1,5,4)]
        planned=evaluate(s,plan=True)
        self.assertTrue(planned["verified_on_candidate"])
        # At the endpoint the two printed strokes are diagonally separated.
        dx=math.sqrt((5+.2)**2-4**2)
        self.assertAlmostEqual(planned["text_shift_mm"],5-4+dx,places=6)

    def test_visual_gate_requires_current_measured_gap(self):
        from mixed_dimension_layout import approved_base_views
        s=sample();c=s["calibration"]
        with tempfile.TemporaryDirectory() as tmp:
            page=Path(tmp)/"fixture.pdf";page.write_bytes(b"receipt fixture only")
            sha=hashlib.sha256(page.read_bytes()).hexdigest()
            source={"i":{"sha256":"D","status":"READ_ONLY","model":[{"h":"R","rx":"TDbRadiusDim","visible":["V"]}]},
                    "p":{"sha256":"D","status":"PLOTTED","completed":[{"code":"V","output":str(page)}]}}
            review=dict(plot_sha256=sha,previous_review_evidence="prior result",blocking=[],actual_sheet_review=True,
                        fixed_geometry_fingerprint="unchanged")
            stage=dict(current_sha256="D",base_sha256="D",inventory="i",plot="p",phase="radius",
                       reviewed={"V":review},radius_spacing_by_view={"V":c},required_paper_spacing={"V":target(c)})
            def accepted():return approved_base_views("D",stage,source.__getitem__,"radius")
            self.assertEqual(accepted(),set())
            review["radius_text_spacing"]=dict(view="V",drawing_sha256="D",plot_sha256=sha,
                calibration_sha256=target(c)["calibration_sha256"],samples={"R":dict(s,neighbours_verified_on_sheet=True)})
            self.assertEqual(accepted(),set())
            review["radius_text_spacing"]["samples"]["R"]["dimensions"]=[ink("D",1,3,9)]
            self.assertEqual(accepted(),{"V"})
            signed=signed_sample()
            c=signed["calibration"]
            stage["radius_spacing_by_view"]["V"]=c
            stage["required_paper_spacing"]["V"]=target(c)
            observed=review["radius_text_spacing"]
            observed["calibration_sha256"]=target(c)["calibration_sha256"]
            observed["samples"]["R"]=dict(signed,neighbours_verified_on_sheet=True)
            self.assertEqual(accepted(),{"V"})
            observed["samples"]["R"]["reading_baseline_mm"]=signed["reading_baseline_mm"][::-1]
            self.assertEqual(accepted(),set())
            stage["radius_spacing_by_view"]={}
            self.assertEqual(accepted(),set())

    def test_frozen_gap_in_plan_and_actual_review(self):
        s=sample();r=evaluate(s,plan=True)
        self.assertAlmostEqual(r["target_gap_mm"],5.04725)
        self.assertAlmostEqual(r["measured_clearance_mm"],.8)
        self.assertFalse(r["readback_passes"])
        self.assertFalse(evaluate(s)["passes"])
        self.assertTrue(r["verified_on_candidate"])
        new=copy.deepcopy(s);delta=r["text_shift_mm"];new["free_end_mm"]=r["new_free_end_mm"]
        new["radius"]=ink("R",4+delta,7+delta)
        self.assertTrue(evaluate(new)["passes"])
        self.assertEqual(evaluate(new,plan=True)["action"],"keep")
        self.assertEqual(r["calibration_sha256"],evaluate(new)["calibration_sha256"])

    def test_projected_overlap_with_real_two_dimensional_clearance(self):
        s=sample();s["dimensions"]=[ink("far",4,7,9)]
        self.assertEqual(evaluate(s,plan=True)["action"],"keep")
        s["dimensions"].append(ink("near",5,6,1))
        self.assertEqual(evaluate(s,plan=True)["action"],"align_on_same_side")
        s["max_rod_length_mm"]=7.1
        self.assertEqual(evaluate(s,plan=True)["action"],"review_same_arc_clearance")

    def test_rotation_and_scale_units(self):
        s=sample(); reference=evaluate(s,plan=True)
        def rotate(p):return (2-p[1],3+p[0])
        for item in [s["radius"],*s["dimensions"]]:
            item["paths_mm"]=[[rotate(pt) for pt in path] for path in item["paths_mm"]]
        s["arrow_mm"]=rotate(s["arrow_mm"]);s["free_end_mm"]=rotate(s["free_end_mm"])
        self.assertAlmostEqual(evaluate(s,plan=True)["required_rod_length_mm"],reference["required_rod_length_mm"])
        self.assertAlmostEqual(target(dict(s["calibration"],digit_advances_mm=[1,1]))["additional_gap_mm"],2)
        for w in (0,-1,math.nan):
            with self.assertRaises(ValueError):target(dict(s["calibration"],digit_advances_mm=[w]))

    def test_bound_sheet_evidence_and_request(self):
        s=sample();s["dimensions"]=[ink("far",1,2,9)]
        q=dict(s,neighbours_verified_on_sheet=True);c=s["calibration"]
        params=dict(view="V",drawing_sha256="drawing",plot_sha256="plot",handles={"R"})
        sheet=dict(view="V",drawing_sha256="drawing",plot_sha256="plot",calibration_sha256=target(c)["calibration_sha256"],samples={"R":q})
        self.assertTrue(audit_sheet(c,sheet,**params))
        for key in ("view","plot_sha256","calibration_sha256"):
            self.assertFalse(audit_sheet(c,dict(sheet,**{key:"different"}),**params))
        self.assertFalse(audit_sheet(c,dict(sheet,samples={}),**params))
        self.assertFalse(audit_sheet(dict(c,view="other"),sheet,**params))
        row=dict(chain="road",station=0,start=[0,0],end=[1,0],join_tolerance=.001,bands={"left":[1],"right":[1]},
                 reference_side="left",signed_sweep=-25,observed={"radius":"R"},paper_text_height_mm=2,
                 existing_radius_length_h=3.55,radius_spacing_sample=dict(s,road_side="left",arrow_fraction=.5))
        feature=dict(source="road",segment=1,kind="arc",views=["V"],layout_by_view={"V":row})
        plan=annotation_request(sheets=[dict(view="V",families=["dimension"])],features=[feature],
                                requested_roles=["radius"],radius_spacing_by_view={"V":c})
        proposal=plan["road_layout"]["runs"][0]["rows"][0]
        self.assertEqual(proposal["radius_text_spacing"]["action"],"keep")
        self.assertEqual(plan["execution_sequence"][1]["required_paper_spacing"]["V"],target(c))
        del row["radius_spacing_sample"]
        plan=annotation_request(sheets=[dict(view="V",families=["dimension"])],features=[feature],
                                requested_roles=["radius"],radius_spacing_by_view={"V":c})
        self.assertIsNone(plan["road_layout"]["runs"][0]["rows"][0]["radius_length_h"])
        signed=signed_sample(side="left",reading_sign=-1,normal_in_reading=-1)
        row["radius_spacing_sample"]=dict(signed,arrow_fraction=.5)
        c=signed["calibration"]
        plan=annotation_request(sheets=[dict(view="V",families=["dimension"])],features=[feature],
                                requested_roles=["radius"],radius_spacing_by_view={"V":c})
        proposal=plan["road_layout"]["runs"][0]["rows"][0]["radius_text_spacing"]
        self.assertEqual(proposal["action"],"select_same_ink_side_reference")
        self.assertFalse(proposal["verified_on_candidate"])
        self.assertNotIn("paper_text_displacement_mm",proposal)
        row["radius_spacing_sample"]=dict(signed_sample(side="left",reading_sign=-1,normal_in_reading=2),arrow_fraction=.5)
        plan=annotation_request(sheets=[dict(view="V",families=["dimension"])],features=[feature],
                                requested_roles=["radius"],radius_spacing_by_view={"V":c})
        proposal=plan["road_layout"]["runs"][0]["rows"][0]["radius_text_spacing"]
        self.assertEqual(proposal["action"],"align_on_same_side")
        self.assertAlmostEqual(proposal["transverse_text_shift_mm"],1)
