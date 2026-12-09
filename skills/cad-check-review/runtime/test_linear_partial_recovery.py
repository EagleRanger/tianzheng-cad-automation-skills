import json,tempfile,unittest,copy
from pathlib import Path
from cad_runtime.receipts import verify_linear_partial,settled
from cad_runtime.storage import digest

class LinearPartialRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        def put(name,data):
            p=self.root/name;p.write_text(json.dumps(data),encoding='utf-8');return str(p)
        source=put('source.dwg',{});emergency=put('emergency.dwg',{'two':True});output=put('partial.dwg',{'kept':'A'});diag=put('diag.json',{})
        self.job={'input':source,'input_sha256':digest(source),'output':str(self.root/'failed.dwg'),'receipt':str(self.root/'failure.json'),'items':[{},{}]}
        self.failed={'status':'BOUND_MODULE_FAILED','committed':True,'write_started':True,'replayed':False,'error':'CREATED_NATIVE_ENDPOINTS_MISMATCH','created':['A','B'],'completed_items':[{'handle':'A'}],'emergency':emergency}
        put('failure.json',self.failed);jp=put('job.json',self.job);self.req={'kind':'linear_dimension_create','client_request_id':'test','job_sha256':digest(jp)};self.path=Path(put('request_test.json',self.req))
        sha='237de7b703643f1ede8458f866f729c8c6a1fa69e31bffe1ca697d09e546b2f5';doc=str(self.root/'opened.dwg');put('test.dispatch.json',{'dll_sha256':sha,'host':{'pid':1,'created':2},'document':doc})
        self.r={'status':'PARTIAL_LINEAR_DIMENSION_RECONCILED','completed':False,'replayed':False,'old_native_dimensions_equal':True,'old_entity_inventory_equal':True,'native_save_reopen_verified':True,'request':str(self.path),'request_sha256':digest(self.path),'job_sha256':digest(jp),'failure_sha256':digest(self.job['receipt']),'checkpoint':source,'checkpoint_sha256':digest(source),'emergency':emergency,'emergency_sha256':digest(emergency),'diagnostic':diag,'diagnostic_sha256':digest(diag),'output':output,'sha256':digest(output),'kept':['A'],'erased':['B'],'remaining_item_indices':[1],'failed_module_sha256':sha,'pid':1,'created':2,'live_document':doc}
    def verify(self):verify_linear_partial(self.path,self.req,self.job,self.failed,self.r)
    def test_partial_settles_without_claiming_completion(self):
        self.verify();self.assertTrue(settled({'state':'RESOLVED_PARTIAL'}));self.r['completed']=True
        with self.assertRaisesRegex(ValueError,'LINEAR_PARTIAL_FLAGS'):self.verify()
    def test_scope_cannot_swap_keep_remove_or_omit_remaining(self):
        for key,value in [('kept',['B']),('erased',['A']),('remaining_item_indices',[])]:
            with self.subTest(key=key):
                original=copy.deepcopy(self.r);self.r[key]=value
                with self.assertRaisesRegex(ValueError,'LINEAR_PARTIAL_SCOPE'):self.verify()
                self.r=original
    def test_recovery_does_not_accept_changed_saved_result(self):
        Path(self.r['output']).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'LINEAR_PARTIAL_SAVED_OUTPUT'):self.verify()
    def test_uncommitted_or_unknown_implementation_is_rejected(self):
        self.failed['committed']=False
        with self.assertRaisesRegex(ValueError,'LINEAR_PARTIAL_FAILURE_STAGE'):self.verify()
        self.failed['committed']=True;self.r['failed_module_sha256']='unknown'
        with self.assertRaisesRegex(ValueError,'LINEAR_PARTIAL_IMPLEMENTATION'):self.verify()
    def test_missing_native_readback_cannot_unblock(self):
        self.r['native_save_reopen_verified']=False
        with self.assertRaisesRegex(ValueError,'LINEAR_PARTIAL_FLAGS'):self.verify()
