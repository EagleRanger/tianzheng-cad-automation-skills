import copy, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from cad_runtime.protocol import validate, MUTATING_KINDS, BRIDGE_KINDS
from cad_runtime import planning

class FrameCopyTests(unittest.TestCase):
 def params(self):
  return dict(source='source.dwg', source_layout='已确认布局', target_layout='Model',
   source_targets=[dict(handle='A', type='AcDbBlockReference', layer='0'),dict(handle='B',type='TDbText',layer='图签')],
   source_origin=[0,0,0], placements=[dict(point=[100,200,0],scale=55,rotation=0),dict(point=[50000,200,0],scale=26.4,rotation=0)])
 def test_two_explicit_sizes_and_separate_kind(self):
  validate('frame_space_copy',self.params())
  self.assertIn('frame_space_copy',MUTATING_KINDS);self.assertIn('frame_space_copy',BRIDGE_KINDS)
 def test_no_viewport_proxy_or_dimension_copy(self):
  for t in ('AcDbViewport','AcDbProxyEntity','AcDbAlignedDimension'):
   p=self.params();p['source_targets'][0]['type']=t
   with self.assertRaises(ValueError):validate('frame_space_copy',p)
 def test_invalid_transforms_and_duplicate_placement(self):
  for scale in (0,-1,True,float('nan'),float('inf')):
   p=self.params();p['placements'][0]['scale']=scale
   with self.assertRaises(ValueError):validate('frame_space_copy',p)
  p=self.params();p['placements']*=2
  with self.assertRaises(ValueError):validate('frame_space_copy',p)
 def test_old_route_and_erase_scope_unchanged(self):
  p=self.params()
  with self.assertRaises(ValueError):validate('paper_roots_copy',p)
  p['erase_targets']=['A']
  with self.assertRaises(ValueError):validate('frame_space_copy',p)
 def test_source_is_allowlisted_and_hash_bound(self):
  with tempfile.TemporaryDirectory() as folder:
   p=self.params();p['source']=str(Path(folder)/'source.dwg')
   snap={'can_submit':True,'issues':[],'saved_checkpoint':{'last_saved':str(Path(folder)/'input.dwg'),'last_sha256':'a'*64}}
   with patch.object(planning,'approved_sources',return_value={os.path.normcase(p['source']):'b'*64}):
    job=planning.build_job({'session_dir':folder},'frame_space_copy',p,'frames',snap)
    self.assertEqual(job['source_sha256'],'b'*64);self.assertEqual(job['placements'],p['placements'])
   with patch.object(planning,'approved_sources',return_value={}):
    with self.assertRaises(ValueError):planning.build_job({'session_dir':folder},'frame_space_copy',p,'frames',snap)

if __name__=='__main__':unittest.main()
