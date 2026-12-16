"""Regression checks for native angle precision, finite rods and printed backgrounds."""
import math, unittest
from types import SimpleNamespace
import grid_dimensions as gd
import numpy as np
from grid_plan import Plan,Part
from road_ink_screen import _printed_paving_clearance


class RadiusSideTests(unittest.TestCase):
    def test_precision(self):
        for value in [18.80,0,90,5.30,18.22]:
            self.assertTrue(gd.angular_text_valid(f"{value:.2f}°",math.radians(value)))
        for bad in ("18.8°","18.8","18.800°","18.81°","18.80",None):
            self.assertFalse(gd.angular_text_valid(bad,math.radians(18.8)))

    def test_projected_rod_must_stop_before_other_axis(self):
        job=[dict(kind='radius',new_handle="X",src='a',segment=1)]
        note=dict(h="X",tradius=dict(text="R2200"),g=[None,[3,-9],[3,0]])
        p=SimpleNamespace(active=[note],xy=lambda z:np.array(z,dtype=float),
            all=[Part(k,0,np.array([0.,y]),np.array([10.,y]),0) for k,y in (("a",0),("b",5),("c",-10))])
        def check(tip):
            note['g'][1]=tip
            return Plan.radius_routes(p,job)[0]['other_axes']
        self.assertEqual(check([3,9]),["b"])
        self.assertEqual(check([3,-9]),[])
        self.assertEqual(check([3,-11]),["c"])

    def test_paving_needs_full_native_and_plot_witness(self):
        a,b,c,d=(np.array(x)*72/25.4 for x in ([0,0],[0,4],[8,4],[8,0]))
        op=dict(fill=(1,1,1),fill_opacity=1.,items=[("l",u,v) for u,v in ((a,b),(b,c),(c,a),(c,d),(d,a),(a,c))])
        glyph=np.array([[[1.,1.],[1.,3.]],[[7.,1.],[7.,3.]],[[1.,1.],[7.,1.]]])
        edge=np.array([[[.0,2.],[9.,2.]]])
        def check(enabled=True,draw=None,after=False):
            paths=[(0,edge,.1),(2,glyph,.1)]
            if after:paths.append((3,edge,.1))
            return _printed_paving_clearance(dict(h='X',angle=dict(pavingText=enabled)),dict(s='18.80°',height=3),
                    glyph,.1,[2],[{},draw or op,{}],paths,edge,1.)
        self.assertTrue(check())
        self.assertIsNone(check(enabled=False))
        self.assertIsNone(check(draw=dict(op,fill_opacity=.5)))
        self.assertIsNone(check(after=True))
        self.assertIsNone(check(draw=dict(op,items=op["items"][:3])))

class OwnTextPriority(unittest.TestCase):
    def test_reversed_and_finite_end(self):
        from grid_plan import radius_alignment
        for sign in (1,-1):
            e=Part('demo',0,np.array([0.,0.]),np.array([17.,2.]),sign*.08)
            guide=e.shifted(.5,5.5);text=e.shifted(.5,3.)
            center=radius_alignment(e,guide,text,e.at(.5),3.)
            self.assertAlmostEqual(center['center_miss_mm'],0.)
            self.assertFalse(center['near_extension'])
            for f in (.0,.06,.94,1.):
                self.assertTrue(radius_alignment(e,guide,text,e.at(f),3.)['near_extension'])

    def test_width_uses_multiple_same_scale_samples(self):
        from grid_plan import radius_sample_width
        row=dict(rx='TDbRadiusDim',grips=[[0,0],[37,0],[25,0],[34.125,1.0115]],scale=.5)
        self.assertIsNone(radius_sample_width([row],'R25000',.5,2.975))
        self.assertIsNone(radius_sample_width([row,row],'R25000',.4,2.975))
        self.assertEqual(radius_sample_width([row,row],'R25000',.5,2.975),11.5)
