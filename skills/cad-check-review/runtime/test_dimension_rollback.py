import json,tempfile,unittest
from pathlib import Path
from cad_runtime.receipts import verify_dimension_rollback
from cad_runtime.storage import digest

class DimensionRollbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        def put(name,value):
            p=self.root/name;p.write_text(json.dumps(value),encoding='utf-8');return p
        self.source=put('source.dwg',{'original':True});self.emergency=put('emergency.dwg',{'native_rollback':True})
        self.job={'input':str(self.source),'input_sha256':digest(self.source),'output':str(self.root/'absent.dwg'),'receipt':str(self.root/'failure.json')}
        self.failed={'status':'BOUND_MODULE_FAILED','committed':False,'write_started':True,'error':'DIMENSION_PROTECTED_GRIP_MOVED:0','emergency':str(self.emergency)}
        put('failure.json',self.failed);jp=put('job.json',self.job);self.req={'kind':'dimension_endpoints','client_request_id':'test','job_sha256':digest(jp)};self.path=put('request.json',self.req)
        sha='f12e15345b3f8591e67db02cd8bf184712670c1a771cc92e32c681c6e42b2766';put('test.dispatch.json',{'dll_sha256':sha,'host':{'pid':1,'created':2}})
        self.r={'status':'NATIVE_DIMENSION_ROLLBACK_VERIFIED','completed':False,'replayed':False,'dwg_written':False,'native_target_equal_in_live_source_emergency':True,'entity_inventory_equal':True,'request':str(self.path),'request_sha256':digest(self.path),'job_sha256':self.req['job_sha256'],'failure_sha256':digest(self.job['receipt']),'checkpoint':str(self.source),'checkpoint_sha256':digest(self.source),'live_document':str(self.source),'emergency':str(self.emergency),'emergency_sha256':digest(self.emergency),'failed_module_sha256':sha,'pid':1,'created':2}
    def verify(self):verify_dimension_rollback(self.path,self.req,self.job,self.failed,self.r)
    def test_failed_request_remains_not_completed(self):
        self.verify();self.r['completed']=True
        with self.assertRaisesRegex(ValueError,'DIMENSION_ROLLBACK_NOT_PROVEN'):self.verify()
    def test_committed_failure_cannot_use_rollback_receipt(self):
        self.failed['committed']=True
        with self.assertRaisesRegex(ValueError,'DIMENSION_FAILURE_STAGE'):self.verify()
    def test_protection_must_still_match(self):
        self.emergency.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'DIMENSION_ROLLBACK_PROTECTION'):self.verify()
    def test_new_candidate_is_not_silently_adopted(self):
        Path(self.job['output']).write_bytes(b'candidate')
        with self.assertRaisesRegex(ValueError,'DIMENSION_ROLLBACK_CHECKPOINT'):self.verify()
    def test_v3_value_failure_requires_exact_module_error_pair(self):
        sha='92a0e76549df13dd23c493c4b88bb04c6b2e7591d23f763964db7c4357e27882'
        self.r['failed_module_sha256']=sha
        (self.root/'test.dispatch.json').write_text(json.dumps({'dll_sha256':sha,'host':{'pid':1,'created':2}}),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'DIMENSION_FAILURE_STAGE'):self.verify()
        self.failed['error']='DIMENSION_NATIVE_VALUE_SCALE_OR_STYLE_MISMATCH'
        Path(self.job['receipt']).write_text(json.dumps(self.failed),encoding='utf-8');self.r['failure_sha256']=digest(self.job['receipt'])
        self.verify()
        self.r['failed_module_sha256']='unknown'
        with self.assertRaisesRegex(ValueError,'DIMENSION_FAILURE_STAGE'):self.verify()
    def test_database_saveas_checkpoint_is_distinct_from_bound_document(self):
        dispatch=self.root/'test.dispatch.json';v=json.loads(dispatch.read_text(encoding='utf-8'));v['document']=str(self.root/'opened.dwg');dispatch.write_text(json.dumps(v),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'DIMENSION_ROLLBACK_LIVE_DOCUMENT'):self.verify()
        self.r['live_document']=v['document'];self.verify()
