import copy, json, tempfile, unittest
from pathlib import Path
from cad_runtime.storage import digest, read
from cad_runtime.xref_recovery import reconcile, verify
from cad_runtime.receipts import request_records

class XrefRecoveryReceiptTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.p=Path(self.tmp.name)
  def put(n,d):
   p=self.p/n;p.write_text(json.dumps(d),encoding='utf-8');return str(p)
  self.put=put
  def binary(n):
   p=self.p/n;p.write_bytes(n.encode());return str(p)
  src=binary('input.dwg');out=binary('out.dwg');before=binary('out.dwg.before.dwg');emergency=binary('emergency.dwg');dll=binary('recovery.dll')
  self.failure=put('failure.json',dict(status='BOUND_MODULE_FAILED',stage='live_readback',error='System.InvalidOperationException: LOCAL_ROOTS_OR_LAYOUTS_CHANGED',emergency=emergency))
  self.job=dict(input=src,input_sha256=digest(src),output=out,receipt=self.failure,name='正式参照',layer='0',relative_path='.\\园建.dwg')
  job=put('job.json',self.job);self.req=put('request_bound_example.json',dict(kind='xref_attach',job_path=job,job_sha256=digest(job),client_request_id='original'))
  diag=put('diag.json',dict(status='ATTACH_FAILURE_PAIR_READ_ONLY',before_state={'roots':['A']},after_state={'roots':['A']}))
  self.saved=put('recover.json',dict(status='SAVED_STILL_OPEN',output=out,sha256=digest(out),pid=7,recovery='EXISTING_NATIVE_ATTACH_STATE_SAVED_NO_REPLAY',original_failure=self.failure,changes=dict(operation='xref_attach',persisted_before_after_and_live_equal=True,native_attach_replayed=False,state=dict(status='Resolved',name='正式参照',path='.\\园建.dwg',layer='0',matrix=[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]))))
  self.states=put('recover.json.states.json',dict(before={'roots':['A']},saved_after={'roots':['A']},live_after={'roots':['A']}))
  self.manifest=put('manifest.json',dict(entry='HLCADXREFATTACHRECOVERV1',request=self.req,request_sha256=digest(self.req),receipt=self.saved,failure_sha256=digest(self.failure),dll=dll,dll_sha256=digest(dll),host={'pid':7},source_sha256=digest(src),snapshot_sha256=digest(before),emergency_sha256=digest(emergency),diagnostic=diag,diagnostic_sha256=digest(diag)))
 def test_old_request_settles_without_rewriting_failure(self):
  sha=digest(self.failure);reconcile(self.manifest)
  rows=request_records(self.p);self.assertEqual(rows[0]['state'],'RECEIPTED')
  self.assertEqual(rows[0]['saved_output'],self.job['output']);self.assertEqual(digest(self.failure),sha)
  self.assertEqual(reconcile(self.manifest)['state'],'RECEIPTED')
 def test_modified_saved_output_rejected(self):
  reconcile(self.manifest);Path(self.job['output']).write_bytes(b'wrong-output')
  self.assertEqual(request_records(self.p)[0]['state'],'UNREADABLE_REQUEST')
 def test_inconsistent_live_state_rejected_even_if_evidence_hash_refreshed(self):
  d=read(self.states);d['live_after']={'roots':['changed']};Path(self.states).write_text(json.dumps(d),encoding='utf-8')
  with self.assertRaisesRegex(ValueError,'PROTECTED_STATES'):reconcile(self.manifest)
 def test_foreign_request_not_adopted(self):
  result=reconcile(self.manifest);r=read(result['resolution']);r['request_sha256']='0'*64
  with self.assertRaisesRegex(ValueError,'RECOVERY_REQUEST'):verify(self.req,self.job,read(self.failure),r)

if __name__=='__main__':unittest.main()
