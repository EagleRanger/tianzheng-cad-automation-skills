import json,tempfile,unittest
from pathlib import Path
from cad_runtime.storage import digest
from cad_runtime.receipts import verify_viewport_restore_recovery

class ViewportRestoreRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        def put(name,data):
            p=self.root/name;p.write_text(json.dumps(data),encoding='utf-8');return str(p)
        source=put('reference.dwg',{});checkpoint=put('checkpoint.dwg',{'saved':True});protection=put('protected.dwg',{'unsaved':True});doc=str(self.root/'live.dwg')
        self.job={'input':checkpoint,'input_sha256':digest(checkpoint),'source':source,'source_sha256':digest(source),'output':str(self.root/'absent.dwg'),'receipt':str(self.root/'failure.json')}
        self.failed={'status':'BOUND_MODULE_FAILED','committed':True,'write_started':True,'stage':'restore_viewport','error':'ObjectIdCollection.get_Item NativeViewportRestoreV1.Apply'}
        put('failure.json',self.failed);jp=put('job.json',self.job);self.req={'kind':'viewport_restore','client_request_id':'test','job_sha256':digest(jp)};self.path=Path(put('request_test.json',self.req))
        sha='7ab2d4f1f2bc960fe818181af2d97a66b5ae8bff31a68ad93b79dc6b0107955b';put('test.dispatch.json',{'dll_sha256':sha,'host':{'pid':1,'created':2},'document':doc})
        sw=put('switch.json',{'status':'CURRENT_SAVED_BEFORE_SWITCH','source':doc,'saved':protection,'sha256':digest(protection),'next':checkpoint,'pid':1})
        self.r={'status':'VIEWPORT_RESTORE_CHECKPOINT_RECOVERED','completed':False,'replayed':False,'failed_candidate_adopted':False,'live_saved_before_switch':True,'original_failure_preserved':True,'source_layout_retained':True,'request':str(self.path),'request_sha256':digest(self.path),'job_sha256':digest(jp),'failure_sha256':digest(self.job['receipt']),'checkpoint':checkpoint,'checkpoint_sha256':digest(checkpoint),'reference':source,'reference_sha256':digest(source),'protection':protection,'protection_sha256':digest(protection),'switch_receipt':sw,'switch_receipt_sha256':digest(sw),'failed_module_sha256':sha,'pid':1,'created':2,'previous_live_document':doc,'live_document':checkpoint}
    def verify(self):verify_viewport_restore_recovery(self.path,self.req,self.job,self.failed,self.r)
    def test_exact_failure_can_settle_as_rejected(self):self.verify()
    def test_new_output_prevents_rollback_receipt(self):
        Path(self.job['output']).write_bytes(b'new')
        with self.assertRaisesRegex(ValueError,'RECOVERY_CHECKPOINT'):self.verify()
    def test_cannot_claim_business_completion(self):
        self.r['completed']=True
        with self.assertRaisesRegex(ValueError,'NOT_RECOVERED'):self.verify()
    def test_different_module_or_host_rejected(self):
        self.r['pid']=2
        with self.assertRaisesRegex(ValueError,'IMPLEMENTATION'):self.verify()
    def test_preserved_unsaved_file_is_required(self):
        Path(self.r['protection']).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'NATIVE_PROTECTION'):self.verify()
    def test_other_commit_failure_not_misclassified(self):
        self.failed['stage']='save'
        with self.assertRaisesRegex(ValueError,'FAILURE_STAGE'):self.verify()

if __name__=='__main__':unittest.main()
