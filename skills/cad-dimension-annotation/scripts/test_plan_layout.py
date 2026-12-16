"""Small synthetic cases. A release still needs the saved drawing and the printed sheet."""
from pathlib import Path
import unittest,sys
import numpy as np
import layout_policy as p
from shapely.geometry import LineString
sys.path.insert(0,str(Path(__file__).parent/'grid_runtime'))
import grid_plan as gp

class Layout(unittest.TestCase):
    def test_acute_and_vertical(self):
        for x,ok in [(-3,False),(0,True),(3,True)]:
            t=[[0,0],[x,9],[x+30,9]]
            self.assertEqual(p.lead_angle(t)>=90,ok)
            self.assertEqual(not gp.returns_back(*t),ok)
    def test_same_guide(self):
        self.assertLess(gp.band_score(1,1,True),gp.band_score(1.28,0,False))
        a,b=gp.text_positions(np.array([15.,66.]),[1.,0],3.5)
        self.assertEqual(a[0],b[0]);self.assertAlmostEqual(a[1]+b[1],132.)
    def test_reversed_nonhorizontal_banks(self):
        banks=[LineString([[-50,-20],[50,30]]),LineString([[50,20],[-50,-30]])]
        for flow in ([1,0],[-1,0]):
            x,d,(a,b)=p.mid_reach(*banks,[0,3],flow,8)
            self.assertAlmostEqual(x[1],.5*x[0])
            self.assertAlmostEqual(d[1],.5*d[0])
            self.assertAlmostEqual(np.dot(d,b-a),0.)
            self.assertGreater(np.dot(d,flow),0)
    def test_no_fictitious_shore(self):
        a=LineString([[-10,0],[10,0]])
        with self.assertRaises(ValueError):p.mid_reach(a,a,[0,0],[1,0],4)
        with self.assertRaises(ValueError):p.mid_reach(a,LineString([[20,5],[40,5]]),[0,0],[1,0],4)
    def test_rotated_peer(self):
        f,i=p.transform(dict(paper=[660,487],view=[30,10],target=[10,20],
                             CustomScale=2.5,TwistAngle=.44718),[440,317,860,614])
        m=np.array([[15.,27.],[25.,28.]])
        np.testing.assert_allclose(i(f(m)),m,rtol=0,atol=1e-10)
    def test_real_radius_sector(self):
        obj=dict(h='R',Layer='d',tradius={'text':'R1000'},tt=[],g=[[0.,0.],[3.,0.],[1.,0.],[2.,.2]])
        arc=dict(angle=dict(first=[1.,0.],last=[0.,1.],center=[0.,0.],arc=[1.3,0.],text=[1.4,0.]))
        _,op=p.radius_station(obj,arc,1.,2.)
        self.assertAlmostEqual(op['value'],1.)
        self.assertEqual(obj['g'][2],[1.,0.])
        with self.assertRaises(ValueError):p.radius_station(obj,arc,-.2,2.)
    def test_tangent_edge(self):
        q=p.physical_edges([dict(v=[dict(p=[1.,0.],b=1.),dict(p=[-1.,0.],b=0.)],Layer='edge',Closed=False)],['edge'])
        self.assertAlmostEqual(float(np.linalg.norm(q[0],axis=1).min()),1.)
    def test_twist_matches_layout_not_just_inverse(self):
        import math
        a=.44718489406357337
        f,i=p.transform(dict(paper=[220,1438],view=[0,0],target=[1233.1476173873,1465.7276122076],
                            CustomScale=2.5,TwistAngle=a),[0,1268,420,1565])
        np.testing.assert_allclose(f([1259.02670336893,1436.2232963657]),[310.2321612257,165.5305785572],atol=1e-6,rtol=0)
        np.testing.assert_allclose(f([1257.56625472236,1432.817849663]),[310.6215961146,174.7858851325],atol=1e-6,rtol=0)
    def test_paper_straight_from_shared_segment(self):
        from copy import deepcopy
        axis=dict(h='a',Layer='axis',Closed=False,v=[dict(p=[0.,0.,0.],b=0),dict(p=[0.,-3.7054,0.],b=0)])
        edges=[dict(h=str(i),Layer='edge',Closed=False,v=[dict(p=[i,0.,0.],b=0),dict(p=[i,-3.7054,0.],b=0)])for i in [-1.,1.]]
        donor=dict(h='m',Layer='dim',linear=True,Visible=True,IsPlottable=True,IsOff=False,IsFrozen=False,
            g=[[40,5],[40,-10]],tt=[dict(s='4200',height=1.4,b=[35,3,39,6],Rotation=0)])
        width=dict(h='w',Layer='dim',Visible=True,IsPlottable=True,IsOff=False,IsFrozen=False,tlinear=True,tt=[],
                   g=[[-1,-2],[1,-2],[-1,-2],[1,-2],[0,-1]])
        paper=dict(model=False,layout='L',DimensionText='',Dimtxt=3.5,Dimscale=1,
               obj=dict(h='P',measure=3705.4,g=[[60.,60.],[60.,50.7365],[48.,60.],[48.,50.7365],[49.,42.]],ink=[dict(box=[47,38,51,47])]))
        v=dict(h='V',On=True,Locked=True,PerspectiveOn=False,NonRectClipOn=False,view=[0.,0.],paper=[60.,60.],target=[0.,0.],
             CustomScale=2.5,TwistAngle=0.,Width=100.,Height=100.,frozen=[])
        req=dict(axis='a',axis_layer='axis',width='w',segment=0,dimension_layer='dim',donor='m')
        data=dict(model=[axis,*edges],annotations=[donor,width])
        def solve():
            return p.linear_from_paper(req,data,dict(straights=[paper]),[v],[dict(layout='L',window=[0.,0.,120.,120.])],['edge'],[])[0]
        for x,side in ((-1,'left'),(1,'right')):
            req['side']=side
            result=solve()
            self.assertAlmostEqual(result['guide'][0]*2.5,6.*x)
            self.assertAlmostEqual(result['text'][1],-3.7054/2)
            self.assertAlmostEqual(result['value'],3705.4)
        paper['obj']['g'][0][0]+=1.
        with self.assertRaises(ValueError):solve()
        paper['obj']['g'][0][0]-=1.
        paper['DimensionText']='3705'
        with self.assertRaises(ValueError):solve()
        paper['DimensionText']=''
        data['annotations'].append(dict(donor,g=[[0.,0.],[0.,-3.7054]]))
        with self.assertRaises(ValueError):solve()
if __name__=='__main__':unittest.main()
