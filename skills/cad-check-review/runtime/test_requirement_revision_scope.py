import copy,json,tempfile,unittest
from pathlib import Path
from cad_runtime import project_flow as pf
from cad_runtime.review_contract import contract,requirement_intent

class RequirementRevisionScopeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.proof=self.root/'proof';self.proof.write_text('saved original evidence')
        self.md=self.root/'checklist.md'
        self.text='## requirements\n### A｜old\n用户原话：保留150\n- [ ] 核原尺寸\n### B｜old independent\n用户原话：原树保留\n- [ ] 核树组\n### C｜current\n用户原话：宽3m\n- [ ] 核断面\n## end\n'
        self.flow={'schema':1,'scope':'fixture','active_batch':{'id':'test','start_marker':'## requirements','end_marker':'## end','heading_pattern':r'^### ([ABC])｜[^\n]*'},'nodes':[
            {'id':k,'owner':'执行','state':'pending','title':k,'requirement_ids':[k],'after':(['A','B'] if k=='C' else [])} for k in 'ABC']}
        self.write()
        for n in self.flow['nodes'][:2]:
            k=n['id'];n.update(state='done',evidence={'requirements_revision':contract(self.md,self.flow,n)['revision'],'requirement_results':[{'id':k,'result':'PASS','evidence':[str(self.proof)],'observed':{k+'.1':'original check'}}]})
        self.write()
    def write(self):self.md.write_text(self.text+pf.START+json.dumps(self.flow)+pf.END,encoding='utf-8')
    def pending(self):return {n['id'] for n in pf.pending_nodes(self.md,pf.read_flow(self.md)[-1])}
    def test_blank_lines_and_repeated_cr_do_not_reopen_done(self):
        before=copy.deepcopy(self.flow['nodes']);self.write();s=self.md.read_text(encoding='utf-8').replace('\n','\r\r\n\r\n');self.md.write_bytes(s.encode())
        self.assertEqual(self.pending(),{'C'});self.assertEqual(self.flow['nodes'],before)
    def test_new_requirement_changes_only_its_scope(self):
        self.text=self.text.replace('宽3m','宽4m');self.write();self.assertEqual(self.pending(),{'C'})
        self.text=self.text.replace('保留150','保留200');self.write();self.assertEqual(self.pending(),{'A','C'})
    def test_progress_before_or_after_instructions_is_not_a_requirement(self):
        self.text=self.text.replace('用户原话：保留150','- 校审最终图形通过（同批）：已核\n执行过程（未验收）：新保存稿\n  证据：file\n用户原话：保留150').replace('### B｜','- 执行结果：完成；校审结果：通过\n- 执行后态（待独立校审）：已保存\n### B｜');self.write()
        self.assertEqual(self.pending(),{'C'})
    def test_user_correction_after_result_is_not_truncated(self):
        self.text=self.text.replace('### B｜','- 执行结果：完成\n用户最新纠正：改成200\n### B｜');self.write();self.assertEqual(self.pending(),{'A','C'})
    def test_engineering_source_note_is_not_a_progress_record(self):
        self.assertIn('校审核量',requirement_intent('- 校审核量：依据有效边界面积191\n- 执行结果：已保存'))
    def test_routing_notes_do_not_hide_following_user_clarification(self):
        self.text=self.text.replace('### B｜','- 管理追源（待答）：进度记录\n本批最新授权与执行接口（日期）：调用入口\n后续研发（条件式授权）：另项目\n### B｜');self.write();self.assertEqual(self.pending(),{'C'})
        self.text=self.text.replace('### B｜','**用户最新澄清：** 改成200\n### B｜');self.write();self.assertEqual(self.pending(),{'A','C'})
    def test_legacy_alias_is_exactly_scoped_and_expires_on_real_change(self):
        n=self.flow['nodes'][0];current=n['evidence']['requirements_revision'];n['evidence']['requirements_revision']='legacy'
        self.flow['active_batch']['revision_migrations']=[{'from':'legacy','to':current,'required_ids':['B']}];self.write();self.assertEqual(self.pending(),{'A','C'})
        self.flow['active_batch']['revision_migrations'][0]['required_ids']=['A'];self.write();self.assertEqual(self.pending(),{'C'})
        self.text=self.text.replace('保留150','保留200');self.write();self.assertEqual(self.pending(),{'A','C'})
    def test_matching_revision_does_not_replace_missing_evidence(self):
        self.proof.unlink();self.assertEqual(self.pending(),{'A','B','C'})
