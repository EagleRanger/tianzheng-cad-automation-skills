import copy,sys,json,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'cad-dimension-annotation/scripts/grid_runtime/deps'))
from paving_native import check_print,check_road_style,physical_style

class PlotStyleTests(unittest.TestCase):
    def setUp(self):
        self.item=dict(layer='01-园建',lt='ByLayer',layerLt='Continuous',lw=-1,layerLw=-3,layerColor=30,ColorIndex=256,
                       data={'v':[[0,0,0,0,0],[2,0,0,0,0]]},rx='AcDbPolyline')
        self.draw=dict(roadLayer='01-园建',roadColor=30,roadEdges=['A'])
        self.raw=dict(order=['B','A'],lwdisplay=0,viewLayers=[])
    def check(self,raw=None,item=None):
        return check_road_style(self.draw,raw or self.raw,{'A':self.item},{'A':item or self.item})
    def test_ok(self):
        self.assertEqual(self.check(),{'A'})
        self.item['data']['v'][0][3]=.16
        self.assertEqual(self.check(),{'A'})
    def test_bad_screen_and_order(self):
        for data in (dict(self.raw,lwdisplay=1),dict(self.raw,order=['A','B']),dict(self.raw,viewLayers=[dict(h='B',overrides=[dict(Name='01-园建',color=253,lt=False,weight=-99)])])):
            with self.assertRaises(ValueError):self.check(raw=data)
    def test_ink_and_color_not_inherited(self):
        bad=copy.deepcopy(self.item);bad['data']['v'][0][3]=.25
        for q in [dict(self.item,ColorIndex=253),dict(self.item,layerColor=7),dict(self.item,lw=50),bad]:
            with self.assertRaises(ValueError):self.check(item=q)
    def test_separate_layer(self):
        cfg=dict(members={'01-园建':['A']})
        self.assertEqual(physical_style({},cfg,{'A':self.item},{'01-园建'}),self.draw)
        with self.assertRaises(ValueError):physical_style({},cfg,{'A':dict(self.item,rx='AcDbHatch')},{'01-园建'})
    def test_separate_plaza_boundary_keeps_fill(self):
        names={'01-园建':['A'],'01-广场':['B'],'斜纹':['H']}
        db={'A':self.item,'B':dict(self.item, layer='01-广场'),'H':dict(layer='斜纹',rx='AcDbHatch')}
        op=physical_style({},dict(members=names),db,set(names))
        self.assertEqual(op['roadEdges'],['A','B'])
        check_road_style(op,dict(lwdisplay=0,order=['H','A','B'],viewLayers=[]),db,db)
        with self.assertRaises(ValueError):check_road_style(op,dict(lwdisplay=0,order=['H','A','B'],viewLayers=[]),db,dict(db,B=dict(db['B'],ColorIndex=253)))
        names['01-广场'].append('H')
        with self.assertRaises(ValueError):physical_style({},dict(members=names),db,set(names))

    def test_plot_template(self):
        page=dict(code='103',useStyles=True,ctb='project.ctb',ratio=1)
        job=dict(ctb='project.ctb',print_baseline={'103':dict(ratio=1)})
        check_print(job,dict(pages=[page]))
        for q in (dict(page,ctb='other.ctb'),dict(page,ratio=.5),dict(page,useStyles=False)):
            with self.assertRaises(ValueError):check_print(job,dict(pages=[q]))
if __name__=='__main__':unittest.main()