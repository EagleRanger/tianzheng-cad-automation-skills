import json,tempfile,unittest
from pathlib import Path
from cad_runtime.storage import digest
from cad_runtime.receipts import verify_composing_rollback

class ComposingRollbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        def put(name,data):
            p=self.root/name;p.write_text(json.dumps(data),encoding='utf-8');return str(p)
        source=put('source.dwg',{});emergency=put('emergency.dwg',{'same_target':True});doc=str(self.root/'live.dwg')
        self.job={'input':source,'input_sha256':digest(source),'output':str(self.root/'absent.dwg'),'receipt':str(self.root/'failure.json')}
        self.failed={'status':'BOUND_MODULE_FAILED','committed':False,'write_started':True,'error':'COMPOSING_BEARING_OR_ANCHOR_MISMATCH:1','emergency':emergency}
        put('failure.json',self.failed);jp=put('job.json',self.job);self.req={'kind':'composing_bearing','client_request_id':'test','job_sha256':digest(jp)};self.path=Path(put('request_test.json',self.req))
        sha='dac79bf6099f916ace16331509202816af8c3c6a87b36a906a0843ba4be24a20';put('test.dispatch.json',{'dll_sha256':sha,'host':{'pid':1,'created':2},'document':doc})
        self.r={'status':'NATIVE_COMPOSING_ROLLBACK_VERIFIED','completed':False,'replayed':False,'dwg_written':False,'native_target_equal_in_live_source_emergency':True,'request':str(self.path),'request_sha256':digest(self.path),'job_sha256':digest(jp),'failure_sha256':digest(self.job['receipt']),'checkpoint':source,'checkpoint_sha256':digest(source),'emergency':emergency,'emergency_sha256':digest(emergency),'failed_module_sha256':sha,'pid':1,'created':2,'live_document':doc}
    def verify(self):verify_composing_rollback(self.path,self.req,self.job,self.failed,self.r)
    def test_only_uncommitted_exact_failure_can_settle(self):
        self.verify();self.failed['committed']=True
        with self.assertRaisesRegex(ValueError,'COMPOSING_ROLLBACK_STAGE'):self.verify()
        self.failed['committed']=False;self.r['failed_module_sha256']='unknown'
        with self.assertRaisesRegex(ValueError,'COMPOSING_ROLLBACK_STAGE'):self.verify()
    def test_v6_protected_geometry_failure_requires_matching_module(self):
        sha='cef5dd6332d7060c3bda3e74ace63a9637cb3c9a5dfda8c026cc74d5e7220564';self.r['failed_module_sha256']=sha
        with self.assertRaisesRegex(ValueError,'COMPOSING_ROLLBACK_STAGE'):self.verify()
        self.failed['error']='TEXT_OR_PROTECTED_GEOMETRY_READBACK';Path(self.job['receipt']).write_text(json.dumps(self.failed),encoding='utf-8');self.r['failure_sha256']=digest(self.job['receipt'])
        p=self.root/'test.dispatch.json';dispatch=json.loads(p.read_text(encoding='utf-8'));dispatch['dll_sha256']=sha;p.write_text(json.dumps(dispatch),encoding='utf-8');self.verify()
    def test_rollback_cannot_claim_completion(self):
        self.r['completed']=True
        with self.assertRaisesRegex(ValueError,'COMPOSING_ROLLBACK_NOT_PROVEN'):self.verify()
    def test_unknown_live_target_or_created_output_rejected(self):
        self.r['native_target_equal_in_live_source_emergency']=False
        with self.assertRaisesRegex(ValueError,'COMPOSING_ROLLBACK_NOT_PROVEN'):self.verify()
        self.r['native_target_equal_in_live_source_emergency']=True;Path(self.job['output']).write_bytes(b'partial')
        with self.assertRaisesRegex(ValueError,'COMPOSING_ROLLBACK_CHECKPOINT'):self.verify()
