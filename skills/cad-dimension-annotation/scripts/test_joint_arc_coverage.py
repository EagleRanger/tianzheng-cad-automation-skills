"""Regression tests for finite, rotated and reversed partial curb arcs."""
import unittest, math, sys
from pathlib import Path
import numpy as np
import joint_arc_coverage as cov
sys.path.insert(0,str(Path(__file__).parent/'grid_runtime'))
from grid_plan import Part
from dimension_coverage import shared_edge_omissions

def arc(h,start,end,r=8,c=(7.,4.)):
    def point(t):return np.array(c)+r*np.array([math.cos(t),math.sin(t)])
    return Part(h,0,point(start),point(end),math.tan((end-start)/4))

class SharedReturn(unittest.TestCase):
    def test_finite_reversed_wrap(self):
        a=arc('plaza',3.1,3.3)
        for start,end in [(3,3.4),(3.4,3.),(3.1,3.3)]:
            self.assertEqual(cov.interval(a,arc('curb',start,end)),(0.,1.))
    def test_shared_circle_other_end(self):
        self.assertIsNone(cov.interval(arc('plaza',.3,.55),arc('curb',-.38,-.21)))
    def test_same_angle_different_centre(self):
        self.assertIsNone(cov.interval(arc('a',0,.2),arc('b',0,.2,c=(7.,4.01))))
    def test_offset_axis_is_not_itself_a_curb(self):
        a=arc('a',0,.2);b=arc('b',-.1,.3,r=8.6)
        self.assertIsNone(cov.interval(a,b))
        self.assertEqual(cov.interval(a,b,False),(0.,1.))
    def test_identical_endpoints_do_not_cover_reflex(self):
        self.assertNotEqual(cov.interval(arc('a',0,4),arc('b',0,4-math.tau)),(0.,1.))
    def test_not_covered_or_independent(self):
        a=arc('a',0,.3);b=arc('b',-.2,.2);c=arc('c',.2,.6)
        features=[cov.feature(i) for i in (a,b,c)]
        tasks=[('sheet',x.src,'0','radius')for x in [a,b,c]]
        p=dict(view='sheet',role='radius',source_precision=1.e-5,independent_control=False,boundary_evidence=True,
             visible_order_evidence=True,upper_controls=[dict(source='b',segment=0,projected_range=cov.interval(a,b))])
        features[0]['shared_edge_coverage']=[p]
        self.assertFalse(shared_edge_omissions(tasks,features))
        p['upper_controls'].append(dict(source='c',segment=0,projected_range=cov.interval(a,c)))
        self.assertIn(tasks[0],shared_edge_omissions(tasks,features))
        self.assertFalse(shared_edge_omissions(tasks[:2],features))
        features[0]['independent_control']=True
        self.assertFalse(shared_edge_omissions(tasks,features))
if __name__=='__main__':unittest.main()
