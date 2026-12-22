"""Isolated negative cases for title dispatch, layout and native hatch checks."""
import math
import unittest
import numpy as np
from linked_sheet_audit import family, bind_reference, frame, series_keys, numbering, pattern_pitch, ring_chain
from paving_links import reconnect,equal

class TestStageReview(unittest.TestCase):
    def test_titles(self):
        for name,role in [('岸坡分幅索引图','division'),('节点苗木表','table'),('种植平面图（1/2）','plant'),('竖向索引图','vertical'),('设计1-1断面图','section')]:
            self.assertEqual(family(dict(title=name,code='N-01-513')),role)
        self.assertEqual(family(dict(title='铺装详图',source_kind='standard')),'standard')
    def test_scope_by_reference(self):
        codes=['A-01-10','A-02-10','B-02-10']
        self.assertEqual(len(bind_reference('A-01-15','10',codes)),2)
        self.assertEqual(bind_reference('A-01-15','02-10',codes),['A-02-10'])
        self.assertFalse(bind_reference('B-01-15','02-12',codes))
    def test_duplicate_ordinals(self):
        self.assertFalse(numbering('X',{'family':'division','coverage':[0,1]},['(1/2)','(1/2)']))
        self.assertTrue(numbering('X',{'family':'division','coverage':[0,1]},['(1/2)','(2/2)']))
        seq={'A-01-501':dict(title='网格尺寸定位图（2/2）',page=1),'A-01-502':dict(title='网格尺寸定位图（1/2）',page=2)}
        self.assertEqual(len(series_keys(seq)),2)
    def test_projection(self):
        base=dict(PerspectiveOn=False,NonRectClipOn=False,direction=[0,0,1],TwistAngle=math.pi/2,paper=[100,50],center=[10,0],target=[100,100],CustomScale=2,Width=12,Height=8)
        self.assertTrue(np.allclose(frame(base).bounds,[98,87,102,93]))
        with self.assertRaises(ValueError):frame({**base,'NonRectClipOn':True})
    def test_pitch_even_with_equal_scale(self):
        data=dict(offset=[-.5859004193012394,.5354995435690231],a=.8303125397056861)
        self.assertAlmostEqual(pattern_pitch(data),.79375)
        self.assertAlmostEqual(pattern_pitch(dict(data,offset=np.array(data['offset'])*25.4)),.79375*25.4)
    def test_reversed_free(self):
        objs={'f':np.array([[4.,0,0],[4,3,0],[1,3,0],[1,0,0]]),'c':np.array([[0.,0,0],[5,0,0]])}
        out,ring=reconnect([['free-','f'],['curb-','c']],objs,.1)
        self.assertTrue(equal(out['f'],objs['f']))
        self.assertTrue(np.allclose(ring[0,:2],ring[-1,:2]))
    def test_bulge(self):
        x=dict(poly=False,curves=[dict(kind='CircularArc2d',first=[1.,0.],last=[0.,1.],center=[0.,0.],cw=False),dict(kind='LineSegment2d',first=[0.,1.],last=[1.,0.])])
        self.assertAlmostEqual(ring_chain(x)[0,2],math.tan(math.pi/8))
        x['curves'][0]['last'][0]=1.
        with self.assertRaises(ValueError):ring_chain(x)
