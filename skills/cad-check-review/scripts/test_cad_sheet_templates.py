import copy
import unittest

from cad_sheet_template import audit, catalogue_positions, compact_cards, library, link_delta, plan_card, render_sheet
from cad_project_assembly import FAMILIES


class PaperTemplateTests(unittest.TestCase):
    def test_long_lived_reader_refreshes_a_changed_source(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import cad_sheet_template as templates
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"frames.json"
            path.write_text(json.dumps({"value":1}),encoding="utf8")
            with patch.object(templates,"TEMPLATES",path):
                prior=templates.library()
                self.assertIs(templates.library(),prior)
                next_file=path.with_suffix(".new")
                next_file.write_text(json.dumps({"value":2}),encoding="utf8")
                next_file.replace(path)
                self.assertEqual(templates.library()["value"],2)
                self.assertEqual(prior["value"],1)

    def test_every_assembled_family_has_its_template(self):
        self.assertEqual(set(FAMILIES),set(library()["families"]))
        for family in FAMILIES:
            self.assertTrue(render_sheet(dict(family=family,code="A",title=library()["families"][family]["title"]))["check"])

    def test_no_foreign_datum_or_unit(self):
        card=render_sheet(dict(family="vertical",title="竖向索引图",code="V"))
        self.assertIsNone(card["notes"]["elevation"]["text"])
        self.assertIsNone(card["notes"]["coordinate"]["text"])
        self.assertIn("elevation_datum",card["needs_basis"])
        self.assertIn("detail_index",card["annotation_roles"]["required_if_present"])
        local=dict(frame_parameters={"elevation_datum":"本地高程基准","elevation_unit":"m","level_surface":"路面完成面",
                                     "basis_refs":{"elevation":"项目技术说明"}})
        card=render_sheet(dict(family="vertical",title="竖向定位图",code="V",**local))
        self.assertIn("本地高程基准",card["notes"]["elevation"]["text"])
        self.assertNotIn("detail_index",card["annotation_roles"]["required_if_present"])

    def test_note_comes_from_grid_and_actual_view_scale(self):
        sheet=dict(family="dimensions",code="D",sheet_id="one",title="入口台阶网格定位图",
                   frame_profile="yangqi_a3_landscape",paper_mm=[420,297],
                   drawing_views=[dict(title="网格定位图",scale="1:300"),dict(title="断面图",scale="1:200")])
        project=dict(grid_x=2,grid_y=3,grid_unit="m",basis_refs={"grid":"当前网格"})
        card=render_sheet(sheet,project)
        values={"note.grid":"注：网格以2m×3m规格表示","view.1.scale":"1:200"}
        obs=dict(dwg_sha256="a"*64,source="同版出图",sheet_id="one",scope=list(values),readback=values)
        self.assertEqual(audit(sheet,card,obs)["status"],"SAMPLED_FIELDS_MATCH")
        self.assertEqual(card["frame"]["cells"]["code"],[77,0,120,6])
        values["view.1.scale"]="1:300"
        self.assertEqual(audit(sheet,card,obs)["different"],["view.1.scale"])
        with self.assertRaises(ValueError): render_sheet({**sheet,"paper_mm":[594,420]},project)
        self.assertIn("grid_y",render_sheet(sheet,{**project,"grid_y":0})["needs_basis"])

    def test_separate_and_combined_mature_sheet_names(self):
        card=render_sheet(dict(family="dimensions",title="入口台阶尺寸竖向图",code="B30",dimension_mode="全量"))
        self.assertEqual(set(card["annotation_roles"]["families"]),{"dimension","vertical"})
        self.assertIn("grid",card["annotation_roles"]["forbidden"])
        self.assertNotIn("grid",card["notes"])
        self.assertIn("elevation",card["notes"])
        pure=render_sheet(dict(family="dimensions",title="B区尺寸平面图（1/9）",code="B20",dimension_mode="全量"))
        self.assertNotIn("coordinate",pure["annotation_roles"]["required_if_present"])
        self.assertNotIn("grid",pure["notes"])
        self.assertIn("grid",render_sheet(dict(family="dimensions",title="湿地网格图（1/4）",code="201"))["notes"])

    def test_glyphs_not_any_index_and_paper_space(self):
        full=render_sheet(dict(family="dimensions",title="网格尺寸定位图",code="D",dimension_mode="全量",forbidden=["navigation_index"]))
        self.assertIn("included_angle_deg",full["annotation_roles"]["required_if_present"])
        self.assertIn("navigation_index",full["annotation_roles"]["forbidden"])
        light=render_sheet(dict(family="dimensions",title="网格尺寸定位图",code="D",dimension_mode="轻量"))
        self.assertIn("radius",light["annotation_roles"]["forbidden"])
        nav=dict(family="division",title="分幅索引图",code="Z")
        for name,space in (("yangqi_overview_coverage","model"),("nanyang_paper_coverage","paper")):
            self.assertEqual(render_sheet({**nav,"stroke_profile":name,"stroke_space":space})["stroke"]["space"],space)
        for sel in ({"stroke_profile":"yangqi_model_guide"},{"stroke_profile":"nanyang_paper_coverage","stroke_space":"model"}):
            with self.assertRaises(ValueError):render_sheet({**nav,**sel})

    def test_two_views_use_their_own_unit(self):
        card=render_sheet(dict(family="dimensions",title="尺寸定位图",code="D",dimension_mode="全量",
                              drawing_views=[dict(title="总平面图",family="overview",scale="1:500",extra_note_ids=["dimension_unit"]),
                              dict(title="构造详图",family="detail",scale="1:20",
                                   frame_parameters={"dimension_unit":"mm","basis_refs":{"dimension_unit":"详图说明"}})]),
                         {"dimension_unit":"m","basis_refs":{"dimension_unit":"总图说明"}})
        a,b=card["drawing_views"]
        self.assertEqual(a["notes"]["dimension_unit"]["text"],"尺寸单位为m。")
        self.assertEqual(b["notes"]["dimension_unit"]["text"],"尺寸单位为mm。")

    def test_reorder_renumber_and_existing_reference_contract(self):
        a=dict(sheet_id="a",code="D1",title="网格图",series_id="X",book="设计")
        b=dict(sheet_id="b",code="D2",title="网格图",series_id="X",book="设计")
        z=dict(sheet_id="z",code="Z",title="索引图",references=["D1"],book="设计")
        old=[z,a,b]
        new=[z,b,{**a,"code":"D3"}]
        result={v["sheet_id"]:v for v in link_delta(old,new)}
        self.assertEqual(result["a"]["inbound_pages"],["z"])
        self.assertEqual(result["z"]["unresolved_references"],["D1"])
        self.assertNotIn("本页图签图号",result["b"]["check"])
        pos=catalogue_positions(new)["a"]
        self.assertEqual((pos["series_position"],pos["ordinal"],pos["pdf_order"]),([2,2],3,3))
        new[0]={**z,"references":["D3"]}
        self.assertFalse(any(v["unresolved_references"] for v in link_delta(old,new)))
        self.assertEqual(link_delta(old,old),[])

    def test_ambiguous_links_and_immutable_book_sources(self):
        a=dict(sheet_id="A",book="甲",code="BZ01",source="A.pdf",source_page=1)
        b={**a,"source":"B.pdf","book":"乙","sheet_id":"B"}
        z=dict(sheet_id="Z",book="丙",code="Z",references=[{"code":"BZ01","source":"B.pdf","source_page":1}])
        self.assertEqual(link_delta([a,b,z],[a,b,z]),[])
        changes=link_delta([a,b,z],[a,b,{**z,"references":["BZ01"]}])
        self.assertEqual(changes[0]["unresolved_references"],["BZ01"])

    def test_layout_cards_are_retrieved_without_other_pages(self):
        a=render_sheet(dict(family="dimensions",code="D1",title="网格尺寸定位图（1/2）",dimension_mode="全量"))
        b=copy.deepcopy(a);b["id"]="two";b["fields"]={**b["fields"],"code":"D2","title":"网格尺寸定位图（2/2）"}
        a["catalogue"]={};b["catalogue"]={}
        versions,pages=compact_cards({a["id"]:a,"two":b})
        self.assertEqual(len(versions),1)
        resolved=plan_card({"sheet_template_definitions":versions,"sheet_templates":pages},"two")
        self.assertEqual(resolved["annotation_roles"]["title"],b["fields"]["title"])
        self.assertEqual(resolved["fields"]["code"],"D2")
        self.assertNotIn("sheet_templates",resolved)


if __name__=="__main__":
    unittest.main()
