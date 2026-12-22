"""Offline regression for generation, rotated sheets, re-open and proof selection."""
from pathlib import Path
import math, tempfile, unittest
import river_after_tiling as rt

class RiverStandard(unittest.TestCase):
    def setUp(self):
        self.s=dict(name='新溪',basis='核定河段',symbols=['A'],banks=[['B'],['C']],reference='r')
        self.cfg=dict(catalog={'test':self.s},sheets=[dict(code='01',reaches=['test'])])
        self.raw=dict(rows=[dict(parent='r',kind='line',h=h,v=[[0,y],[30,y]]) for h,y in [('B',1),('C',-1)]]
                     +[dict(parent='r',h='A',part=[[[0,0],[10,0]],[[10,0],[9,1]],[[10,0],[9,-1]]])])
        self.m=dict(code='01',vp='v',space='paper',reach='test',source='A',action='local',
                    river='新 溪',height=4,tail=[0,0],head=[10,0],azimuth=0)
        self.ev={'normal_shift':0}
        self.layout=[dict(code='01',date={'minimum':3.5},viewport='v',labels=[[self.m,self.ev]],held=[])]
    def check(self):
        rt.check_plan(self.cfg,self.layout,self.raw)
    def test_named_floor_and_higher_date(self):
        self.check()
        self.assertEqual(rt.river_height({'height':3.5},{'minimum':3.5}),4)
        self.assertEqual(rt.river_height(self.s,{'minimum':4.5}),4.5)
        self.m['height']=3.5
        self.assertRaises(ValueError,self.check)
    def test_arrow_only_and_name(self):
        self.s.update(arrow_only=True,name='')
        self.assertRaises(ValueError,self.check)
        self.m.update(action='flow',river='')
        self.check()
        self.s['name']='新溪'
        self.assertRaises(ValueError,self.check)
    def test_survey_direction(self):
        self.m.update(head=[-10,0],azimuth=math.pi)
        self.assertRaises(ValueError,self.check)
    def test_same_code_other_window(self):
        self.m['vp']='w'
        self.assertRaises(ValueError,self.check)
    def test_confirmed_banks(self):
        self.s['confirmed_banks']=True
        self.check()
        self.ev['normal_shift']=1
        self.assertRaises(ValueError,self.check)
    def test_rotated_arrow(self):
        v=dict(on=True,locked=True,dir=[0,0,1],clip=False,perspective=False,twist=math.pi/2,z=1,target=[0,0],view=[0,0],pc=[0,0])
        obj={'parts':[[[0,0],[0,10]],[[0,10],[1,9]],[[0,10],[-1,9]],{}]}
        rt.check_arrow(self.m,obj,v)
        obj['parts'][1:3]=[[[0,0],[1,1]],[[0,0],[-1,1]]]
        self.assertRaises(ValueError,rt.check_arrow,self.m,obj,v)
    def test_same_size_wrong_print(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'01.pdf'
            f.write_bytes(b'abc')
            p=[dict(code='01',file=str(f),bytes=3,sha256=rt.sha(f))]
            self.assertEqual(rt.proof_files(p)['01'],p[0]['sha256'])
            f.write_bytes(b'xyz')
            self.assertRaises(ValueError,rt.proof_files,p)
    def test_font_replacement(self):
        old=dict(style='_TCH_DIM',font='SimSun',bigfont='GBCBIG',ht=4,text='新 溪')
        self.assertRaises(ValueError,rt.verify_printed_river,old,[0,0],0,[])
if __name__=='__main__':unittest.main()
