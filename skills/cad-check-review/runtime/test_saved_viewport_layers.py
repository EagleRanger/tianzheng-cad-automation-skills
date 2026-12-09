import copy,json,unittest
from verify_saved_viewport_layers import verify_fields

class SavedLayersTests(unittest.TestCase):
 def fixture(self):
  job={'pairs':[{'source':{'handle':'B'},'target':{'handle':'B'}}],
       'layer_pairs':[{'source':'base','target':'base','color':253}],'protected_layers':['pipe']}
  layer=dict(layer='base',off=False,frozen=False,color=None,color_override=False,weight=None,weight_override=False,transparency=None,transparency_override=False,linetype=None,linetype_override=False)
  view=dict(handle='B',target='(0,0,0)',direction='(0,0,1)',center='(10,20)',scale=.5,twist=0,frozen=[],layers=[layer])
  paper=lambda handle,center:'布局|'+handle+'|AcDbViewport|0|'+json.dumps(dict(center=center,width=100,height=50,locked=False,clip=None,clip_on=False,camera={'center':center},frozen=[]))
  before=dict(system_viewports=[{'layout':'布局','first':'A','ids':[{'handle':'A','number':-1},{'handle':'B','number':-1}]}],model=['root1'],paper=[paper('A',[0,0]),paper('B',[10,20])],views=[view])
  after=copy.deepcopy(before);after['paper'][0]=paper('A',[200,300]);after['views'][0]['layers'][0].update(color='253',color_override=True)
  source=[dict(handle='B',layers=[dict(layer='base',frozen=False,color=None,weight=None,transparency=None,linetype=None,plotstyle=None)])]
  d=dict(status='SAVED_LAYERS_READ_ONLY',dwg_written=False,production_modified=False,before=before,after=after,source=source)
  return job,d
 def test_only_native_identified_system_display_geometry_may_change(self):
  j,d=self.fixture();self.assertTrue(verify_fields(j,d)['requested_overrides_match'])
 def test_floating_viewport_change_is_not_hidden(self):
  j,d=self.fixture();d['after']['paper'][1]=d['after']['paper'][1].replace('[10, 20]','[11, 20]')
  with self.assertRaisesRegex(ValueError,'PAPER_OBJECT_OR_FLOATING_VIEW_CHANGED'):verify_fields(j,d)
 def test_wrong_override_or_model_root_rejected(self):
  j,d=self.fixture();d['after']['views'][0]['layers'][0]['color']='252'
  with self.assertRaisesRegex(ValueError,'LAYER_OVERRIDE_DIFFERS'):verify_fields(j,d)
  j,d=self.fixture();d['after']['model'].append('unexpected')
  with self.assertRaisesRegex(ValueError,'MODEL_CHANGED'):verify_fields(j,d)
 def test_system_identity_cannot_be_inferred_from_minus_one(self):
  j,d=self.fixture();d['after']['system_viewports'][0]['first']='B'
  with self.assertRaisesRegex(ValueError,'LAYOUT_VIEWPORT_IDENTITIES_CHANGED'):verify_fields(j,d)

if __name__=='__main__':unittest.main()
