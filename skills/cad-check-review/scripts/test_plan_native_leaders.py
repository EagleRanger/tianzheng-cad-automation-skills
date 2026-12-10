"""Vector and bounded-batch regression cases; no CAD or drawing access."""
import copy
import math
import unittest
from plan_native_leaders import angle, build, paper, plan_one, segment_hits_box, ROLES
from plan_native_leaders import _contacts,audit_joint,display_parts,forecast_parts,prepare_joint_apply,scope_from_visible_inventory
from annotation_clearance import blocked,clip_visible,contact,native_crown_outline,part,rectangle


def fixture(profile="leader4-paper"):
    grips = [[0., 0., 0.] for _ in range(7 if profile == "index-paper" else 4)]
    for i, point in zip(ROLES[profile], ([0., 0., 0.], [5., 5., 0.], [0., 5., 0.])):
        grips[i] = point
    native = dict(handle="ABC", rxclass="TEST", layer="annotation", profile=profile,
                  grips=grips, properties={}, joint=dict(status="FAIL", native_segments_verified=True),
                  viewport=dict(handle="DEF", target=[0, 0, 0], center=[0, 0, 0],
                                view_center=[0, 0], scale=1, twist=0))
    req = dict(handle="ABC", source=dict(state="active", feature_id="road", evidence="test",
               handle="123", layer="road", tolerance=.01), leader_lengths_paper=[5, 10],
               bar_length_paper=7, max_leader_paper=15, max_bearing_paper=10)
    return native, req


class VectorRules(unittest.TestCase):
    def test_coordinate_leader_against_only_commissioned_dimension_strokes(self):
        line=lambda kind,pts: (part(dict(kind=kind,points=pts,stroke=.2)),)
        coord=line("leader",[(0,0),(4,4)])
        dim=line("dimension_line",[(0,4),(4,0)])
        view=dict(clearance=0,free_crossings=True,leader_clearance_pairs={("A","B"):0})
        self.assertEqual(_contacts(coord,dim,view,"A","B"),("coordinate_leader","fixed_dimension_stroke"))
        self.assertIsNone(_contacts(coord,dim,view,"A","C"))
        self.assertIsNone(_contacts(line("leader",[(6,0),(10,4)]),dim,view,"A","B"))

    def test_clipped_radius_arrow_and_rod_can_cross_continuous_numeric_text(self):
        shapes=display_parts({"paper_collision":{"complete":True,"text":[],
            "triangles":[[(-1,0),(2,0),(1,2)]],"segments":[[(-1,1),(2,1)]]}},"radius",False)
        parts=[part(c,"radius") for s in shapes for c in clip_visible(s,[0,0,3,3])]
        for family in ("angle","length","width"):
            digit=part(rectangle("text",[0,0,2,2]),family)
            self.assertTrue(all(not blocked(p,digit) and not blocked(digit,p) for p in parts))
            self.assertTrue(blocked(digit,part(rectangle("text",[1,1,3,3]),"radius")))
        coordinate=part(rectangle("text",[0,0,2,2]),"coordinate")
        self.assertTrue(all(blocked(p,coordinate) for p in parts))

    def test_observed_acute_index_is_not_complemented(self):
        self.assertAlmostEqual(angle([3313.1,735.6], [3379.6857964442406,786], [3340,786]), 37.122741, places=5)

    def test_all_three_profiles_choose_right_angle(self):
        for profile in ("coord3-model","leader4-paper","index-paper"):
            with self.subTest(profile=profile):
                n, r = fixture(profile)
                a, reason = plan_one(n, r)
                self.assertIsNone(reason)
                self.assertAlmostEqual(a["planned_angle"], 90)

    def test_rotated_scaled_viewport(self):
        n, r = fixture("coord3-model")
        n["viewport"].update(twist=math.pi/2, scale=2, target=[100,200,0], center=[20,40,0])
        self.assertAlmostEqual(paper([101,200,0], n["viewport"])[1], 42)
        a, reason = plan_one(n, r)
        self.assertIsNone(reason)
        self.assertAlmostEqual(a["planned_angle"], 90)

    def test_unknown_source_stops_before_aesthetic(self):
        n, r = fixture(); r["source"]["state"] = "unknown"
        self.assertEqual(plan_one(n, r)[1], "SOURCE_PENDING_BEFORE_PLACEMENT")

    def test_cancelled_source_requires_explicit_deletion(self):
        n, r = fixture(); r["source"]["state"] = "cancelled"
        self.assertIsNone(plan_one(n, r)[0])
        r["operation"] = "delete_cancelled"
        self.assertEqual(plan_one(n, r)[0]["operation"], "delete_cancelled")

    def test_good_existing_annotation_is_kept(self):
        n, r = fixture(); n["joint"]["status"] = "PASS"
        self.assertEqual(plan_one(n, r)[1], "KEEP_ACCEPTED_GEOMETRY")

    def test_coordinate_value_move_is_not_silently_applied(self):
        n, r = fixture("coord3-model"); r["target_world"] = [1,1,0]
        self.assertEqual(plan_one(n, r)[1], "COORDINATE_VALUE_CHANGE_USE_TYPED_RECIPE")

    def test_real_obstacle_blocks_but_soft_obstacle_does_not(self):
        n, r = fixture(); r["obstacles"] = [dict(role="hard", box=[-100,-100,100,100])]
        self.assertEqual(plan_one(n, r)[1], "NO_BOUNDED_CANDIDATE")
        r["obstacles"][0]["role"] = "soft"
        self.assertIsNotNone(plan_one(n, r)[0])
        self.assertTrue(segment_hits_box([0,0], [5,5], [2,2,3,3]))
        self.assertFalse(segment_hits_box([0,0], [1,1], [2,2,3,3]))

    def test_first_index_candidate_checks_text_and_circle_at_measured_boundary(self):
        from plan_native_leaders import _display_collision, _shift_display
        native, request = fixture("index-paper")
        native["rxclass"] = "TDbSymbIndexPointer"
        display = native["paper_display"] = dict(complete=True, boxes=[[.3, 6, 3.4, 7]],
                                                 circles=[[-1.2, 5, 1]])
        original, _ = plan_one(native, request)
        elbow, end = native["grips"][1], native["grips"][0]
        prior = _shift_display(display["boxes"], display["circles"], elbow, end,
                               original["elbow_paper"], original["bearing_paper"])
        box = prior[0][0]
        cx, cy, radius = prior[1][0]
        segments = [
            [[box[0] - .1, (box[1]+box[3])/2], [box[2] + .1, (box[1]+box[3])/2]],
            [[cx - radius - .1, cy], [cx + radius + .1, cy]],
        ]
        self.assertTrue(_display_collision(*prior, [], segments, None))
        request["obstacles"] = [dict(role="hard", segment=line) for line in segments]
        actual, reason = plan_one(native, request)
        self.assertIsNone(reason)
        self.assertEqual(actual["hard_segments"], segments)
        self.assertNotEqual(actual["bearing_paper"], original["bearing_paper"])
        final = _shift_display(display["boxes"], display["circles"], elbow, end,
                               actual["elbow_paper"], actual["bearing_paper"])
        self.assertFalse(_display_collision(*final, [], segments, None))
        del native["paper_display"]["circles"]
        self.assertEqual(plan_one(native, request)[1], "PENDING_NATIVE_DISPLAY_GEOMETRY")

    def test_boundary_jobs_bind_the_native_version_through_saved_audit(self):
        from plan_native_leaders import saved_audit
        n, r = fixture("leader4-paper")
        n["paper_display"] = {"complete":True,"boxes":[[.3,6,3.4,7]],"circles":[]}
        r["obstacles"] = [{"role":"hard","segment":[[50,50],[60,50]]}]
        receipt = dict(rows=[dict(handle="ABC",native=n)],document="case.dwg",host_pid=3)
        no_version = build(receipt,[r],"trial","apply")
        self.assertEqual(no_version["pending"][0]["reason"],"PENDING_CLEARANCE_MODULE_VERSION")
        receipt["module_version"]="20261125.2"
        plan = build(receipt,[r],"trial","apply")
        self.assertEqual(plan["required_module_version"],receipt["module_version"])
        payload = dict(job_id="trial",document="case.dwg",host_pid=3, module_version="old",
                       rows=[dict(handle="ABC",status="APPLIED",after=n["grips"])])
        with self.assertRaisesRegex(ValueError,"POST_AUDIT_VERSION"):
            saved_audit(plan,payload,"audit","a"*64)
        payload["module_version"] = receipt["module_version"]
        audit = saved_audit(plan,payload,"audit","a"*64)
        self.assertEqual(audit["required_module_version"],receipt["module_version"])
        self.assertEqual(audit["actions"][0]["hard_segments"],[[[50,50],[60,50]]])

    def test_end_flush_both_edges_override_angle_only_keep(self):
        n,r=fixture("coord3-model")
        n["rxclass"]="TDbSymbCoord"; n["joint"]["status"]="PASS"
        n["text_fit"]={"pass":False,"widest":6.5,"tolerance":1e-5,"groups":[[0],[1]],"labels":["X=0","Y=0"],
                       "rows":[[-1.5,5,0],[1,5,0]],"paper_boxes":[[0,6,6.5,7],[0,3,4,4]]}
        a,reason=plan_one(n,r)
        self.assertIsNone(reason); self.assertEqual(a["operation"],"extend_bearing")
        self.assertEqual(a["elbow_paper"],[5,5,0]); self.assertEqual(a["bearing_paper"],[-1.5,5,0])
        r["obstacles"]=[{"role":"hard","box":[-2,6,-1,7]}]
        self.assertEqual(plan_one(n,r)[1],"EXTENSION_CONFLICT_CHECK_LOCAL_LAYOUT")
        r["obstacles"][0]["role"]="allowed_background"
        self.assertIsNotNone(plan_one(n,r)[0])
        del n["text_fit"];self.assertEqual(plan_one(n,r)[1],"PENDING_NATIVE_PAPER_TEXT_FIT")

    def test_elevation_requires_matching_donor_and_visual_or_display_evidence(self):
        from plan_native_leaders import plan_elevation
        n,r=fixture();n.update(rxclass="TDbSymbElevation",owner="model",properties={"Text":"172.50","Scale":1})
        donor=dict(n,handle="donor",elevation_attachment={"tip_index":0,"vector_h":[0,0.3]})
        r.update(donor_handle="donor",donor_evidence="approved sample",expected_value="172.50",
                 expected_tip=n["grips"][0],tip_index=0,max_attachment_error_h=0.05)
        r.update(drawing_role="plan",donor_drawing_role="section")
        self.assertEqual(plan_elevation(n,r,{"DONOR":donor})[1],"PENDING_SAME_DRAWING_ROLE_DONOR")
        r["donor_drawing_role"]="plan"
        self.assertEqual(plan_elevation(n,r,{"DONOR":donor})[1],"PENDING_DETACHED_TARGET_EVIDENCE")
        n["elevation_attachment"]={"vector_h":[4,0.3],"tip_index":0}
        self.assertEqual(plan_elevation(n,r,{"DONOR":donor})[0]["operation"],"restore_elevation")
        n["elevation_attachment"]["vector_h"]=[0,0.3]
        self.assertEqual(plan_elevation(n,r,{"DONOR":donor})[1],"KEEP_ACCEPTED_GEOMETRY")

    def test_saved_audit_targets_committed_replacement_on_same_saved_file(self):
        from plan_native_leaders import saved_audit
        plan=dict(job_id="a",mode="apply",host_pid=7,document="fixture.dwg",
                  actions=[dict(operation="restore_elevation",handle="old"),dict(operation="restore_elevation",handle="failed")])
        receipt=dict(job_id="a",host_pid=7,document="fixture.dwg",
                     rows=[dict(status="APPLIED",handle="old",replacement_handle="new"),
                           dict(status="FAILED",handle="failed")])
        audit=saved_audit(plan,receipt,"audit","a"*64,9)
        self.assertEqual(audit["host_pid"],9)
        self.assertEqual([a["handle"] for a in audit["actions"]],["new"])
        self.assertEqual(audit["mode"],"audit_saved")
        with self.assertRaises(ValueError): saved_audit(plan,dict(receipt,document="other.dwg"),"audit","a"*64)
        with self.assertRaises(ValueError): saved_audit(plan,receipt,"audit","hash missing")
    def test_unknown_topology_does_not_enter_batch(self):
        n, r = fixture(); n["joint"]["native_segments_verified"] = False
        self.assertEqual(plan_one(n, r)[1], "NATIVE_ROLE_NOT_VERIFIED")

    def test_bad_request_does_not_block_other_objects(self):
        n, r = fixture(); bad = copy.deepcopy(r); bad["leader_lengths_paper"] = [None]
        result = build(dict(rows=[dict(handle="ABC", native=n)], document="test", host_pid=1), [bad, r], "test", "probe")
        self.assertEqual(len(result["pending"]), 1)
        self.assertEqual(len(result["actions"]), 1)

    def test_degenerate_or_nonfinite_rays_rejected(self):
        for args in (([0,0], [0,0], [1,0]), ([math.inf,0], [0,0], [1,0])):
            with self.assertRaises(ValueError): angle(*args)


class JointClearance(unittest.TestCase):
    def scope(self, items, fixed=()):
        rows=[];requests=[]
        for handle,x in items:
            n,r=fixture()
            n.update(handle=handle)
            n["grips"]=[[p[0]+x,*p[1:]] for p in n["grips"]]
            p,e,b=[n["grips"][i] for i in ROLES[n["profile"]]]
            n["paper_collision"]=dict(complete=True,text=[[(x+.2,5.7),(x+4.5,5.7),(x+4.5,6.7),(x+.2,6.7)]],
                                      segments=[[p,e],[e,b]])
            r.update(handle=handle,family="groundcover",required_views=["DEF"])
            rows.append(dict(handle=handle,native=n)); requests.append(r)
        receipt=dict(job_id="i",host_pid=17,document="case.dwg",module_version="20261127.1",rows=rows)
        scope=dict(requests=requests,views={"DEF":dict(complete=True,bounds=[-25,-25,85,85],
                                                       clearance=.1,free_crossings=False,fixed=list(fixed))})
        return receipt,scope

    def test_neighbours_are_allocated_jointly_and_gate_checks_actual_footprints(self):
        receipt,scope=self.scope((("A",0),("B",1.5)))
        plan=build(receipt,scope,"p","probe")
        self.assertEqual(len(plan["actions"]),2)
        self.assertEqual(len(plan["joint_groups"]),1)
        reread=copy.deepcopy(receipt)
        reread.update(job_id="p")
        for row in reread["rows"]:
            row["status"]="PROBE_PASS_ROLLED_BACK"
        audit=audit_joint(plan,reread)
        self.assertEqual(audit["status"],"HOLD_COLLISION")
        self.assertEqual((audit["conflicts"][0]["left"],audit["conflicts"][0]["right"]),("A","B"))
        with self.assertRaisesRegex(ValueError,"blocked"):
            prepare_joint_apply(plan,reread,"write")

    def test_no_feasible_position_does_not_block_independent_group(self):
        wall=dict(id="wall",parts=[rectangle("text",[-20,-20,20,20])])
        receipt,scope=self.scope((("A",0),("B",55)),[wall])
        plan=build(receipt,scope,"p","probe")
        self.assertEqual([a["handle"] for a in plan["actions"]],["B"])
        self.assertEqual(plan["pending"][0]["handle"],"A")
        self.assertIn("DEF/WALL:text-text",plan["joint_groups"][0]["blocking_fixed"]["A"])

    def test_clear_native_probe_binds_the_actual_footprints_to_apply(self):
        receipt,scope=self.scope((("A",0),("B",1.5)))
        plan=build(receipt,scope,"p","probe")
        actual=copy.deepcopy(receipt)
        actual["job_id"]="p"
        for row,request in zip(actual["rows"],scope["requests"]):
            n=row["native"]
            target=next(a for a in plan["actions"] if a["handle"]==row["handle"])
            shape=forecast_parts(n,request,target,display_parts(n,request["family"]))
            n["paper_collision"]=dict(complete=True,text=[i.points for i in shape if i.kind=="text"],
                                      segments=[i.points for i in shape if i.kind=="leader"])
            row["status"]="PROBE_PASS_ROLLED_BACK"
        apply=prepare_joint_apply(plan,actual,"write")
        self.assertEqual(apply["mode"],"apply")
        self.assertEqual(apply["joint_probe_id"],"p")
        for action in apply["actions"]:
            row=next(r for r in actual["rows"] if r["handle"]==action["handle"])
            self.assertEqual(action["expected_collision"],row["native"]["paper_collision"])

    def test_geometry_roles_and_shape_refinement(self):
        q=part(dict(kind="text",points=[[0,1],[1,0],[2,1],[1,2]]))
        corner=part(rectangle("text",[1.75,1.75,1.95,1.95]))
        self.assertFalse(blocked(q,corner))
        disk=part(dict(kind="symbol",circle=[2.3,1,.4]))
        self.assertTrue(blocked(q,disk))
        street=part(rectangle("planting_exclusion",[0,0,3,3]))
        ink=rectangle("text",[1,1,2,2])
        self.assertTrue(blocked(street,part(ink,"tree")))
        self.assertFalse(blocked(street,part(ink,"radius")))
        a=part(dict(kind="leader",points=[[-3,1],[4,1]]))
        b=part(dict(kind="dimension_line",points=[[1,-1],[1,3]]))
        self.assertFalse(blocked(a,b))
        self.assertEqual(contact([a],[q]),("leader","text"))

    def test_visible_inventory_clips_only_this_views_parts(self):
        raw={"document":"copy.dwg","host_pid":40,"job_id":"view_check",
             "rows":[{"status":"INSPECTED_VISIBLE","inventory":{"handle":"V1","bounds":[0,0,10,10],
                 "admitted":[{"handle":"A","paper_collision":{"complete":True,
                     "text":[[(8,2),(13,2),(13,4),(8,4)]],
                     "segments":[[(-2,2),(2,2)]]}},
                     {"handle":"OUTSIDE","paper_collision":{"complete":True,
                     "text":[[(12,3),(14,3),(14,5),(12,5)]]}}],
                 "excluded":[{"handle":"FROZEN","state":"HIDDEN_IN_VIEWPORT"}]}}]}
        scope=scope_from_visible_inventory(raw,{"views":{"V1":{"clearance":.1}}})
        self.assertEqual(scope["views"]["V1"]["visible_native_handles"],["A"])
        self.assertEqual(len(scope["views"]["V1"]["fixed"][0]["parts"]),2)
        self.assertEqual(clip_visible({"kind":"leader","points":[(-2,2),(2,2)]},[0,0,10,10])[0]["points"],
                         ((0.0,2.0),(2.0,2.0)))

    def test_unchanged_anchor_contact_does_not_exempt_label_circle(self):
        line=part({"kind":"boundary","points":[[-10,0],[10,0]]})
        root=part({"kind":"anchor_symbol","circle":[0,0,1]})
        bubble=part({"kind":"symbol","circle":[4,0,1]})
        view={"clearance":.1,"free_crossings":True,"unchanged_anchor_contacts":{("I","E")}}
        self.assertIsNone(_contacts([root],[line],view,"I","E"))
        self.assertTrue(_contacts([bubble],[line],view,"I","E"))
        self.assertTrue(_contacts([root],[line],view,"I","UNKNOWN"))

    def test_crown_contour_does_not_block_an_empty_box_corner_or_own_leader(self):
        points=[(0,1),(1,0),(2,1),(1,2)]
        segments=[[a,b] for a,b in zip(points,points[1:]+points[:1])]
        display={"complete":True,"segments":segments}
        outline,basis=native_crown_outline(display)
        self.assertEqual(basis,"closed_native_curve_chain")
        crown=part(outline)
        corner=part(rectangle("text",[.04,.04,.12,.12]))
        self.assertTrue(blocked(corner,part(rectangle("crown",[0,0,2,2]))))
        self.assertFalse(blocked(corner,crown))
        self.assertTrue(blocked(part(rectangle("text",[.9,.9,1.1,1.1]),"elevation"),crown))
        self.assertFalse(blocked(part({"kind":"leader","points":[(1,1),(3,1)]}),crown))
        with self.assertRaisesRegex(ValueError,"UNVERIFIED_CROWN_EXTERIOR"):
            native_crown_outline({"complete":True,"segments":segments[:-1]})


if __name__ == "__main__":
    unittest.main()
