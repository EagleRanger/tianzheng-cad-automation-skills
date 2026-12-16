import json,math,sys,unittest,tempfile
from pathlib import Path
import grid_dimensions as grid
from grid_plan import light_range
from radius_text_spacing import project_reference,target
from joint_body_layout import bind,retain_bodies,hashfile

class RegionalRules(unittest.TestCase):
    def test_range_requires_an_approved_role_and_all_prints(self):
        obj={"Layer":"extent"}
        opts={"range_overprint":{"layers":["extent"]},"axis":[],"edges":[]}
        win=[{"h":"1","frozen":[]},{"h":"2","frozen":[]}]
        self.assertFalse(light_range(obj,opts,'x',win))
        sty=dict(confirmed=True,gray=.702,pen_mm=.70)
        obj['effective_print_by_view']={'1':sty,'2':sty}
        self.assertTrue(light_range(obj,opts,'x',win))
        self.assertFalse(light_range(dict(obj,role="road_edge"),opts,'x',win))
        self.assertFalse(light_range(obj,dict(opts,edges=['extent']),'x',win))
        for bad in (None,dict(sty,gray=.15),dict(sty,pen_mm=1.),dict(sty,confirmed=False)):
            obj["effective_print_by_view"]["2"]=bad
            self.assertFalse(light_range(obj,opts,'x',win))

    def test_measured_clearance_belongs_only_to_its_project(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);s=p/".project-reasoning";s.mkdir()
            (s/"cad-approved-scope.json").write_text(json.dumps(dict(project_id="test",sheets=["CaseA"])))
            ref=dict(baseline_gap_mm=1.04125,digit_advances_mm=[2.003048],baseline_ref="source",digit_ref="measured")
            profile=s/"cad-dimension-standards.json"
            profile.write_text(json.dumps(dict(project_id="test",measured_target_mm=5.047346,spacing=ref)))
            self.assertAlmostEqual(target(project_reference(p/'prints',['CaseA']))['target_gap_mm'],5.047346)
            with self.assertRaises(ValueError):project_reference(p,['CaseB'])
            with self.assertRaises(ValueError):
                profile.write_text(json.dumps(dict(project_id="test",measured_target_mm=1.,spacing=ref)))
                project_reference(p)
            profile.write_text(json.dumps(dict(project_id="not_this_project",measured_target_mm=5.047346,spacing=ref)))
            with self.assertRaises(ValueError):project_reference(p)

    def test_retained_body_is_not_the_arc_control(self):
        with tempfile.TemporaryDirectory() as path:
            f=Path(path)/'native.json'
            geom=dict(center=[0,0],first=[3,-4],last=[3,4],arc=[6,8],Measurement=2*math.atan2(4,3),text=[10,0])
            data=dict(status="READ",sha256='a'*64,view=[dict(h="V",TwistAngle=0,CustomScale=2)],
                      annotations=[dict(h="A",angle=geom,tt=[dict(s='106.26°',height=1.4875)])])
            f.write_text(json.dumps(data))
            job=dict(native_file=str(f),native_sha256=hashfile(f),sha256=data["sha256"],view="V",height_mm=2.975,
                     gap_mm=2.48,retained_bands=["A"],side=1)
            row=retain_bodies(job)['proposals'][0]
            self.assertEqual(row['arc_point'],[6,8])
            self.assertEqual(row['mid'][:2],[10,0])
            self.assertAlmostEqual(row['along_mm'],0.)
            self.assertAlmostEqual(row['text'][0],11.24)
            self.assertEqual(row['native']['Dimtmove'],2)
            with self.assertRaises(ValueError):retain_bodies(dict(job,side=-1))
            with self.assertRaises(ValueError):retain_bodies(dict(job,sha256='b'*64))

    def test_radius_must_not_be_on_opposite_arc(self):
        a=dict(kind="arc",h="L",i=0,a=[3,-4],z=[3,4],c=[0,0],mid=[5,0],r=5,deg=math.degrees(2*math.atan2(4,3)))
        t=dict(kind="dim",h="D",c=a["c"],a=a["a"],z=a["z"],value=a["deg"])
        r=dict(kind="TDbRadiusDim",h="R",text="R5000",g=[[0,0],[10,0],[5,0],[9,1]])
        self.assertEqual(list(bind([a,t,r])),['L:0'])
        r['g'][2]=[-5,0]
        with self.assertRaises(ValueError):bind([a,t,r])
