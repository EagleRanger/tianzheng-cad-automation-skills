"""A passing control sample never certifies an entire sheet."""
import copy
import json
import sys
import unittest
from pathlib import Path
from cad_sheet_template import (render_sheet,compact_cards,plan_card,issue_standard,
                                audit,check_text_items,height_review,library)
from drawing_review_basis import sheet_rules
from resolve_cad_method import INDEX_PATH, sheet_guide, practice_brief
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'cad-tianzheng-automation/scripts/river_notes'))
from viewport_text import screen


class PageStandards(unittest.TestCase):
    def setUp(self):
        self.card=render_sheet(dict(code='D',title='网格尺寸定位图',family='dimensions',dimension_mode='全量'))
        self.view=dict(vp='a',layout='one',pc=[10,10],view=[0,0],target=[0,0],w=18,h=18,
                       z=2.,twist=0.,on=True,frozen=[],clip=False,perspective=False,dir=[0,0,1])
        self.word=dict(layout='',root='e',addr='e',s='字',mask=['1'],height=1.75,
                       lo=[0,0],hi=[2,1],via='',type='TDbText',lay='乔木')
        self.sha='d'*64
        self.observation=dict(dwg_sha256=self.sha,viewport_ids=['a'],sheet_id='D',source='proof',
                              scope=['code'],readback={'code':'D'})

    def sample(self,words,plot=1.,indices=None):
        raw=dict(status='READ',sha256=self.sha,views=[self.view],words=words,errors=[],indices=indices or {})
        job=dict(sha256=self.sha,viewports=[dict(code='D',vp='a',plot=plot)])
        return screen(raw,job)

    def review(self, sample):
        return audit({},self.card,dict(self.observation,viewport_text=sample))

    def test_all_families_and_delegated_practices(self):
        index=json.loads(INDEX_PATH.read_bytes())
        for key,d in library()['families'].items():
            with self.subTest(family=key):
                rule=issue_standard(key)
                self.assertEqual((rule['normal_mm'],rule['minimum_mm']),(4.,3.5))
                self.assertIn('3.5 mm',d['first_sheet']['start'])
                guide=sheet_guide(index,key)
                self.assertEqual(rule,guide['issue_standard'])
                for name in guide['practices']:
                    self.assertEqual(rule,practice_brief(sheet_guide(index,key,practice=name))['issue_standard'])
                plan={'sheet_templates':{'D':dict(family=key,fields=dict(title=d['title']))}}
                self.assertEqual(sheet_rules(plan,['D'])['by_type'][0]['issue_standard'],rule)

    def test_old_plan_is_not_resigned_and_invalid_hash_stays_invalid(self):
        old=copy.deepcopy(self.card);old.pop('issue_standard')
        defs,rows=compact_cards({'D':old});plan=dict(sheet_template_definitions=defs,sheet_templates=rows)
        snapshot=copy.deepcopy(plan)
        self.assertEqual(plan_card(plan,'D')['issue_standard']['minimum_mm'],3.5)
        self.assertEqual(plan,snapshot)
        next(iter(defs.values()))['content']='changed'
        with self.assertRaises(ValueError):plan_card(plan,'D')

    def test_multiple_scales(self):
        doc=render_sheet(dict(family='detail',title='节点详图',code='d',
            drawing_views=[dict(title='详图甲',scale='1:5',family='detail'),
                           dict(title='详图乙',scale='1:10',family='section')]))
        self.assertEqual([x['issue_standard']['family']for x in doc['drawing_views']],['detail','section'])

    def test_no_borrowing_or_rewriting_references(self):
        ext=dict(code='a',title='引用',mode='引用',source='base.pdf',source_page=1)
        plan=dict(sheet_templates={},steps=[dict(operation='external',sheets=[ext])])
        self.assertTrue(plan_card(plan,'a')['read_only'])
        plan['steps'][0]['sheets'].append(dict(ext,source='other.pdf'))
        for key in ['a','missing']:
            with self.assertRaises(ValueError):plan_card(plan,key)

    def test_printed_floor_and_shrunk_sheet(self):
        for height,scale,expected in [(1.75,1,'HEIGHT_ONLY_OK'),(1.749,1,'LOW'),
                                      (2,.7071,'LOW'),(2,1,'HEIGHT_ONLY_OK')]:
            got=self.review(self.sample([dict(self.word,height=height)],scale))
            self.assertEqual(got['height_review']['status'],expected)
            self.assertFalse(got['formal_pass'])
        self.assertEqual(self.review(self.sample([dict(self.word,via='terrain',height=1.5)]))['status'],'DIFFERENT')

    def test_missing_wrong_version_wrong_page_and_missing_view(self):
        result=audit({},self.card,self.observation)
        self.assertEqual(result['height_review']['status'],'NOT_CHECKED')
        self.assertFalse(result['formal_pass'])
        sample=self.sample([self.word])
        self.assertEqual(self.review(dict(sample,sha256='f'*64))['status'],'MISSING_EVIDENCE')
        self.assertEqual(height_review(self.card,dict(self.observation,viewport_ids=['a','b'],
                                                viewport_text=sample))['status'],'UNVERIFIED')
        sample['items'][0]['code']='X'
        self.assertEqual(self.review(sample)['status'],'MISSING_EVIDENCE')

    def test_only_native_ring_interior_is_auto_scaled(self):
        index=dict(self.word,type='TDbSymbIndexPointer',s='502',height=1.063)
        facts={'e':dict(height=3.5,scale=.5,circles=[dict(x=1,y=.5,r=2)])}
        self.assertEqual(self.review(self.sample([index],indices=facts))['height_review']['status'],'HEIGHT_ONLY_OK')
        facts['e']['circles'][0]['x']=8
        self.assertEqual(self.review(self.sample([index],indices=facts))['status'],'DIFFERENT')
        self.assertNotEqual(self.review(self.sample([index]))['height_review']['status'],'HEIGHT_ONLY_OK')

    def test_area_exponent_needs_a_raised_glyph_and_same_owner(self):
        area=dict(self.word,type='TDbSymbMultiLeader',lay='地被',s='18m')
        power=dict(area,s='2',height=.85,lo=[2,1],hi=[2.5,1.5])
        sample=self.sample([area,power])
        self.assertEqual(self.review(sample)['height_review']['status'],'HEIGHT_ONLY_OK')
        for other in (dict(power,root='wrong'),dict(power,lo=[2,-2],hi=[2.5,-1])):
            self.assertEqual(self.review(self.sample([area,other]))['status'],'DIFFERENT')
        self.assertEqual(self.review(self.sample([dict(area,height=1.2),power]))['status'],'DIFFERENT')

    def test_old_small_mother_cannot_confirm_new_text(self):
        style=dict(body_paper_mm=3.0)
        spec=dict(text='标高',native_type='TDbText',presentation=style)
        policy=dict(slots={'s':spec},baseline=None,forbidden_text=[],code='D')
        self.assertEqual(check_text_items(policy,[dict(spec,slot='s',id='E')])['status'],'BELOW_HEIGHT')
