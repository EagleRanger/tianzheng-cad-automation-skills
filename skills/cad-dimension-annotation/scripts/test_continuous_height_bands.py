import math
import unittest
from continuous_height_bands import band_options,retarget_arc_text_anchor,native_text_relation,audit_side
from sheet_annotation_roles import annotation_request

class ContinuousHeightBands(unittest.TestCase):
    def test_measured_edge_added_after_single_line_snap(self):
        h=1.4875
        for edge in (0,.6,1.75):
            k,d=band_options(h,edge,measured_center_offset=-5*h/6)[0]
            self.assertEqual(k,1.85);self.assertAlmostEqual(d,edge+1.85*h)
            k,d=band_options(h,edge,measured_center_offset=5*h/6)[0]
            self.assertEqual(k,1.0);self.assertAlmostEqual(d,edge+h)
        self.assertEqual(band_options(h,0,measured_center_offset=0),[])

    def test_compact_outside_band_across_scales(self):
        for h in (.8925, 1.4875):
            for reference in (None, .8, 1.1):
                options = band_options(h, .6, source_width=.2*h,
                                       measured_center_offset=5*h/6, outside_reference_h=reference)
                self.assertAlmostEqual(options[0][1], .6 + .1*h + h)
                self.assertTrue(all(d >= options[0][1] for _, d in options))
                between = band_options(h, .6, measured_center_offset=-5*h/6, outside_reference_h=reference)
                self.assertEqual(between[0][0], 1.85)
                self.assertEqual(band_options(h, 0, measured_center_offset=0, outside_reference_h=reference), [])
            self.assertEqual(band_options(h, 0)[0][0], 1.85)

    def test_signed_native_anchor_survives_rotation(self):
        import math
        for g in (-.8,.8):
            row=dict(center=[0,0],band=[3,0],text_anchor=[3+g,.4])
            x,y=retarget_arc_text_anchor(row,4,(0,1))
            self.assertAlmostEqual(x,-.4);self.assertAlmostEqual(y,4+g)

    def test_six_steps_even_when_road_coordinates_are_important(self):
        f=[dict(kind=k,source=k,segment=0,views=["A"],physical_role="road_control") for k in ("coordinate","arc","line")]
        q=annotation_request(sheets=[dict(view="A",families="尺寸")],features=f,mode="full")
        self.assertEqual([s["step"] for s in q["execution_sequence"]],
                         ["continuous","continuous_visual_review","radius","radius_visual_review","coordinate","coordinate_visual_review"])
        self.assertEqual(q["tasks"][-1][-1],"coordinate")
        self.assertEqual(q["tasks"][-2][-1],"radius")
