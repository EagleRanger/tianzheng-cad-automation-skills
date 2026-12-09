import unittest,copy
from cad_runtime.protocol import validate

class ComposingTextTests(unittest.TestCase):
 def setUp(self):
  self.p=dict(handle='FEA1',layout='Model',layer='DIM_SYMB',expected_text='old\r\nbase1\r\nbase2\r\nsoil',line_index=0,replacement='new')
 def test_model_or_named_layout_uses_same_native_text_contract(self):
  for layout in ('Model','布局2'):
   validate('composing_text',{**self.p,'layout':layout})
 def test_protected_rows_cannot_be_replaced_as_multiline_text(self):
  for new in ('new\r\nchanged base','new\nchanged base','old',''):
   with self.subTest(new=new),self.assertRaises(ValueError):validate('composing_text',{**self.p,'replacement':new})
 def test_unknown_topology_and_invalid_index_rejected_before_dispatch(self):
  for patch in ({'expected_text':'a\r\nb'},{'line_index':-1},{'line_index':4},{'line_index':True},{'handle':'*'}):
   with self.subTest(patch=patch),self.assertRaises(ValueError):validate('composing_text',{**self.p,**patch})
 def test_new_coordinates_or_style_are_outside_text_change(self):
  for k in ('grips','scale','target_layer','rotation'):
   with self.subTest(k=k),self.assertRaises(ValueError):validate('composing_text',{**self.p,k:1})

class ModelNativeTests(unittest.TestCase):
 def test_scale_change_is_separate_from_text_and_preserves_four_line_contract(self):
  p=dict(handle='FEA2',layout='Model',layer='DIM_SYMB',expected_text='surface\r\nbase1\r\nbase2\r\nsoil',before_scale=10,after_scale=30)
  validate('composing_scale',p)
  for patch in ({'after_scale':0},{'after_scale':10},{'after_scale':True},{'after_scale':float('nan')},{'before_scale':float('inf')},{'expected_text':'a\r\nb'},{'replacement':'new'},{'grips':[]}):
   with self.subTest(patch=patch),self.assertRaises(ValueError):validate('composing_scale',{**p,**patch})
 def test_exact_model_copy_requires_members_and_nonzero_wcs_offset(self):
  p=dict(targets=[dict(handle='ABC',type='AcDbLine',layer='0',bounds=[0,0,10,10])],translation=[20,0,0])
  validate('model_copy_translate',p)
  for patch in ({'translation':[0,0,0]},{'translation':[float('nan'),0,0]},{'targets':p['targets']*2},{'translation':[20,0]},{'target_layer':'new'}):
   with self.subTest(patch=patch),self.assertRaises(ValueError):validate('model_copy_translate',{**p,**patch})
 def test_model_title_edit_does_not_enable_model_viewport_freeze(self):
  p=dict(layout='Model',texts=[dict(handle='A',type='TDbDrawingName',layer='TITLE',position=[1,2,0],before='old',after='new')])
  validate('text_patch',p)
  with self.assertRaisesRegex(ValueError,'PAPER_LAYOUT_REQUIRED'):
   validate('viewport_freeze',dict(layout='Model',freezes=[dict(handle='A',layer='0',before=False,after=True)]))
if __name__=='__main__':unittest.main()
