"""No project documents, CAD instance or model calls required."""
import unittest, math, sys
from pathlib import Path
import numpy as np
from grid_dimensions import angular_binding
from grid_plan import scale_dimensions, reference_dimensions
H=2.975
from grid_plan import vec, bearing, text_positions, crossing_cost
from road_ink_screen import linear_binding, _coordinate_crossings

class GridChecks(unittest.TestCase):
    def test_native_scale_transfer(self):
        for source,factor,effective in ((.3,1,.8925),(.5,.5,2.975)):
            for denom in (100,200,300,500):
                r=scale_dimensions(1000/denom,source,effective,factor)
                self.assertAlmostEqual(r['paper'],2.975)
                self.assertAlmostEqual(r['model'],2.975*denom/1000)
        self.assertAlmostEqual(scale_dimensions(2,.2,.68)['model'],1.7)
        with self.assertRaises(ValueError):scale_dimensions(0,.5,1.4)

    def test_measured_mother_wins_over_shrunken_copy(self):
        source=dict(h="c1",rx="TDbDimension2",Layer="尺寸",grips=[{}]*5,scale=.5,dimtxt=1.4875,dimscale=1.)
        shrunk=dict(source,h="c2",scale=.32,dimtxt=.952)
        sibling=dict(h="a",rx="AcDbAlignedDimension",Layer="尺寸",scale=1.4875,style="source")
        self.assertEqual(reference_dimensions(dict(samples=[shrunk,source,sibling]),2.)['reference'],'c1')
        with self.assertRaises(ValueError):
            reference_dimensions(dict(samples=[source,dict(source,h="c3",dimtxt=1.7),sibling]),2.)

    def test_rotated_reversed_reflected_and_short(self):
        for offset in (0,1.4,3.12,4.8):
            for sense in (-1,1):
                for opening in (.08,.9,1.8):
                    for side in (-1,1):
                        c=np.array([1942.155,1357.56])
                        a=c+vec(offset-sense*opening/2)*39
                        b=c+vec(offset+sense*opening/2)*39
                        g=c+vec(offset)*31
                        original=c+vec(offset)*(31+side*2.5)
                        self.assertTrue(angular_binding(a,b,c,g,original,H)["inside"])
                        for drift in (-.45,.45):
                            label=c+vec(offset+sense*drift/31)*(31+side*2.5)
                            self.assertFalse(angular_binding(a,b,c,g,label,H)["inside"])

    def test_two_sides_only(self):
        c=np.array([10.,20.]);a=np.array([17.,19.]);b=np.array([17.,21.])
        g=np.array([20.,20.])
        for p in text_positions(g,[0,1],H):
            self.assertTrue(angular_binding(a,b,c,g,p,H)['inside'])
        self.assertFalse(angular_binding(a,b,c,g,g+[3.38,0],H)['inside'])
        for p in text_positions(np.array([5.,3.]),[1,0],H):
            self.assertTrue(linear_binding([0.,0.],[10.,0.],[0.,3.],p,H)['inside'])
            self.assertFalse(linear_binding([0.,0.],[10.,0.],[0.,3.],p+[.1,0],H)['inside'])
        with self.assertRaises(ValueError):
            angular_binding(a,b,c,c,g,H)

    def test_wangqiao_angular_regression(self):
        a,b=[1532.700611389,1346.98851831],[1538.82569519,1349.2342041]
        c,g=[1555.730298243,1293.65118839],[1535.652561726,1351.75695789]
        def inspect(x,y):return angular_binding(a,b,c,g,[x,y],1.4875,reference=1.24)
        self.assertTrue(inspect(1534.141261750,1352.53505291)['inside'])
        for point in [(1534.994953542,1350.206617737),  # wrong approved side
                      (1541.344953541,1352.03661774),   # clear ink, unbound
                      (1539.290926132,1351.60132345)]:  # same gap, past the end
            self.assertFalse(inspect(*point)['inside'])

    def test_short_dimension_pair_does_not_allow_sliding_or_long_text_lift(self):
        from road_ink_screen import short_dimension
        for factor in (.25,.5,1.,2.):
            h=H*factor
            a,b,g=[np.array(p)*factor for p in ([0.,0.],[6.396,0.],[0.,9.884])]
            for side in (-1,1):
                t=(a+b)/2+g+[0,side*4.65*factor]
                self.assertTrue(linear_binding(a,b,g,t,h,label="3198")["inside"])
                self.assertFalse(linear_binding(a,b,g,t+[.13*factor,0],h,label="3198")["inside"])
                self.assertFalse(linear_binding(a,4*b,g,t+1.5*b,h,label="3198")["inside"])
            self.assertTrue(short_dimension(5.9*factor,'2.45°',h))
            self.assertFalse(short_dimension(15*factor,'30.22°',h))

    def test_short_arc_and_verified_centre_of_regular_arc(self):
        c=np.array([0.,0.])
        def check(r,span,label,d,shift=0,**kw):
            ang=span/r/2
            return angular_binding(vec(-ang)*100,vec(ang)*100,c,[r,0],
                                   vec(shift/r)*(r+d),H,label=label,**kw)["inside"]
        self.assertTrue(check(137.,5.87,"2.45°",4.65))
        self.assertFalse(check(137.,5.87,"2.45°",4.65,.2))
        self.assertFalse(check(20.,18.,"58.26°",4.65))
        self.assertTrue(check(20.,18.,"58.26°",3.38,reference=3.38))
        self.assertFalse(check(20.,18.,"58.26°",3.38,.3,reference=3.38))
        self.assertTrue(check(29.,15.47,"30.22°",2.48))
        self.assertFalse(check(29.,15.47,"30.22°",4.65))

    def test_leader_categories(self):
        self.assertEqual(crossing_cost(0,0,0),0)
        self.assertLess(crossing_cost(1,1,0),crossing_cost(0,0,1))
        self.assertIsNone(crossing_cost(1,1,1))
        for i in range(7):self.assertIsNotNone(crossing_cost(i&1,i&2,i&4))

    def test_triple_must_be_one_leader(self):
        def line(kind,*v):
            p=np.array(v,dtype=float)
            return kind,np.stack([p[:-1],p[1:]],axis=1),p.min(axis=0),p.max(axis=0)
        coord=line("coordinate",(0,0),(0,8),(10,8))
        guide=line("dimension",(-2,1),(2,1))
        rod=line("radius_rod",(4,7),(4,9))
        glyph=[("E","4°",np.array([[[-1.,4.],[1.,4.]]]),.10,[],"dimension")]
        rows={"A":coord,"D":guide}
        self.assertFalse(_coordinate_crossings(rows,glyph)[0])
        self.assertFalse(_coordinate_crossings({**rows,"R":rod},[])[0])
        self.assertEqual(_coordinate_crossings({**rows,"R":rod},glyph)[0][0]["role"],"triple_crossing")
        self.assertFalse(_coordinate_crossings({**rows,"R":line("radius_rod",(40,0),(40,9))},glyph)[0])
        self.assertEqual(_coordinate_crossings({**rows,"B":line("coordinate",(4,7),(4,9))},glyph)[0][0]["role"],"coordinate_crossing")

if __name__=="__main__":unittest.main()
