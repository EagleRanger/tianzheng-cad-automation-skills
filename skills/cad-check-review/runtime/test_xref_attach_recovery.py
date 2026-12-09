import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from cad_runtime.storage import digest
from cad_runtime.common import ClientError
import diagnose_xref_attach as d

class RecoveryPrepareTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  def put(name,obj):
   p=self.root/name;p.write_text(json.dumps(obj),encoding='utf-8');return p
  self.put=put
  self.out=self.root/'result.dwg'
  self.before=Path(str(self.out)+'.before.dwg');self.before.write_bytes(b'protected')
  emergency=self.root/'emergency.dwg';emergency.write_bytes(b'saved-new-reference')
  failure=put('failure.json',{'status':'BOUND_MODULE_FAILED','stage':'live_readback','error':'LOCAL_ROOTS_OR_LAYOUTS_CHANGED','emergency':str(emergency)})
  job=put('job.json',{'output':str(self.out),'receipt':str(failure)})
  req=put('request.json',{'kind':'xref_attach','job_path':str(job),'job_sha256':digest(job)})
  self.host={'pid':7,'created':100,'image':'acad.exe'}
  self.dispatch=put('dispatch.json',{'host':self.host,'session_dir':str(self.root),'request':str(req),'request_sha256':digest(req)})
  dll=self.root/'recover.dll';dll.write_bytes(b'HLCADXREFATTACHRECOVERV1')
  self.build=put('build.json',{'dll':str(dll),'sha256':digest(dll)})
  self.proof=put('proof.json',{'status':'ATTACH_FAILURE_PAIR_READ_ONLY','before_state':{'roots':['A']},'after_state':{'roots':['A']}})
 def prepare(self,name='recover'):
  with patch.object(d,'process_identity',return_value=self.host),patch.object(d,'discover',return_value={'trusted_dll_dir':str(self.root)}),patch.object(d.subprocess,'run') as run:
   r=d.prepare(self.dispatch,self.build,name,self.proof);run.assert_not_called();return r
 def test_equal_pair_prepares_no_attach_replay_and_binds_snapshot(self):
  result=self.prepare();m=json.loads(Path(result['manifest']).read_text(encoding='utf-8-sig'))
  self.assertEqual(m['entry'],'HLCADXREFATTACHRECOVERV1');self.assertEqual(m['snapshot_sha256'],digest(self.before));self.assertEqual(m['diagnostic_sha256'],digest(self.proof));self.assertFalse(self.out.exists())
  with self.assertRaisesRegex(ClientError,'ALREADY_PREPARED'):self.prepare()
 def test_changed_preserved_state_does_not_prepare_recovery(self):
  self.put('proof.json',{'status':'ATTACH_FAILURE_PAIR_READ_ONLY','before_state':{'roots':['A']},'after_state':{'roots':['B']}})
  with self.assertRaisesRegex(ClientError,'PERSISTED_PAIR_NOT_EQUAL'):self.prepare()
  self.assertFalse((self.root/'recover.dispatch.json').exists())
 def test_existing_output_never_overwritten(self):
  self.out.write_bytes(b'already-saved')
  with self.assertRaisesRegex(ClientError,'OUTPUT_EXISTS'):self.prepare()
  self.assertEqual(self.out.read_bytes(),b'already-saved')
if __name__=='__main__':unittest.main()
