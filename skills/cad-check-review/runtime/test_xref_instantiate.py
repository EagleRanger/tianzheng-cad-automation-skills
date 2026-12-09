"""Existing-definition-only route does not unhold or broaden ordinary xref_attach."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from cad_runtime import bound_edits
from test_cad_release_fixture import fixture_release
import cad_session_client as c
from cad_runtime.bound_edits import verified_release
from cad_runtime.protocol import BRIDGE_KINDS,MUTATING_KINDS,SUCCESS

class XrefInstantiateTests(unittest.TestCase):
 def params(self):return dict(relative_path='.\\sample-terrain.DWG',xref_sha256='a'*64,name='SAMPLE_TERRAIN',layer='0',reuse_definition='1A2B')
 def test_exact_existing_definition_schema(self):
  c.validate('xref_instantiate',self.params());self.assertIn('xref_instantiate',BRIDGE_KINDS);self.assertIn('xref_instantiate',MUTATING_KINDS);self.assertEqual(SUCCESS['xref_instantiate'],'SAVED_STILL_OPEN')
 def test_cannot_combine_reuse_with_remove(self):
  with self.assertRaises(c.ClientError):c.validate('xref_instantiate',{**self.params(),'remove':{}})
 def container(self):return dict(instance='FEAC',definition='FEAD',name='sample-reference',path='.\\sample-garden.dwg')
 def test_exact_nested_predecessor_pair_is_accepted(self):
  c.validate('xref_instantiate',{**self.params(),'container':self.container(),'nested_instance':'FEAE'})
 def test_nested_predecessor_requires_complete_identity(self):
  for extra in ({'container':self.container()}, {'nested_instance':'FEAE'},
                {'container':{**self.container(),'definition':'*'},'nested_instance':'FEAE'}):
   with self.subTest(extra=extra),self.assertRaises(c.ClientError):c.validate('xref_instantiate',{**self.params(),**extra})
 def test_handle_is_required_and_exact(self):
  for handle in ('', 'SAMPLE_TERRAIN', '*'):
   with self.subTest(handle=handle),self.assertRaises(c.ClientError):c.validate('xref_instantiate',{**self.params(),'reuse_definition':handle})
 def test_dedicated_release_and_original_hold(self):
  with tempfile.TemporaryDirectory() as root, patch.object(bound_edits,'RUNTIME',Path(root)):
   fixture_release(root,'NativeXrefInstantiateV1','HLCADXREFINSTANTIATEV1','xref_instantiate')
   fixture_release(root,'NativeXrefAttachV1','HLCADXREFATTACHV1','xref_attach',status='HOLD')
   d=verified_release({},'xref_instantiate');self.assertEqual(d['entry'],'HLCADXREFINSTANTIATEV1');self.assertEqual(d['status'],'ISOLATED_NATIVE_VERIFIED')
   with self.assertRaisesRegex(c.ClientError,'BOUND_MODULE_NOT_VALIDATED'):verified_release({},'xref_attach')

 def test_compilation_alone_cannot_release_a_new_xref_path(self):
  with tempfile.TemporaryDirectory() as root, patch.object(bound_edits,'RUNTIME',Path(root)):
   fixture_release(root,'NativeXrefInstantiateV1','HLCADXREFINSTANTIATEV1','xref_instantiate',
                   status='COMPILED_NATIVE_READBACK_REQUIRED')
   with self.assertRaisesRegex(c.ClientError,'NATIVE_REUSE_EVIDENCE_CHANGED'):
    verified_release({},'xref_instantiate')

if __name__=='__main__':unittest.main()
