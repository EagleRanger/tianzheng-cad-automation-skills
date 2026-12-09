import copy,unittest,json,tempfile
from pathlib import Path
from cad_runtime.storage import digest
from recover_cad_reference_switch import validate_failure,validate_saved_lineage,validate_viewport_failure,saved_chain
class SavedChainEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.folder=Path(self.tmp.name).resolve()
        self.root=self.folder/'reference.dwg';self.root.write_bytes(b'original-reference');self.output=self.folder/'saved.dwg';self.output.write_bytes(b'edited-output')
        self.registration=self.folder/'registration.json';self.put(self.registration,{'status':'SOURCE_REGISTERED_NO_DRAWING_CHANGE','role':'reference','pid':123,'document_unchanged':True,'dwg_written':False,'registered_path':str(self.root),'registered_sha256':digest(self.root)})
        self.receipt=self.folder/'saved.receipt.json';self.put(self.receipt,{'status':'SAVED_STILL_OPEN','pid':123,'output':str(self.output),'sha256':digest(self.output)})
        self.job=self.folder/'saved.job.json';self.put(self.job,{'input':str(self.root),'input_sha256':digest(self.root),'output':str(self.output),'receipt':str(self.receipt)})
        self.request=self.folder/'request_saved.json';self.put(self.request,{'kind':'erase','job_path':str(self.job),'job_sha256':digest(self.job)})
    def put(self,path,value):path.write_text(json.dumps(value),encoding='utf-8')
    def test_exact_saved_chain_and_unrelated_request_ignored(self):
        self.put(self.folder/'read.job.json',{'receipt':str(self.folder/'not-created.json')});self.put(self.folder/'request_read.json',{'job_path':str(self.folder/'read.job.json')})
        root,chain=saved_chain(self.folder,self.output,[self.registration],123)
        self.assertEqual(root,str(self.root));self.assertEqual(len(chain),1);self.assertEqual(chain[0]['request_sha256'],digest(self.request))
    def test_missing_reference_root_cannot_be_guessed(self):
        with self.assertRaisesRegex(ValueError,'ROOT_MISSING'):saved_chain(self.folder,self.output,[],123)
    def test_changed_output_cannot_inherit_reference_role(self):
        self.output.write_bytes(b'changed-after-receipt')
        with self.assertRaisesRegex(ValueError,'SAVED_IDENTITY'):saved_chain(self.folder,self.output,[self.registration],123)
class ViewportRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.q={'kind':'viewport_camera'};self.job={'output':'candidate.dwg','input_sha256':'source-sha'}
        self.failure={'status':'VIEWPORT_SIDE_FAILED','active_document_changed':True,'candidate_exists':True,'candidate_path':'candidate.dwg','source_sha256':'source-sha','error':'System.InvalidOperationException: TERRAIN_NOT_RESOLVED\n at V736BaseSession.ResolveTerrain(Document target)\n at V736BaseSession.SwitchDocument(Switch job)'}
        self.saved={'status':'CURRENT_SAVED_BEFORE_SWITCH','saved':'candidate.dwg.pre_replace.dwg','next':'candidate.dwg'}
    def test_saved_candidate_activation_failure(self):validate_viewport_failure(self.q,self.job,self.failure,self.saved)
    def test_prewrite_unknown_and_wrong_candidate_rejected(self):
        cases=[('q','kind','erase'),('failure','status','REJECTED_BEFORE_WRITE'),('failure','active_document_changed',False),('failure','candidate_exists',False),('failure','candidate_path','other.dwg'),('failure','source_sha256','other'),('failure','error','eInvalidInput'),('saved','saved','other.dwg'),('saved','next','other.dwg'),('saved','status','FAIL')]
        for target,key,value in cases:
            with self.subTest(target=target,key=key):
                d=copy.deepcopy({'q':self.q,'job':self.job,'failure':self.failure,'saved':self.saved});d[target][key]=value
                with self.assertRaises(ValueError):validate_viewport_failure(**d)
class RecoveryStageTests(unittest.TestCase):
    def setUp(self):
        self.q={'kind':'switch'};self.job={'next_path':'target.dwg','save_path':'saved.dwg'}
        self.failure={'status':'HOLD','live':'target.dwg','error':'System.InvalidOperationException: TERRAIN_NOT_RESOLVED\n at V736BaseSession.ResolveTerrain(Document target)\n at V736BaseSession.SwitchDocument(Switch job)'}
        self.saved={'status':'CURRENT_SAVED_BEFORE_SWITCH','saved':'saved.dwg','next':'target.dwg'}
    def test_proven_post_open_stage(self):validate_failure(self.q,self.job,self.failure,self.saved)
    def test_other_failure_not_recoverable(self):
        for error in ('eFileNotFound','System.InvalidOperationException: TERRAIN_NOT_RESOLVED\n at V736BaseSession.Boot()'):
            with self.subTest(error=error):
                f={**self.failure,'error':error}
                with self.assertRaises(ValueError):validate_failure(self.q,self.job,f,self.saved)
    def test_wrong_document_or_preservation_not_recoverable(self):
        for target,key,value in (('failure','live','other.dwg'),('failure','status','READY'),('saved','status','SAVED_STILL_OPEN'),('saved','saved','other.dwg'),('saved','next','other.dwg'),('q','kind','erase')):
            with self.subTest(target=target,key=key):
                args=copy.deepcopy({'q':self.q,'job':self.job,'failure':self.failure,'saved':self.saved});args[target][key]=value
                with self.assertRaises(ValueError):validate_failure(**args)
class SavedLineageTests(unittest.TestCase):
    def setUp(self):
        self.q={'kind':'groundcover_update'}
        self.job={'input':'reference.dwg','input_sha256':'root-hash','output':'saved.dwg'}
        self.receipt={'status':'SAVED_STILL_OPEN','output':'saved.dwg','sha256':'saved-hash','pid':123}
        self.known={'reference.dwg':'root-hash'}
    def test_reference_saved_output(self):
        self.assertEqual(validate_saved_lineage(self.q,self.job,self.receipt,self.known,123),('saved.dwg','saved-hash'))
    def test_native_switch_save_descendant(self):
        job={**self.job,'save_path':'saved.dwg','next_path':'other.dwg'}
        r={'status':'CURRENT_SAVED_BEFORE_SWITCH','saved':'saved.dwg','next':'other.dwg','sha256':'saved-hash','pid':123}
        self.assertEqual(validate_saved_lineage({'kind':'switch'},job,r,self.known,123),('saved.dwg','saved-hash'))
    def test_chain_requires_each_predecessor(self):
        q={'kind':'erase'};j={'input':'saved.dwg','input_sha256':'saved-hash','output':'later.dwg'}
        r={'status':'SAVED_STILL_OPEN','output':'later.dwg','sha256':'later-hash','pid':123}
        with self.assertRaises(ValueError):validate_saved_lineage(q,j,r,self.known,123)
        self.known.update(dict([validate_saved_lineage(self.q,self.job,self.receipt,self.known,123)]))
        self.assertEqual(validate_saved_lineage(q,j,r,self.known,123),('later.dwg','later-hash'))
    def test_wrong_parent_hash_pid_path_status_rejected(self):
        for target,key,value in [('job','input','unrelated.dwg'),('job','input_sha256','wrong'),('job','output','reference.dwg'),('receipt','pid',456),('receipt','output','other.dwg'),('receipt','status','FAILED')]:
            with self.subTest(target=target,key=key):
                d=copy.deepcopy({'q':self.q,'job':self.job,'receipt':self.receipt,'known':self.known,'pid':123});d[target][key]=value
                with self.assertRaises(ValueError):validate_saved_lineage(**d)
    def test_live_document_name_alone_does_not_prove_parent(self):
        r={**self.receipt,'live_document':'reference.dwg'}
        with self.assertRaises(ValueError):validate_saved_lineage(self.q,{**self.job,'input':'unknown.dwg'},r,self.known,123)
if __name__=='__main__':unittest.main()
