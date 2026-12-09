"""Regression for a released read-only missing-layout rejection; no live CAD calls."""
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from cad_runtime import receipts,session
from cad_runtime.storage import digest

KNOWN='d150fac40c802f134ebe7f3341cf80fa85b4e3b9a687364352a20278bc074bad'

class PageMapFailureTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.dwg=self.root/'source.dwg';self.dwg.write_bytes(b'isolated fixture')
        self.dll=self.root/'reader.dll';self.dll.write_bytes(b'fixture reader')
        self.adapter=self.root/'adapter.dll';self.adapter.write_bytes(b'fixture adapter')
        self.rp=self.root/'read.receipt.json';self.jp=self.root/'read.job.json';self.qp=self.root/'request_bound_one.json';self.dp=self.root/'read.dispatch.json'
        self.job={'input':str(self.dwg),'input_sha256':digest(self.dwg),'receipt':str(self.rp),'layout':'布局1'}
        self.receipt={'status':'PAGE_MAP_READ_FAILED','source_sha256':digest(self.dwg),'error':'System.InvalidOperationException: LAYOUT_NOT_FOUND:布局1\r\n   在 NativePageMapV1.Run()','dwg_written':False}
        self.put(self.jp,self.job);self.req={'kind':'page_map','job_path':str(self.jp),'job_sha256':digest(self.jp),'client_request_id':'read'};self.put(self.qp,self.req)
        self.dispatch={'request':str(self.qp),'request_sha256':digest(self.qp),'document':str(self.dwg),'source_sha256':digest(self.dwg),'entry':'HLCADPAGEMAPREADV2','dll':str(self.dll),'dll_sha256':KNOWN}
        self.put(self.dp,self.dispatch);self.put(self.rp,self.receipt)
        base=self.root/'base.json';self.put(base,{k:str(self.dwg) for k in ('garden','planting','terrain')})
        self.host={'pid':10,'created':20,'image':'fixture-acad'}
        self.binding={'session_dir':str(self.root),'base_job':str(base),'base_job_sha256':digest(base),'loaded_dll':str(self.adapter),'loaded_dll_sha256':digest(self.adapter),'host':self.host}
        self.put(self.root/'session_status.json',{'status':'READY_SAME_DOCUMENT','last_saved':str(self.dwg),'last_sha256':digest(self.dwg),'live_document':str(self.dwg),'pid':10})
        self.patch=patch.object(receipts,'digest',side_effect=lambda p:KNOWN if Path(p)==self.dll else digest(p));self.patch.start();self.addCleanup(self.patch.stop)
    def put(self,p,v):p.write_text(json.dumps(v,ensure_ascii=False),encoding='utf-8')
    def snap(self):return session.snapshot(self.binding,lambda pid:self.host)
    def test_exact_failure_settles_without_replay_or_receipt_rewrite(self):
        before={p.name:p.read_bytes() for p in self.root.iterdir()}
        s=self.snap();self.assertTrue(s['can_submit']);self.assertEqual(s['requests'][0]['state'],'RESOLVED_REJECTED')
        self.assertIsNone(s['requests'][0]['saved_output']);self.assertEqual(before,{p.name:p.read_bytes() for p in self.root.iterdir()})
    def test_unknown_or_changed_failure_remains_held(self):
        for change in [{'dwg_written':True},{'source_sha256':'wrong'},{'error':'System.InvalidOperationException: DOCUMENT_CHANGED_DURING_READ'},{'error':self.receipt['error'].replace('布局1','another')},{'status':'OTHER_FAILURE'}]:
            with self.subTest(change=change):
                self.put(self.rp,{**self.receipt,**change});self.assertFalse(self.snap()['can_submit'])
    def test_missing_no_write_flag_remains_held(self):
        v=copy.deepcopy(self.receipt);del v['dwg_written'];self.put(self.rp,v);self.assertFalse(self.snap()['can_submit'])
    def test_dispatch_identity_and_known_implementation_are_required(self):
        for change in [{'request_sha256':'wrong'},{'document':str(self.root/'other.dwg')},{'source_sha256':'wrong'},{'entry':'unknown'},{'dll_sha256':'unknown'}]:
            with self.subTest(change=change):
                self.put(self.dp,{**self.dispatch,**change});self.assertFalse(self.snap()['can_submit'])
    def test_missing_dispatch_remains_held(self):
        self.dp.unlink();self.assertFalse(self.snap()['can_submit'])
    def test_other_pending_work_still_blocks_session(self):
        job=self.root/'other.job.json';self.put(job,{'input':str(self.dwg),'input_sha256':digest(self.dwg),'receipt':str(self.root/'not-yet.json')})
        self.put(self.root/'request_other.json',{'kind':'page_map','client_request_id':'other','job_path':str(job),'job_sha256':digest(job)})
        s=self.snap();self.assertFalse(s['can_submit']);self.assertEqual(next(r for r in s['requests'] if r['id']=='read')['state'],'RESOLVED_REJECTED')
    def test_generic_native_failure_still_blocks_session(self):
        self.put(self.root/'session_failure.json',{'status':'HOLD'});self.assertFalse(self.snap()['can_submit'])
    def test_cannot_reclassify_mutating_job(self):
        self.job['output']=str(self.root/'output.dwg');self.put(self.jp,self.job);self.req['job_sha256']=digest(self.jp);self.put(self.qp,self.req)
        self.dispatch['request_sha256']=digest(self.qp);self.put(self.dp,self.dispatch);self.assertFalse(self.snap()['can_submit'])

if __name__=='__main__':unittest.main()
