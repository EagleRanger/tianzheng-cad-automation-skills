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
    def test_no_blanket_exemption_for_shared_tips(self):
        import numpy as np
        from road_ink_screen import _paper_conflicts, _arrow_ink
        axis=np.array([[[0.,0.],[10.,0.]]])
        leaders={"D":("dimension",axis,[0,0],[10,0])}
        tick=np.array([[[0.,-1.],[0.,1.]]])
        glyph=np.array([[[-.5,.8],[.5,.8]]])
        labels=[("D","12°",glyph,.12,[9],"dimension")]
        hits,_=_paper_conflicts([(1,tick,.12)],leaders,labels,None)
        self.assertEqual(hits[0]["role"],"printed_end")
        arr=dict(type="fs",fill=[0,0,0],rect=[0,0,2,4],items=[("l",[0,0],[.1,4])])
        self.assertTrue(_arrow_ink([arr],leaders,labels))
        self.assertFalse(_arrow_ink([arr],leaders,[("D","12°",glyph+6,.12,[9],"dimension")]))

    def test_reference_clearance_includes_actual_strokes(self):
        import numpy as np
        from road_ink_screen import _paper_conflicts
        x=np.array([[[0.,0.],[1.,0.]]])
        letters=[("R","R9",x,.1,[0],"tradius"),("A","20°",x+[0,5],.1,[1],"dimension")]
        hits,miss=_paper_conflicts([],{},letters,dict(target_gap_mm=5))
        self.assertAlmostEqual(miss[0]["gap_mm"],4.8)
        self.assertFalse(_paper_conflicts([],{},letters,dict(target_gap_mm=4.5))[1])

    def test_bare_recheck_keeps_radius_and_angle_ink_distinct(self):
        from road_ink_screen import _paper_conflicts
        import numpy as np
        stroke=np.array([[[0.,0.],[.1,0.]]])
        for gap in (.109,.5003,1.1):
            letters=[("R","R13976",stroke,.127,[1],"tradius"),
                     ("A","37.18°",stroke+[0,gap+.254],.127,[2],"dimension")]
            for order in (letters,letters[::-1]):
                rows=_paper_conflicts([],{},order,None)[1]
                self.assertEqual(len(rows),int(gap<1))
                if rows:self.assertAlmostEqual(rows[0]['gap_mm'],gap,places=3)

    def test_conflicting_candidate_not_used_when_every_choice_fails(self):
        original=scene()
        member=original["members"][0]
        for candidate in member["candidates"]:
            candidate["qualified"]=False
        result=solve_scene(original)
        self.assertTrue(result["pending"])
        self.assertFalse(any(item["candidate"]["handle"]=="A1" for item in result["selected"]))

    def test_opposite_road_edge_not_allowed_without_repair_template(self):
        trial=scene()
        member=trial["members"][0]
        del member["repair_band"]
        for candidate in member["candidates"]:
            candidate["text_anchor"][1]=-2
        self.assertTrue(solve_scene(trial)["pending"])

    def test_shared_geometry_two_viewports(self):
        from road_chain_layout import group_guide_reviews
        row=dict(source="axis",vertex=1,handles=["c1","c2"],gap_mm=7.3)
        two={x:dict(review=[row]) for x in ("A","B")}
        result=group_guide_reviews(two)
        self.assertEqual(len(result),1)
        self.assertEqual(len(result[0]["views"]),2)

    def test_binding_uses_measured_ends_and_visible_finite_radius(self):
        from dimension_coverage import audit_axis_marks
        axis=dict(h="C",v=[dict(p=[0,0],b=1),dict(p=[2,0],b=0)])
        assoc=dict(h="R",tradius=dict(scale=1),g=[[1,0],[1,-2],[1,-1]],tt=[dict(s="R1000")])
        native=dict(model=[axis],annotations=[assoc,dict(h="A",angle=dict(
            first=[2,0],last=[0,0],center=[1,0],Measurement=3.141592653589793),tt=[dict(s="180.00°")])])
        def inspect():
            return audit_axis_marks(native,dict(ends=[dict(axis="C")]),dict(v=dict(text_handles=["A","R"])),1000)
        self.assertFalse(inspect()["unresolved"])
        assoc["g"][2]=[1,1]
        self.assertEqual(inspect()["unresolved"][0]["role"],"radius")
        self.assertEqual(inspect()["other_scope_or_stale"],["R"])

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
        raw=dict(sha="a"*64,log=[dict(h="A1",center=[0,0],first=[6,-8],last=[6,8],
                                       band=[12,0],position=[12.6,0],value=90)])
        out=band_candidates(raw,["A1"],spec)["objects"]["A1"]
        self.assertEqual(out["candidates"][0]["action"],"opposite")
        self.assertEqual(out["candidates"][0]["band"],[8.,0.])
        self.assertTrue(all(x["action"]=="farther" and x["band"][0]>12 for x in out["candidates"][1:]))
        self.assertAlmostEqual(out["candidates"][0]["text_position"][0],8.6)
        spec["measurements"]["A1"]["glyph_points"]=[[10.6,0],[11.6,0]]
        out=band_candidates(raw,["A1"],spec)["objects"]["A1"]
        self.assertEqual(out["text_side"],"between")
        self.assertGreater(out["candidates"][1]["edge_gap_h"],3.)

    def test_local_flip_does_not_reposition_either_neighbour(self):
        from copy import deepcopy
        spec=dict(drawing_sha256="a"*64,view="A",measurements={
            "A1":dict(height=1,edge=[4,1],outward=[0,1],edge_basis="true edge",
                      glyph_points=[[4,3.1],[4,4.1]])})
        rows=[dict(h=h,first=[x,0],last=[x+8,0],band=[x+4,3],position=[x+4,3.6])
              for x,h in [(-8,"A0"),(0,"A1"),(8,"A2")]]
        old=deepcopy(rows)
        result=band_candidates(dict(sha="a"*64,log=rows),["A1"],spec)
        self.assertEqual(old,rows)
        self.assertEqual(list(result["objects"]),["A1"])
        opts=result["objects"]["A1"]["candidates"]
        self.assertEqual(opts[0]["band"],[4,-3])
        self.assertEqual(opts[0]["text_position"],[4,-2.4])
        self.assertTrue(all(o["band"][1]>3 and o["text_position"][0]==4 for o in opts[1:]))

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

class CoordinatePeerTests(unittest.TestCase):
    def test_both_coordinate_legs_remain_hard(self):
        from annotation_clearance import blocked,part
        def obj(points,role="coordinate"):
            return part(dict(kind="leader",points=points),role)
        left=obj([(0,0),(2,2),(9,2)])
        self.assertTrue(blocked(left,obj([(1,0),(1,3)]),0,False))
        self.assertTrue(blocked(left,obj([(4,1),(4,3)]),0,False))
        self.assertTrue(blocked(left,obj([(5,2),(10,2)]),0,False))
        self.assertFalse(blocked(left,obj([(5,5),(10,5)]),0,False))
        self.assertFalse(blocked(left,obj([(1,0),(1,3)],"radius"),0,False))

    def test_paper_scope_uses_visible_peers_not_model_only(self):
        from dimension_repair import coordinate_leader_findings
        v=dict(h="V",dir=[0,0,1],TwistAngle=0,view=[0,0],target=[0,0],Width=20,Height=20,CustomScale=2,frozen=[])
        def leader(handle,points):
            return dict(h=handle,rx="TDbSymbCoord",Visible=True,IsOff=False,IsFrozen=False,IsPlottable=True,
                        Layer=handle,tt=[],g=points)
        a=leader("A",[[0,0],[1,1],[4,1]])
        b=leader("B",[[3,2],[3,-1],[2,-1]])
        self.assertEqual(coordinate_leader_findings([a,b],v,{"A"})[0]["leg_pairs"],[(1,0)])
        self.assertFalse(coordinate_leader_findings([a,b],dict(v,frozen=["B"]),{"A"}))
        self.assertFalse(coordinate_leader_findings([a,b],dict(v,view=[100,200]),{"A"}))
