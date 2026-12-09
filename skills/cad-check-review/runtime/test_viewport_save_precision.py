import json,tempfile,unittest
from pathlib import Path
from cad_runtime.storage import digest,encode
from cad_runtime.receipts import verify_viewport_save_resolution
from cad_runtime.common import ClientError

class SavedPrecisionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        def blob(name):
            p=self.root/name;p.write_bytes(name.encode());return str(p)
        self.request=self.root/'request.json'
        inp=blob('input.dwg');source=blob('source.dwg');out=blob('candidate.dwg')
        baseline=blob('candidate.dwg.input.dwg');protection=blob('protected.dwg')
        failure=self.root/'failed.json';failure.write_bytes(encode({'status':'original'}))
        self.job={'input':inp,'input_sha256':digest(inp),'source':source,'source_sha256':digest(source),'output':out,'receipt':str(failure)}
        self.request.write_bytes(encode({'kind':'viewport_camera','job_sha256':'1'*64}))
        self.failed={'status':'VIEWPORT_SIDE_FAILED','active_document_changed':False,'candidate_exists':True,
                     'source_sha256':digest(inp),'error':'System.InvalidOperationException: NATIVE_SAVE_CHANGED'}
        switch=self.root/'switch.json'
        switch.write_bytes(encode({'status':'CURRENT_SAVED_BEFORE_SWITCH','next':out,'saved':protection,'sha256':digest(protection),'pid':123}))
        self.resolved={'status':'SAVED_STILL_OPEN','request':str(self.request),'request_sha256':digest(self.request),'job_sha256':'1'*64,
                       'failure':str(failure),'failure_sha256':digest(failure),'source_sha256':digest(inp),'reference_sha256':digest(source),
                       'output':out,'sha256':digest(out),'live_document':out,'baseline':baseline,'baseline_sha256':digest(baseline),
                       'failed_module_sha256':'1156b657c8583561033cb2b8cd9cca0b562ec4b6db309657c15b3b3cabb7f083',
                       'switch_receipt':str(switch),'switch_receipt_sha256':digest(switch),'protection':protection,
                       'protection_sha256':digest(protection),'pid':123,
                       'recovery':{'status':'SAVED_CAMERA_SAVE_NORMALIZATION_RECOVERED','replayed':False,'candidate_rewritten':False,
                                   'prior_live_protection_saved':True,'original_failure_preserved':True,'width_height_tolerance':1e-9,
                                   'live_system_paper_ui_only':True,
                                   'system_viewports_before':[{'native_number':1,'native_first_viewport_confirmed':True,'fields':['width','height','camera.center','camera.scale']}],
                                   'system_viewports_after':[{'native_number':1,'native_first_viewport_confirmed':True,'fields':['width','height','camera.center','camera.scale']}],
                                   'all_other_paper_fields_exact':True,'source_camera_verified':True,'model_unchanged':True}}
        root=blob('root.dwg')
        parent_job=self.root/'parent_job.json';parent_receipt=self.root/'parent_receipt.json';parent_request=self.root/'parent_request.json'
        parent_receipt.write_bytes(encode({'status':'SAVED_STILL_OPEN','output':inp,'sha256':digest(inp),'pid':123}))
        parent_job.write_bytes(encode({'input':root,'input_sha256':digest(root),'output':inp,'receipt':str(parent_receipt)}))
        parent_request.write_bytes(encode({'kind':'paper_patch','job_path':str(parent_job),'job_sha256':digest(parent_job)}))
        self.resolved['recovery']['reference_lineage']={'root':root,'root_sha256':digest(root),'root_native_role_verified':True,'metadata_only':True,
            'saved_lineage':[{'request':str(parent_request),'request_sha256':digest(parent_request),'receipt_sha256':digest(parent_receipt)}]}
    def verify(self):
        verify_viewport_save_resolution(self.request,self.job,self.failed,self.resolved)
    def test_exact_saved_recovery_accepted(self):
        self.verify()
    def test_native_reference_root_role_is_required(self):
        self.resolved['recovery']['reference_lineage']['root_native_role_verified']=False
        with self.assertRaisesRegex(ClientError,'REFERENCE_ROOT_PROOF'):self.verify()
    def test_saved_lineage_cannot_be_changed(self):
        lineage=self.resolved['recovery']['reference_lineage']
        Path(lineage['saved_lineage'][0]['request']).write_bytes(encode({'kind':'wrong'}))
        with self.assertRaises((ClientError,KeyError)):self.verify()
    def test_replay_is_never_accepted(self):
        self.resolved['recovery']['replayed']=True
        with self.assertRaisesRegex(ClientError,'RECOVERY_FLAGS'):self.verify()
    def finalization(self):
        prior=self.root/'prior_recovery_error.json'
        prior.write_bytes(encode({'status':'SAVED_CAMERA_RECOVERY_FAILED','error':'System.InvalidOperationException: LIVE_SAVED_CAMERA_CHANGED'}))
        self.resolved.update(prior_recovery_failure=str(prior),prior_recovery_failure_sha256=digest(prior))
        self.resolved['recovery'].update(finalization_only=True,document_switched=False,dwg_written=False,dbmod_unchanged=True)
    def test_existing_switched_candidate_can_finish_without_another_write(self):
        self.finalization();self.verify()
    def test_finalizer_cannot_claim_another_switch(self):
        self.finalization();self.resolved['recovery']['document_switched']=True
        with self.assertRaisesRegex(ClientError,'FINALIZE_MUST_NOT'):self.verify()
    def test_camera_cannot_have_already_switched_in_this_failure_branch(self):
        self.failed['active_document_changed']=True
        with self.assertRaisesRegex(ClientError,'FAILURE_NOT_MATCHED'):self.verify()
    def test_tolerance_cannot_be_relaxed(self):
        self.resolved['recovery']['width_height_tolerance']=1e-6
        with self.assertRaisesRegex(ClientError,'RECOVERY_FLAGS'):self.verify()
    def test_changed_candidate_is_rejected(self):
        Path(self.job['output']).write_bytes(b'changed')
        with self.assertRaisesRegex(ClientError,'CANDIDATE_CHANGED'):self.verify()
    def test_changed_protection_is_rejected(self):
        Path(self.resolved['protection']).write_bytes(b'changed')
        with self.assertRaisesRegex(ClientError,'PROTECTION_CHANGED'):self.verify()
    def test_floating_viewport_cannot_claim_system_window_exception(self):
        self.resolved['recovery']['system_viewports_before'][0]['native_number']=2
        with self.assertRaisesRegex(ClientError,'SYSTEM_WINDOW_PROOF'):self.verify()
    def test_system_window_camera_fields_cannot_be_exempted(self):
        self.resolved['recovery']['system_viewports_after'][0]['fields'].append('camera')
        with self.assertRaisesRegex(ClientError,'SYSTEM_WINDOW_PROOF'):self.verify()

if __name__=='__main__':unittest.main()
