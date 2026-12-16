import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'cad-dimension-annotation/scripts/grid_runtime/deps'))
from viewport_materials import requirements,edits_for_sheet,role,audit_visible
from paving_native import locate
from paving_trend import smooth
import numpy as np
from shapely.geometry import box

class PavingTests(unittest.TestCase):
    def test_both_frozen_and_singleton(self):
        views=[dict(vp=k,title='种植平面图') for k in ['AB','BB']]
        for selected in [views[:1],views]:
            data=dict(views=selected,paving_layers=['石'],frozen={s['vp']:['石','草']for s in selected})
            commands=edits_for_sheet(data,[])
            self.assertEqual(len(commands),len(selected))
            self.assertTrue(all(x['layer']=='石'and not x['to_frozen']for x in commands))
            self.assertEqual(commands,edits_for_sheet(data,commands))
            with self.assertRaises(ValueError):edits_for_sheet(data,[dict(commands[0],to_frozen=True)])
    def test_other_roles(self):
        self.assertFalse(requirements([dict(title='网格尺寸定位图',vp='5')],['p'],{'5':['p']}))
        self.assertFalse(requirements([dict(title='种植详图',vp='5')],['p'],{'5':['p']}))
        self.assertEqual(role('种植总平面索引图'),'planting')
    def test_review_real_part_only(self):
        records={'a':dict(title='绿化平面图',family='planting',viewports=[dict(handle='B',outline=[[0,0],[5,0],[5,5],[0,5]])])}
        paper=dict(layers=[dict(Name='石',IsPlottable=True,IsFrozen=False,IsOff=False)],rows=[dict(h='B',camera=dict(frozen=['石']))])
        rows=[dict(h='E',Layer='石',Visible=True,type='HATCH')]
        run=lambda g:audit_visible(dict(paving_layers=['石']),records,paper,rows,{'E':g})
        self.assertTrue(run(box(1,1,2,2))['issues'])
        self.assertFalse(run(box(8,8,10,10))['issues'])
        paper['rows'][0]['camera']['frozen']=[]
        self.assertFalse(run(box(1,1,2,2))['issues'])
    def test_cyclic_shared_span(self):
        p=np.array([[2.,0,0],[2,2,0],[0,2,0],[0,0,0]])
        self.assertEqual(list(locate(p,p[[3,0,1]],True)),[(3,False)])
        self.assertEqual(list(locate(p,p[[1,0,3]],True)),[(3,True)])
        self.assertFalse(list(locate(p,p[[3,0,1]],False)))
    def test_linear_profile_and_partial_source(self):
        p=np.array([[0.,0.,0],[1.,.02,0],[4.,0,0]])
        samples=np.c_[np.linspace(0,4,30),np.zeros(30)]
        self.assertEqual(smooth(p,samples)['segments'],1)
        with self.assertRaises(ValueError):smooth(p,samples[11:])
if __name__=='__main__':unittest.main()
