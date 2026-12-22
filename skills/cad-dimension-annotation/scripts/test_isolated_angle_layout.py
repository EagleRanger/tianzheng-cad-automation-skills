"""Geometry-only regressions; no drawing or PDF generation."""
import math
import unittest
from unittest.mock import patch
from pathlib import Path
import layout_policy  # install the same geometry dependencies as plan-layout
import numpy as np
from shapely.geometry import box, LineString
import shapely as sh
import isolated_angle_layout as repair


def fake_sheet(*, extra=(), both=False, all_blocked=False, nested=False, turn=0.):
    # The target is a symmetric 30 degree sector. Its letter is at r + 4 + 2.48.
    from types import SimpleNamespace
    h='T'
    project=lambda p:np.array([float(p[0]),-float(p[1])])
    project.twist=turn
    row={'h':h,'Layer':'dim','tt':[{'s':'30.00°'}],'angle':{'center':[0.,0.],'Measurement':math.pi/6},'g':[[1.,2.]]}
    tick=[]
    raw=box(26.,-1.,27.,1.)
    obstacles={'edge':[LineString([(26.5,-5.),(26.5,5.)])],
               'dimension':list(extra),'ticks':tick,'text':[],'coordinate':[]}
    if both:
        obstacles['text'].extend([box(12.9,-2,14.1,2),box(18.,-2,19.,2)])
    if all_blocked:obstacles['edge']=[box(-100,-100,100,100)]
    if nested:obstacles['edge']=[]
    def init(*unused):
        def move(offset,gap):
            x=20+offset
            txt=box(x+gap-.5,-1.,x+gap+.5,1.)
            return txt,LineString([(x,-5.),(x,5.)]),box(x-.1,4.9,x+.1,5.1)
        return move,2.975,20,4,2.48,3.
    scene=SimpleNamespace(code='sheet',frame=box(-100,-100,100,100),scale=1.,
        rows={h:row},glyphs={h:(raw,.127,[])},reserved=[],project=project,
        obstacles=lambda h,env:{name:sh.STRtree(v) for name,v in obstacles.items()})
    return row,scene,init


class IsolatedAngles(unittest.TestCase):
    def solve(self,**kwargs):
        row,page,init=fake_sheet(**kwargs)
        with patch.object(repair,'_geometry',init):
            move,log=repair._solve(row,[page])
        self.assertEqual(len(page.reserved),int(move is not None))
        if move:
            self.assertEqual(move['before'],row['g'])
            self.assertEqual(move['h'],'T')
            self.assertEqual(abs(move['normal']),2.48)
        return move,log

    def test_opposite_before_pulling_out(self):
        move,log=self.solve()
        self.assertEqual((move['offset'],log['mode']),(-4,'opposite'))
        self.assertEqual(len(log['trials']),1)

    def test_pull_out_only_if_opposite_blocked(self):
        move,log=self.solve(both=True)
        self.assertEqual(log['mode'],'farther')
        self.assertGreater(move['offset'],4)
        self.assertEqual(move['normal'],2.48)

    def test_infeasible_never_forces_an_edit(self):
        move,log=self.solve(all_blocked=True)
        self.assertIsNone(move)
        self.assertEqual(log['state'],'needs_local_review')

    def test_clear_target_is_untouched(self):
        move,log=self.solve(nested=True)
        self.assertIsNone(move)
        self.assertEqual(log['state'],'unchanged')

    def test_no_accidental_overwrite_from_optional_planning(self):
        native={'annotations':[{'h':'X','angle':{'pavingText':True}},{'h':'Y','angle':{'text':[0,0]}}],
                'model':[{'h':'E','Layer':'01-广场'}]}
        report={'affected_contacts':[{'handle':'X','edge':'E','role':'road_or_paving_edge'},
                                      {'handle':'Y','role':'dimension'}]}
        self.assertEqual(repair.conflict_handles(native,report),['Y'])
        self.assertEqual(repair.conflict_handles(native,report,{'X'}),[])
        with patch.object(repair,'recommend',side_effect=ValueError('missing ink')):
            result=repair.suggest(native,{},Path('.'),report)
        self.assertEqual(result['commands'],[])
        self.assertFalse(result['write'])
        self.assertEqual(len(report['affected_contacts']),2)

    def test_keeps_other_sheet_protected(self):
        row,page,init=fake_sheet()
        _,other,_=fake_sheet(both=True)
        with patch.object(repair,'_geometry',init):
            move,log=repair._solve(row,[page,other])
        self.assertEqual(log['mode'],'farther')
        self.assertEqual(len(other.reserved),1)
        self.assertEqual(move['h'],'T')

    def test_two_angle_readback_preserves_neighbour_and_real_reading(self):
        import copy
        from plan_layout import verify
        def item(h,x):
            arc=dict(first=[x+3,-4],last=[x+3,4],center=[x,0],arc=[x+8,0],
                     text=[x+10.48,0],Measurement=2*math.atan2(4,3))
            return dict(h=h,angle=arc,g=[arc[k] for k in ('first','last','center','arc','text')],
                        tt=[dict(s='106.26°',Rotation=math.pi/2,height=2.975,
                                 b=[x+9.48,-4,x+11.48,4])])
        base=dict(view=[],model=[],annotations=[item('A',0),item('B',40),item('C',80)])
        desired=copy.deepcopy(base);desired['sha256']='new'
        commands=[]
        for obj in desired['annotations'][:2]:
            obj['angle']['arc'][0]+=1
            obj['angle']['text'][0]+=1
            obj['tt'][0]['b'][0]+=1
            obj['tt'][0]['b'][2]+=1
            commands.append(dict(isolated=True,h=obj['h'],kind='angle',offset=4.,normal=2.48))
        links=dict(hatch=[],north=[],paper=[],LineWeightDisplay=False)
        self.assertEqual(verify(base,desired,commands,links,links)['unchanged'],1)
        dirty=copy.deepcopy(desired)
        dirty['annotations'][2]['g'][0][0]+=.1
        with self.assertRaisesRegex(ValueError,'unplanned change'):
            verify(base,dirty,commands,links,links)
        dirty=copy.deepcopy(desired)
        dirty['annotations'][1]['tt'][0]['Rotation']+=math.pi
        with self.assertRaisesRegex(ValueError,'isolated angle changed'):
            verify(base,dirty,commands,links,links)

    def test_duplicate_or_mixed_targets_rejected(self):
        with self.assertRaises(ValueError):
            repair.plan_only({'isolated_angles':['T','T']},{})
        with self.assertRaises(ValueError):
            repair.plan_only({'isolated_angles':['T'],'angle_runs':[{'run':['A']}]},{})

    def test_mixed_projections_need_review(self):
        row,page,init=fake_sheet()
        _,other,_=fake_sheet(turn=.3)
        with self.assertRaisesRegex(ValueError,'mixed projection'),patch.object(repair,'_geometry',init):
            repair._solve(row,[page,other])

    def test_search_does_not_step_over_tight_window(self):
        def inspect(offset,gap):
            return ('',{},[]) if 4.314<offset<4.327 else ('occupied',{'deficit':abs(offset-4.32)-.007},[])
        values=list(repair._search(4.,1.,.5,2.48,inspect,.5))
        self.assertEqual(len([v for v in values if not v[1]]),1)


if __name__=='__main__':unittest.main()
