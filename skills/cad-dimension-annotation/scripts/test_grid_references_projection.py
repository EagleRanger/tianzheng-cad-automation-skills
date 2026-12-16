"""No CAD process. Exercise the actual staging, planner and paper projection."""
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import grid_dimensions as grid
import grid_references as refs
import grid_projection as proj
import grid_host

def window(twist=0.,target=(5.,10.),view=(2.,-3.)):
    return dict(dir=[0,0,1],TwistAngle=twist,CustomScale=2.5,view=list(view),target=list(target),
                paper=[220.,150.],On=True,Locked=True,Width=360.,Height=226.,frozen=[])

def fixture(views):
    # Synthetic 2 m wide lane with a 40 m baseline in paper view, not a project survey.
    v=views[0]
    a=proj.angle(v)
    c,s=math.cos(a),math.sin(a)
    cx,cy=proj.center(v)
    def vertex(x,y):
        return dict(p=[cx+x*c+y*s,cy-x*s+y*c],b=0)
    def line(i,y):
        return dict(h=str(i),Layer='edge' if i else 'axis',Closed=False,v=[vertex(-20.,y),vertex(20.,y)])
    return grid.Plan(dict(view=views,plots=[dict(code=str(i)) for i in range(len(views))],
        layers=['axis','edge','定位-尺寸'],model=[line(i,y)for i,y in enumerate([0.,1.,-1.])],annotations=[],
        samples=[dict(rx='TDbDimension2',h='A',Layer='定位-尺寸',scale=.4,dimtxt=1.2,dimscale=1.,grips=[0]*5),
                 dict(rx='AcDbAlignedDimension',h='B',Layer='定位-尺寸',scale=1.2,style='fixture')]),
        dict(axis=['axis'],edges=['edge'],bounds=[]))

class Projection(unittest.TestCase):
    def test_same_set_scale_transfer_and_no_foreign_destination(self):
        from grid_plan import reference_dimensions
        donor=dict(Layer='尺寸母样',grips=[0]*5,scale=.5,dimtxt=1.4875,dimscale=1.,h='D',rx='TDbDimension2')
        src=dict(rx='AcDbAlignedDimension',Layer=donor['Layer'],style='tested',scale=1.4875)
        angle=dict(src,rx='AcDb3PointAngularDimension')
        result=reference_dimensions(dict(samples=[donor,src,angle]),2.5)
        self.assertAlmostEqual(result['paper'],2.975)
        self.assertAlmostEqual(result['model'],1.19)
        for wrong in [dict(angle,Layer='other'),dict(angle,style='new'),dict(angle,text='override')]:
            with self.assertRaises(ValueError):reference_dimensions(dict(samples=[donor,src,wrong]),2.5)
        p=fixture([window()])
        for layers in [['$0$定位-尺寸-N04'],['xref|定位-尺寸'],['定位-尺寸-A','定位-尺寸-B']]:
            p.layers=layers
            with self.assertRaisesRegex(ValueError,'未能唯一'):p.item('length',p.all[0])
    def test_preflight_collects_without_partial_writes(self):
        p=fixture([window()])
        p.layers=['$0$定位-尺寸-N04']
        with patch.object(p,'fits',return_value=False),patch.object(p,'item') as writer:
            with self.assertRaisesRegex(ValueError,'无清晰可用'):p.continuous(require_coordinates=True)
            writer.assert_not_called()
        self.assertEqual(p.preflight_issues['unbound_layers'],['尺寸','坐标'])
        self.assertEqual(p.preflight_issues['no_position'][0]['handle'],'0')
    def test_eccentric_width_and_single_edge(self):
        import grid_plan as gp
        plan=fixture([window(.447184894)])
        data=plan.data
        data['model'][0]['v']=[dict(p=plan.world([x,-.5]),b=0) for x in (-50,50)]
        offset=grid.Plan(data,plan.options)
        a,b=offset.section_sides(np.array([0.,-.5]),np.array([0.,1.]))
        np.testing.assert_allclose([a,b],[3.,2.],atol=1e-6)
        width=next(m for m in offset.continuous() if m['kind']=='width')
        np.testing.assert_allclose(sorted([offset.xy(width[k])[1]for k in ('a','b')]),[-2.5,2.5],atol=1e-6)
        self.assertAlmostEqual(width['expected'],2.)
        data['model'].pop()
        partial=grid.Plan(data,plan.options)
        self.assertEqual([m['kind']for m in partial.continuous()],['length'])
        self.assertEqual(partial.unresolved[0]['kind'],'width')
        arc=gp.Part('test',1,np.array([0.,0.]),np.array([5.,1.]),.08)
        np.testing.assert_allclose(arc.at(np.float64(.45)),arc.at(.45))
        for station in [True,np.float64(-.01),np.nan,1.01]:
            with self.assertRaises(ValueError):arc.at(station)

    def test_rotated_window_edges(self):
        v=dict(window(math.pi/4,(0.,0.),(0.,0.)),h='VIEW')
        def note(h,y):
            return dict(h=h,Visible=True,IsFrozen=False,IsOff=False,IsPlottable=True,Layer='test',
                        tt=[dict(s=h,b=[44.,y-.5,46.,y+.5],Rotation=0.,Height=1.)])
        native=dict(status='READ',view=[v],annotations=[note('IN',-45.),note('OUT',45.)])
        r=grid.native_overlap_check(native,['IN','OUT'])
        self.assertEqual(r['missing'],['OUT'])
        self.assertEqual(r['visible'],{'VIEW':1})
    def test_round_trip_and_ink(self):
        for a in (0.,.44718489406357337,-.75,math.pi/2,math.tau):
            v=window(a)
            plan=fixture([v])
            pdf=proj.pdf(v,[10.,10.,430.,307.])
            p=proj.center(v)
            np.testing.assert_allclose(pdf(p),[210.,157.],atol=1e-8)
            np.testing.assert_allclose(pdf([v['target'][0]+4,v['target'][1]]),
                [210+10*math.cos(a)-5,157-10*math.sin(a)-7.5],atol=1e-8)
            for delta in ([33.,-23.],[-3.,1.]):
                np.testing.assert_allclose(plan.xy(plan.world(delta)),delta,atol=1e-8)
            marks=plan.continuous()
            self.assertEqual({m['kind']for m in marks},{'width','length'})
            self.assertAlmostEqual(plan.widths['0'],2.)
            for m in marks:
                if m['kind']=='length':
                    self.assertAlmostEqual(m['expected'],40.)
                    self.assertAlmostEqual(math.sin(m['rotation']+a),0.)
                else:self.assertAlmostEqual(m['expected'],2.)
    def test_reject_unverified_projections(self):
        for bad in [dict(dir=[1,0,0]),dict(PerspectiveOn=True),dict(NonRectClipOn=True),
                    dict(TwistAngle=float('nan')),dict(CustomScale=0),dict(On=False),dict(Locked=False),
                    dict(TwistAngle=.1),dict(CustomScale=5.)]:
            with self.subTest(bad=bad),self.assertRaises(ValueError):fixture([window(),dict(window(),**bad)])

class Staging(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.root=Path(d.name).resolve()
        self.base=self.root/'src';(self.base/'测绘').mkdir(parents=True)
        self.src=self.base/'source.dwg';self.src.write_bytes(b'input')
        self.sub=self.base/'测绘'/'survey.dwg';self.sub.write_bytes(b'dwg')
        self.pic=self.base/'image.png';self.pic.write_bytes(b'png')
        self.key=grid.sha(self.src)
    def collect(self,paths=None):
        return refs.Dependencies(self.src,self.key,reader=lambda p:{
            'references':(paths if paths is not None else ['./测绘/survey.dwg','image.png']) if p==self.src else ['../image.png']})
    def test_stages_and_resume(self):
        deps=self.collect()
        self.assertEqual(set(deps.files),{'测绘/survey.dwg','image.png'})
        with patch.object(grid_host,'run_private') as host:
            for stage in grid.STEPS:
                folder=self.root/stage
                ack=grid_host.run_stage(self.src,folder,'zone',references=deps,stage_only=True)
                self.assertEqual(ack['relative_dependencies'],deps.files)
                deps.validate_prior(folder)
            host.assert_not_called()
        (folder/'image.png').write_bytes(b'other')
        with self.assertRaises(ValueError):deps.validate_prior(folder)
        with self.assertRaises(ValueError):deps.stage(folder)
        self.assertEqual((folder/'image.png').read_bytes(),b'other')
        self.pic.write_bytes(b'new version')
        with self.assertRaises(ValueError):deps.confirm()
    def test_gate_before_host(self):
        for i,path in enumerate(['../escaped.dwg','input.dwg','missing.tif','source.dwg','bad.scr']):
            with self.subTest(path=path),patch.object(grid_host,'run_private') as host:
                with self.assertRaises(ValueError):
                    grid_host.run_stage(self.src,self.root/str(i),'zone',references=self.collect([path]))
                host.assert_not_called()
    def test_bound_manifest(self):
        doc=self.root/'doc.json';grid.write(doc,dict(source_sha256=self.key,relative_dependencies={}))
        with self.assertRaises(ValueError):refs.Dependencies(self.src,'another',doc)
        with self.assertRaises(ValueError):
            refs.Dependencies(self.src,self.key,doc,reader=lambda p:dict(references=['image.png'])).confirm()
