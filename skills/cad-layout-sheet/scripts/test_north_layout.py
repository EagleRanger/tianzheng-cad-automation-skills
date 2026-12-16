import copy, math, os, sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import north_layout as n
import numpy as np
from shapely.geometry import box

class NorthPlacement(unittest.TestCase):
    def test_zero_does_not_inherit_offset(self):
        self.assertTrue(np.allclose(n.place_word(n.bearing(0),np.array([-3.,16.]),None,None),[3.,0.]))
        self.assertTrue(np.allclose(n.place_word(n.bearing(0),np.array([0.,16.]),None,None),[0.,0.]))
    def test_opposite_sides(self):
        for side in (1,-1):
            for degrees in (12,25.62,45):
                ray=n.bearing(-side*math.radians(degrees));v=ray*16
                d=n.place_word(ray,v,None,(box(-.6,-1,.6,1),box(-.5,-.7,.5,.7)))
                self.assertGreater(d[0]*side,0)
                self.assertAlmostEqual(np.linalg.norm(v+d),16)
    def test_clear_word_stays(self):
        for degrees in (-25,25):
            ray=n.bearing(math.radians(degrees))
            self.assertTrue(np.allclose(n.place_word(ray,ray*16,None,(box(0,0,1,1),box(4,4,5,5))),0))
    def test_never_cross_unrelated_words(self):
        with self.assertRaises(ValueError):
            n.place_word(n.bearing(-.45),np.array([7.,14.]),None,(box(-2,-2,2,2),box(-100,-100,100,100)))
    def test_real_revision(self):
        if not os.environ.get('NORTH_LAYOUT_CASE'):self.skipTest('local native prints required')
        p=Path(os.environ['NORTH_LAYOUT_CASE'])
        for folder,proof,side in [('原稿样式','原页绑定.json',-1),('东北针轴基线','东北针轴基线/proof.json',1),('东北基线','东北基线/proof.json',0)]:
            raw=n.load(p/folder/'native.json');pf=n.load(p/proof)
            c=next(o['code']for o in pf['pages']if o['code'].endswith('02-205'))
            cmd,rows=n.plan(raw,n.clip_print(pf,[c]))
            item=cmd[0]
            if side:self.assertGreater((item['word'][0]-item['before'][2][0])*side,0)
            else:self.assertIsNone(item['word'])
            with self.assertRaises(ValueError):n.plan(raw,dict(pf,sha256='wrong'))
            changed=copy.deepcopy(raw)
            next(v for v in changed["rows"]if v['h']==item["vp"])['vp']['TwistAngle']=0
            with self.assertRaises(ValueError):n.plan(changed,n.clip_print(pf,[c]))
            missing=copy.deepcopy(raw)
            missing['rows']=[r for r in missing['rows'] if r['h']!=item['axis']]
            with self.assertRaises(ValueError):n.plan(missing,n.clip_print(pf,[c]))
if __name__=='__main__':unittest.main()
