import unittest
from dimension_coverage import audit


class DimensionCoverageTests(unittest.TestCase):
    def setUp(self):
        a=dict(root="axis",segment="s",role="length",controls=[dict(id="a",xy=[0,0]),dict(id="q",xy=[2,0])])
        b=dict(a,controls=[dict(id="q",xy=[2,0]),dict(id="b",xy=[4,0])])
        self.snapshot=dict(drawing_sha256="a"*64,native_sha256="a"*64,geometry_sha256="a"*64,effective_base="current insert",scope="two controls",xy_tolerance=.001,
            requirements=[dict(k,state="active",basis="design",views=["grid"]) for k in (a,b)],
            dimensions=[dict(a,handle="one",binding_evidence="native",visible_views=["grid"],native_semantics_verified=True)])
    def test_equal_lengths_do_not_cover_another_interval(self):
        r=audit(self.snapshot);self.assertEqual((r["matched"],len(r["missing"])),(1,1))
    def test_duplicate_wrong_ends_and_unknown(self):
        m=self.snapshot["dimensions"][0];self.snapshot["dimensions"] += [
            dict(m,handle="two",controls=m["controls"][::-1]),dict(m,handle="shifted",controls=[dict(id="a",xy=[1,0]),m["controls"][1]]),
            dict(m,handle="unknown",binding_evidence=None)]
        r=audit(self.snapshot);self.assertEqual(len(r["duplicates"]),1);self.assertEqual(len(r["invalid"]),1);self.assertEqual(len(r["pending"]),1)
    def test_native_angle_is_not_arc_length_and_width_is_scaled(self):
        ref=self.snapshot["requirements"][0]
        actual=self.snapshot["dimensions"][0]
        for kind,geometry,value in (("cross_width",dict(points=[[0,0],[0,2.5]],length_factor=1000),2500),
                                   ("station_length",dict(route="A",stations=[24,27]),3),
                                   ("included_angle_deg",dict(points=[[0,0],[2,0]],bulge=-1),180),
                                   ("radius",dict(points=[[0,0],[2,0]],bulge=-1),1)):
            ref["measurement"]=dict(geometry,kind=kind,display_tolerance=1e-7)
            actual["display_measure"]=dict(kind=kind,value=value)
            self.assertEqual(audit(self.snapshot)["matched"],1)
            actual["display_measure"]["kind"]="arc_length"
            self.assertEqual(audit(self.snapshot)["matched"],0)

    def test_depth_is_explicit_and_arc_roles_do_not_cover_one_another(self):
        from dimension_coverage import depth_worklist,audit_depth
        from sheet_annotation_roles import classify,sheet_policy
        feature=dict(source="design",segment=0,kind="arc",views=["A"])
        self.assertEqual(depth_worklist("light",[feature]),[])
        full=depth_worklist("full",[feature])
        self.assertEqual({x[-1] for x in full},{"radius","arc_length","included_angle_deg"})
        snap=dict(self.snapshot,mode="full",features=[feature],sheet_titles={"A":"网格尺寸定位图"},
                  required_sheets=["A"],complete_source_sheets=["A"],
                  observed=[dict(view="A",source="design",segment=0,role="radius",verified=True,evidence="native",handle="r")])
        result=audit_depth(snap)
        self.assertFalse(result["scope_covered"])
        self.assertEqual({x[-1] for x in result["missing"]},{"arc_length","included_angle_deg"})
        self.assertEqual(set(classify("某地竖向索引图（2/3）")),{"vertical","detail_index"})
        self.assertEqual(sheet_policy("某地网格尺寸定位图")["status"],"unresolved_depth")

    def test_declared_sheet_and_direct_instruction(self):
        from sheet_annotation_roles import annotation_request,sheet_policy
        sheet=dict(view="A",title="未命名",families="尺寸定位")
        arc=dict(source="native",segment=0,kind="arc",views=["A"])
        req=dict(sheets=[sheet],features=[arc],mode="full")
        for phrase in ("标半径","半径标注","只标半径","批量标注半径"):
            self.assertEqual(annotation_request(**req,instruction=phrase)["tasks"],[("A","native","0","radius")])
        self.assertEqual(len(annotation_request(**req)["tasks"]),3)
        self.assertEqual(annotation_request(**req,instruction="暂时不要标半径")["status"],"unresolved_instruction")
        self.assertEqual(annotation_request(**req,instruction="半径标得很奇怪")["tasks"],[])
        self.assertEqual(sheet_policy("种植平面图","full",assigned="尺寸")["families"],["dimension"])
        self.assertEqual(annotation_request(sheets=[dict(view="S",families="断面")],features=[
            dict(kind="section_level",source="step",segment="top",views=["S"])],instruction="标高")["tasks"],
            [("S","step","top","section_level")])

    def test_shared_edge_union_is_view_and_control_specific(self):
        from dimension_coverage import shared_edge_omissions
        from sheet_annotation_roles import annotation_request
        features=[dict(kind="arc",source=src,segment=0,views=["A","B"]) for src in ("lower","first","next")]
        proof=dict(view="A",role="included_angle_deg",boundary_evidence="same physical boundary",
                   visible_order_evidence="issued view",independent_control=False,
                   upper_controls=[dict(source="first",segment=0,projected_range=[-.2,.4]),
                                   dict(source="next",segment=0,projected_range=[.4,1.2])])
        features[0]["shared_edge_coverage"]=[proof]
        args=dict(sheets=[dict(view=v,families="尺寸") for v in ("A","B")],features=features,mode="full")
        key=("A","lower","0","included_angle_deg")
        tasks=set(annotation_request(**args)["tasks"])
        self.assertNotIn(key,tasks)
        self.assertIn(("B",*key[1:]),tasks)
        self.assertIn((*key[:3],"radius"),tasks)
        tasks.add(key)
        proof["independent_control"]=True
        self.assertFalse(shared_edge_omissions(tasks,features))
        proof["independent_control"]=False
        proof["upper_controls"][1]["projected_range"][0]=.41
        self.assertFalse(shared_edge_omissions(tasks,features))

    def test_continuous_checks_sources_and_saved_paper(self):
        from dimension_coverage import audit_depth
        version = self.snapshot["drawing_sha256"]
        width = dict(view="A", source="road", segment=1, role="cross_width",
                     verified=True, handle="width", evidence="native")
        short = dict(width, source="paving", role="linear", handle="short")
        paper = dict(drawing_sha256=version, plot_sha256="b"*64, evidence="actual A3",
                     glyphs=True, arrows_extensions=True, neighbours=True, blocking=[{"handles": ["short", "width"]}])
        scope = dict(self.snapshot, mode="full", required_sheets=["A"], complete_source_sheets=["A"],
                     features=[dict(kind="line", source="outer", segment=0, views=["A"]),
                               dict(kind="road_width", source="road", segment=1, views=["A"])],
                     observed=[width, short], continuous_visual={"A": paper})
        result = audit_depth(scope)
        self.assertEqual(result["continuous_missing"], [("A", "outer", "0", "linear")])
        self.assertEqual(result["continuous_reverse"][0]["object"], ("short", 0))
        self.assertEqual(result["continuous_paper_findings"]["A"], paper["blocking"])
        scope["observed"][1] = dict(short, source="outer", segment=0)
        self.assertFalse(audit_depth(scope)["scope_covered"])
        paper["blocking"] = []
        self.assertTrue(audit_depth(scope)["scope_covered"])
        paper["drawing_sha256"] = "d"*64
        self.assertFalse(audit_depth(scope)["scope_covered"])

    def test_stale_snapshot(self):
        self.snapshot["geometry_sha256"]="b"*64
        with self.assertRaises(ValueError):audit(self.snapshot)
