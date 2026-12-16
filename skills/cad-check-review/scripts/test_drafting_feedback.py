"""Isolated geometry, notation-layer and graphic-scope regression; no CAD session."""
import json, math, tempfile, hashlib
from pathlib import Path
from annotation_paper_vectors import paper_north_angle,north_label_position,native_style_delta,map_target_delta
from fit_source_edges import fit_run, review_segmentation,native_arc_merge_trial
from cad_sheet_template import check_symbols

def run():
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"cad-dimension-annotation/scripts"))
    from radius_text_spacing import plotted_text_pairs,width_text_above_line
    from annotation_paper_vectors import colour_chain_result
    def glyph(h,y):
        return {"handle":h,"view":"vp","ink_source":"plotted_strokes","paths_mm":[[[1,y],[3,y]]],"stroke_width_mm":.2}
    a,b=glyph("R1",1),glyph("R2",1)
    assert not plotted_text_pairs({"R1":a,"R2":b},[("R1","R2",0)])[0]["readable_spacing"]
    assert plotted_text_pairs({"R1":a,"R2":glyph("R2",3)},[("R1","R2",1)])[0]["readable_spacing"]
    assert width_text_above_line(a,[0,0],[4,0],[.8,1])["within_mother_band"]
    assert not width_text_above_line(glyph("W",-1),[0,0],[4,0],[.8,1])["within_mother_band"]
    donor={"colour_method":"ByLayer","raw_colour":256,"layer_colour":3,"block_inheritance":"none","viewport_override":"none",
           "display_parts":{"needle":"green"},"effective_screen":"green","printed":"black","screen_evidence":"colour-view","plot_evidence":"plot"}
    assert colour_chain_result(donor,dict(donor))["matches"]
    assert not colour_chain_result(donor,dict(donor,colour_method="ByAci",raw_colour=7,effective_screen="white"))["matches"]
    assert not colour_chain_result(donor,dict(donor,screen_evidence="plot"))["matches"]
    angle=paper_north_angle([0,0],[0,2],[-1,1]);assert abs(angle-45)<1e-9
    p=north_label_position([0,0],4,[-1,1]);assert p[0]<0<p[1] and abs(math.hypot(*p)-4)<1e-9
    policy={"symbol_slots":{"n":{"role":"north","native_type":"TDbSymbNorthThumb","layer":"L","required":True}}}
    north={"slot":"n","role":"north","native_type":"TDbSymbNorthThumb","layer":"L","id":"A"}
    assert check_symbols(policy,[north])["status"]=="MATCH"
    assert check_symbols(policy,[north,dict(north,id="B",role="grass",slot="other")])["status"]=="SYMBOL_SCOPE_MISMATCH"
    expect={"a":{"layer":"母样层","effective_colour":"ACI:7"}}
    assert not native_style_delta(expect,[dict(handle="a",**expect["a"])])
    assert native_style_delta(expect,[{"handle":"a","layer":"视口1","effective_colour":"ACI:253"}])["a"]==["layer","effective_colour"]
    frame={"symbol_type":"paired","target_codes":["A","B"]};assert not map_target_delta({"one":frame},[dict(frame,frame="one")])
    assert map_target_delta({"one":frame},[dict(frame,frame="one",target_codes=["A"])])
    a=.8;n=16
    pts=[[(30+(.08 if 0<i<n else 0))*math.cos(a*i/n),(30+(.08 if 0<i<n else 0))*math.sin(a*i/n)] for i in range(n+1)]
    tangents=[[0,1],[-math.sin(.803),math.cos(.803)]]
    trial=fit_run(pts,.22,endpoint_tangents=tangents,curve_intent="curved",endpoint_angle_tolerance_degrees=.22)
    assert trial["primitive_count"]==1 and trial["conservative_sampling_bound_m"]<=.22
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        def ref(name,value):
            p=root/name;p.write_text(json.dumps(value),encoding="utf8");return {"path":str(p),"sha256":hashlib.sha256(p.read_bytes()).hexdigest()}
        drawing=ref("synthetic.dwg","fixture only");digest=drawing["sha256"]
        span={"id":"main","source_kind":"visible_plan_edge","internal_controls":[],"controls_basis":ref("control.json",{"no_required_interior_join":True}),"points":pts,"endpoint_tangents":tangents,"curve_intent":"curved"}
        case={"drawing":drawing,"source":ref("source.json",{"runs":[span]}),"tolerance_m":.22,"endpoint_tolerance_m":.0001,"endpoint_angle_tolerance_degrees":.22}
        def saved(vertices):
            ref_native=ref("native.json",{"drawing_sha256":digest,"status":"READ","curves":[{"h":"A","vertex":vertices}]})
            case.update(native=ref_native,reopen=ref("reopen.json",{"drawing_sha256":digest,"native_sha256":ref_native["sha256"],"reopened":True}),bindings={"main":{"handle":"A","segment_range":[0,len(vertices)-1]}})
            return review_segmentation(case)
        vertices=[[30*math.cos(t),30*math.sin(t),math.tan(.4/4) if t<a else 0.] for t in (0,.4,a)]
        cmp=native_arc_merge_trial(vertices)
        assert cmp and cmp["radial_max_m"]<1e-8 and abs(cmp["radius_m"]-30)<1e-8
        assert native_arc_merge_trial([vertices[0], [vertices[1][0],vertices[1][1],-vertices[1][2]], vertices[2]]) is None
        assert saved(vertices)["runs"][0]["status"]=="SIMPLER_FEASIBLE"
        assert not saved([[v["x"],v["y"],v["bulge"]] for v in trial["vertices"]])["requires_revision"]
        span["internal_controls"]=["real_junction"];case["source"]=ref("source.json",{"runs":[span]})
        try:saved(vertices)
        except ValueError as exc:assert "control" in str(exc)
        else:raise AssertionError("mandatory junction was merged")
    from road_endpoint_contacts import center_contact, reverse
    from road_chain_layout import native_guide_joints
    # A real tangent entering an arc, and an artificial tangent tail ending on the parent.
    branch=[(-2.,0.,0.),(0.,0.,math.tan(math.pi/8)),(4.,4.,0.),(4.,5.,0.)]
    target=[(-1.,5.,0.),(6.,5.,0.)]
    opts=dict(start_index=1,parent_segment=0,half_width_m=.75,internal_controls=[],basis="known connector")
    assert native_arc_merge_trial(branch[1:]) is None
    assert center_contact(branch,target,None)[1]["mode"]=="already_on_target"
    merged,detail,extra=center_contact(branch,target,None,terminal_arc=opts)
    assert len(merged)==3 and not extra and not detail["production_verified"]
    assert abs(detail["radius_m"]-4.1)<1e-8 and merged[-1][:2]==branch[-1][:2]
    assert reverse(center_contact(reverse(branch),target,None,True,terminal_arc=opts)[0])==merged
    for change in (dict(internal_controls=["step"]),dict(half_width_m=5),dict(basis="")):
        try:center_contact(branch,target,None,terminal_arc={**opts,**change})
        except ValueError:pass
        else:raise AssertionError("unsafe terminal refit")
    # Measure guide ends in source direction, even when the middle dimension was created in reverse.
    points=[[0,0],[3,0],[6,0],[9,0]]
    members=[dict(h=h,linear=dict(first=p,last=q,guide=[p[0],d]))
             for h,p,q,d in (("A",points[0],points[1],2),("B",points[2],points[1],-3),("C",points[2],points[3],2))]
    scene=dict(model=[dict(h="road",Closed=False,v=[dict(p=p,b=0) for p in points])],annotations=members)
    joints=native_guide_joints(scene,["A","B","C"],2)
    assert len(joints)==2 and joints[0]["trial"]["guide_xy"]==[4.5,2.]
    assert all(k["gap_mm"]==10. and k["opposite_sides"] for k in joints)
    assert not native_guide_joints(scene,["A","C"],2)
    members[1]["linear"]["guide"]=joints[0]["trial"]["guide_xy"]
    assert not any(k["check_alignment"] for k in native_guide_joints(scene,["A","B","C"],2))
    return {"status":"passed","native_run_compared":False,"one_arc_feasible":True,"fragmented_fixture_rejected":True,
            "mandatory_join_kept":True,"extra_legend_rejected":True,"wrong_layer_and_colour_rejected":True}

if __name__=="__main__":print(json.dumps(run()))
