"""Verify selected-copy policy is wired into the actual job builder; no CAD."""
from pathlib import Path
import tempfile,unittest
from unittest.mock import patch
import cad_session_client as c
from cad_runtime import bound_edits
from test_cad_release_fixture import fixture_release

class ModelImportTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.folder=Path(self.temp.name)
  fixture_release(self.folder, 'NativeModelImportV1', 'HLCADMODELIMPORTV1', 'model_import')
  runtime = patch.object(bound_edits, 'RUNTIME', self.folder)
  runtime.start()
  self.addCleanup(runtime.stop)
  self.source=self.folder/'garden.dwg';self.source.write_bytes(b'source fixture')
  self.target=self.folder/'water.dwg';self.target.write_bytes(b'target fixture')
  self.dll=self.folder/'adapter.dll';self.dll.write_bytes(b'adapter fixture')
  self.base=self.folder/'base.json';cfg=dict(garden=str(self.source),planting=str(self.target),terrain=str(self.source),garden_sha256=c.digest(self.source),planting_sha256=c.digest(self.target),terrain_sha256=c.digest(self.source))
  self.base.write_bytes(c.encode(cfg));self.host=dict(pid=123,created=456,image='acad.exe')
  self.binding=dict(session_dir=str(self.folder),base_job=str(self.base),base_job_sha256=c.digest(self.base),loaded_dll=str(self.dll),loaded_dll_sha256=c.digest(self.dll),host=self.host)
  (self.folder/'session_status.json').write_bytes(c.encode(dict(status='READY_SAME_DOCUMENT',last_saved=str(self.target),live_document=str(self.target),last_sha256=c.digest(self.target),pid=123)))
  def target(h,typ,layer):return dict(handle=h,type=typ,layer=layer,bounds=[0,0,1,1])
  self.params=dict(source=str(self.source),source_targets=[target('A','AcDbPolyline','原道路')],old_targets=[target('B','AcDbBlockReference','0')],protected_targets=[target('C','AcDbLine','PIPE-雨水')],deferred_targets=[])
 def prepare(self,kind='model_import',params=None):return c.submit(self.binding,kind,params or self.params,'copy',dry_run=True,probe=lambda pid:self.host)
 def test_actual_builder_forces_preserve_names_and_no_global_purge(self):
  r=self.prepare();self.assertEqual(r['state'],'VALIDATED_NOT_SUBMITTED');self.assertTrue(r['job']['preserve_layer_names']);self.assertIs(r['job']['purge_unused'],False)
  self.assertEqual(r['job']['source_sha256'],c.digest(self.source));self.assertEqual(r['job']['source_targets'],self.params['source_targets']);self.assertFalse((self.folder/'request.json').exists())
 def test_selects_dedicated_component_not_legacy_base_release(self):
  r=bound_edits.verified_release(self.binding,'model_import');self.assertEqual(r['entry'],'HLCADMODELIMPORTV1');self.assertEqual(r['status'],'ISOLATED_NATIVE_VERIFIED')
 def test_cannot_request_global_purge(self):
  with self.assertRaises(c.ClientError):self.prepare(params={**self.params,'purge_unused':True})
 def test_unused_layer_color_policy_is_explicit_and_preserved_in_job(self):
  colors=[dict(name='01-堤顶线',before_color=2,source_color=102)]
  r=self.prepare(params={**self.params,'unused_layer_colors':colors});self.assertEqual(r['job']['unused_layer_colors'],colors)
 def test_color_policy_cannot_touch_reserved_layer_or_be_ambiguous(self):
  for colors in ([dict(name='0',before_color=2,source_color=102)],
                 [dict(name='01-堤顶线',before_color=2,source_color=2)],
                 [dict(name='01-堤顶线',before_color=2,source_color=256)],
                 [dict(name='A',before_color=2,source_color=102)]*2):
   with self.subTest(colors=colors),self.assertRaises(c.ClientError):self.prepare(params={**self.params,'unused_layer_colors':colors})
 def test_old_scope_requires_exactly_one_reference(self):
  for old in ([],self.params['old_targets']*2,self.params['source_targets']):
   with self.subTest(old=old),self.assertRaises(c.ClientError):self.prepare(params={**self.params,'old_targets':old})
 def test_cross_file_source_is_required(self):
  with self.assertRaisesRegex(c.ClientError,'CROSS_DWG_SOURCE_REQUIRED'):self.prepare(params={**self.params,'source':str(self.target)})
 def test_rebuild_is_explicit_and_requires_protected_model_reference(self):
  terrain=dict(handle='D',type='AcDbBlockReference',layer='0',bounds=[0,0,1,1])
  ref=dict(instance='D',definition='E',name='SAMPLE_TERRAIN',path='.\\sample-terrain.DWG',sha256='a'*64)
  r=self.prepare(params={**self.params,'protected_targets':[terrain,*self.params['protected_targets']],'rebuild_xrefs':[ref]});self.assertEqual(r['job']['rebuild_xrefs'],[ref])
  with self.assertRaises(c.ClientError):self.prepare(params={**self.params,'rebuild_xrefs':[ref]})
 def test_rebuild_cannot_point_outside_same_folder(self):
  terrain=dict(handle='D',type='AcDbBlockReference',layer='0',bounds=[0,0,1,1])
  ref=dict(instance='D',definition='E',name='SAMPLE_TERRAIN',path='..\\outside.dwg',sha256='a'*64)
  with self.assertRaises(c.ClientError):self.prepare(params={**self.params,'protected_targets':[terrain],'rebuild_xrefs':[ref]})
 def test_old_base_job_default_semantics_are_unchanged(self):
  with patch.object(bound_edits,'verified_release',return_value={}):r=self.prepare('base_replace')
  self.assertNotIn('preserve_layer_names',r['job']);self.assertNotIn('purge_unused',r['job'])

if __name__=='__main__':unittest.main()
