from pathlib import Path
import unittest
from viewport_text import nominal,paper_height,screen,goals,verify_trial
from plan_river import arrow
class Checks(unittest.TestCase):
    def setUp(self):
        self.v=dict(vp="a",layout="one",pc=[10,10],view=[0,0],target=[0,0],w=18,h=18,z=2.,twist=0.,on=True,frozen=[],clip=False,perspective=False,dir=[0,0,1])
        self.word=dict(layout="",root="e",addr="e",s="x",mask=["1"],height=1.5,lo=[0,0],hi=[2,1],via="",type="TDbText",lay="乔木")
        self.raw=dict(status="READ",sha256="x",views=[self.v],words=[self.word],errors=[])
        self.job=dict(sha256="x",viewports=[dict(code="1",vp="a")])
    def test_size(self):
        self.assertEqual(nominal(2),2.)
        self.assertEqual(nominal(2.5,dense=True),1.4)
        self.assertEqual(nominal(2.5,existing=2.),2.)
        self.assertEqual(paper_height(2.,2,.5),2)
        with self.assertRaises(ValueError):nominal(float('nan'))
    def test_small(self):
        self.assertEqual(screen(self.raw,self.job)["status"],"REVIEW_REQUIRED")
        self.word['height']=1.75
        self.assertEqual(screen(self.raw,self.job)["status"],"HEIGHT_ONLY_OK")
        self.word['height']=1.749999
        self.assertEqual(screen(self.raw,self.job)["status"],"REVIEW_REQUIRED")
    def test_scale(self):
        self.raw['views'].append(dict(self.v,vp='b',z=3))
        self.job['viewports'].append(dict(code="2",vp="b"))
        result=screen(self.raw,self.job)
        self.assertEqual([r['status']for r in result['items']],['LOW','OK'])
        self.assertFalse(goals(result,self.raw))
    def test_paper(self):
        self.word.update(layout='one',lo=[6,6],hi=[8,8],height=3.4)
        self.assertEqual(screen(self.raw,self.job)['items'][0]['status'],'LOW')
    def test_external(self):
        self.word.update(via='ref')
        self.assertFalse(goals(screen(self.raw,self.job),self.raw))
        self.v.update(frozen=['1'])
        self.assertTrue(screen(self.raw,self.job)['issues'])
    def test_content(self):
        new=dict(self.raw,words=[dict(self.word,s="z")])
        self.assertTrue(verify_trial(self.raw,new,self.job)['lost'])
        self.v['perspective']=True
        self.assertTrue(screen(self.raw,self.job)['issues'])
    def test_symbol(self):
        a,b=arrow(dict(part=[[[4,0],[0,0]],[[4,0],[3,1]],[[3,-1],[4,0]]]))
        self.assertEqual([a.tolist(),b.tolist()],[[0,0],[4,0]])
        with self.assertRaises(ValueError):arrow(dict(part=[[[0,0],[1,0]]]))
    def test_wrapped_area(self):
        def word(value,x,y,h):
            return dict(self.word,type='TDbSymbMultiLeader',lay='地被',s=value,lo=[x,y],hi=[x+.5,y+.5],height=h)
        raw=dict(self.raw,words=[word('草地',-2,0,1.8),word('21m',0,0,1.8),word('2',2,.5,.9)])
        bad=dict(raw,words=[*raw['words'][:2],word('2',-2,-2,.9)])
        self.assertFalse(verify_trial(raw,raw,self.job)['changed_rows'])
        self.assertTrue(verify_trial(raw,bad,self.job)['changed_rows'])
    def test_tree_binding(self):
        s=screen(self.raw,self.job)
        self.assertFalse(goals(s,self.raw))
        self.assertEqual(goals(s,self.raw,{'e':'a'})[0]['lead'],'a')
    def test_index_is_tch_controlled(self):
        self.word.update(type="TDbSymbIndexPointer",s="502",layout="one",lo=[8,9],hi=[12,11],height=2.127586)
        self.raw["indices"]={"e":dict(height=3.5,scale=1,circles=[dict(x=10,y=10,r=6)])}
        result=screen(self.raw,self.job)
        self.assertTrue(result["items"][0]["inside_index"])
        self.assertEqual(result["items"][0]["status"],"OK")
        self.assertIsNone(result["items"][0]["minimum"])
        self.assertFalse(goals(result,self.raw))
        self.raw["indices"]["e"]["scale"]=1.645
        self.assertEqual(screen(self.raw,self.job)["items"][0]["status"],"INDEX_CHECK")
        self.raw["indices"].clear()
        self.assertEqual(screen(self.raw,self.job)["items"][0]["status"],"INDEX_CHECK")
        self.word.update(type='AcDbText',lay='索引')
        self.assertEqual(screen(self.raw,self.job)["items"][0]["status"],"LOW")
    def test_native_index_drift(self):
        self.word.update(type="TDbSymbIndexPointer")
        new=dict(self.raw,words=[dict(self.word,height=2.)])
        self.assertTrue(verify_trial(self.raw,new,self.job)['changed_indices'])
if __name__=="__main__":unittest.main()
