import unittest
from copy import deepcopy
from dimension_repair import repair_scene, band_candidates, ink_neighbours
from local_dimension_layout import solve_scene
from annotation_clearance import part, intersects


def scene():
    def member(h,x):
        ctrl=dict(points={"first":[x,0],"last":[x+10,0]},measurement=10)
        choices=[]
        for y in (3.,1.):
            choices.append(dict(owner="Model",handle=h,id=str(y),original=y==3.,side="left",control=ctrl,
                text_anchor=[x+5,y+.5],no_leading_strokes=True,
                paper_band=dict(edge=[x,0],line=[x,y],outward=[0,1]),
                parts=[dict(kind="text",points=[[x+4,y+.2],[x+6,y+.2],[x+6,y+.8],[x+4,y+.8]]),
                       dict(kind="dimension_line",points=[[x,y],[x+10,y]])]))
        return dict(owner="Model",handle=h,role="linear",source=h+"0",segment=0,control=ctrl,side="left",
            point_tolerance=.001,measurement_tolerance=.001,paper_text_height=1,near_limit=6,
            near_band=[[x,3.5],[x+10,3.5]],near_band_evidence="fixture edge",candidates=choices,
            repair_band=dict(edge_gap_h=1,basis="same-side neighbour",text_side="outside",tolerance_h=.05))
    return dict(view="A",drawing_sha256="a"*64,evidence="fixture native display",complete=True,
                bounds=[-50,-50,80,80],clearance=.1,members=[member("A1",0),member("A2",22)])


class RepairTests(unittest.TestCase):
    def test_solve_original_then_local_and_protected(self):
        page=scene()
        full=solve_scene(page)
        self.assertEqual([x["candidate"]["id"] for x in full["selected"]],["1.0","1.0"])
        scope=dict(handles=["A1"],phase="continuous",drawing_sha256="a"*64)
        result=repair_scene(page,scope)
        self.assertEqual([x["candidate"]["handle"] for x in result["selected"]],["A1"])
        self.assertEqual(result["candidate_only"],["A1"])
        self.assertEqual(result["fixed_count"],1)
        self.assertLess(result["fixed_pairs_near"],result["fixed_pairs_possible"])
        page["members"][0]["protected_candidate"]="3.0"
        self.assertEqual(repair_scene(page,scope)["retained_handles"],["A1"])
        scope["drawing_sha256"]="b"*64
        with self.assertRaises(ValueError):repair_scene(page,scope)

    def test_saved_wrong_common_band_still_requires_local_review(self):
        page=scene()
        for member in page["members"]:
            member["candidates"]=member["candidates"][:1]
            member["candidates"][0]["text_display"]=dict(native_type="TDbDimension2",ink_evidence="saved viewport fixture",
                leader_use="none",native_state=dict(using_default_text_position=True))
        bad=solve_scene(page,readback=True)
        self.assertIn("check_common_band_deviation",[r["reason"] for r in bad["pending"]])
        self.assertEqual(len(bad["bindings"]),2)
        for member in page["members"]:
            member["approved_band_exception"]=dict(evidence="approved measured local layout",view="A",
                    handle=member["handle"],side="left",text_side="outside",edge_gap_h=3)
        self.assertEqual(solve_scene(page,readback=True)["pending"],[])

    def test_arc_and_between_text_proposals(self):
        spec=dict(drawing_sha256="a"*64,view="A",measurements={
            "A1":dict(height=1,edge=[9,0],outward=[1,0],edge_basis="true edge",
                      glyph_points=[[12.1,0],[13.1,0]])})
        raw=dict(sha="a"*64,log=[dict(h="A1",center=[0,0],first=[9,0],last=[0,9],
                                       band=[12,0],position=[12.6,.1],value=90)])
        out=band_candidates(raw,["A1"],spec)["objects"]["A1"]
        self.assertEqual(out["candidates"][0]["band"],[10.,0.])
        self.assertAlmostEqual(out["candidates"][0]["text_position"][0],10.6)
        spec["measurements"]["A1"]["glyph_points"]=[[10.6,0],[11.6,0]]
        out=band_candidates(raw,["A1"],spec)["objects"]["A1"]
        self.assertEqual(out["text_side"],"between")
        self.assertGreater(out["candidates"][0]["edge_gap_h"],1.)

    def test_ink_near_miss_and_real_contact(self):
        def raw(h,x):
            return dict(kind="text",handle=h,view="A",ink_complete=True,ink_source="plotted_strokes",stroke_width_mm=.1,
                        points=[[0,0],[6,0],[6,6],[0,6]],paths_mm=[[[x,1],[x,4]]])
        self.assertFalse(intersects(part(raw("1",1)),part(raw("2",4)),.2))
        self.assertTrue(intersects(part(raw("1",1)),part(raw("2",1.05)),.2))
        owners=[dict(raw(str(i),x),kind="radius") for i,x in enumerate([1,1.05,4])]
        ink=ink_neighbours(dict(view="A",owners=owners),["0"])
        self.assertEqual(ink["available_pairs"],2)
        self.assertEqual(ink["measured_pairs"],1)
        self.assertEqual(ink["conflicts"][0]["handles"],["0","1"])
