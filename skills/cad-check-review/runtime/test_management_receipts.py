import json
import tempfile
import unittest
from pathlib import Path

from cad_runtime.project_flow import START,END,packet
from cad_runtime.management_receipts import hook,send_check,SEND_TOOL,native_send_succeeded


class ReceiptGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.md=self.root/'checklist.md';self.state=self.root/'state.json';self.receipts=self.root/'receipts.jsonl'
        self.nodes=[{'id':'repair','title':'repair','owner':'执行','after':[],'state':'pending'},
                    {'id':'review','title':'review','owner':'校审','after':['repair'],'state':'pending'},
                    {'id':'final','title':'final','owner':'管理','after':['review'],'state':'pending'}]
        self.write_flow()
        self.state.write_text(json.dumps({'CAD_review_20261027':{'supervision':{
            'destination_thread':'manager','execution_thread':'writer','review_thread':'reviewer'}}}),encoding='utf-8')
    def write_flow(self):
        self.md.write_text(START+json.dumps({'schema':1,'scope':'batch','nodes':self.nodes})+END,encoding='utf-8')
    def args(self,event='程序故障',sender='执行',payload=None):
        p=packet(self.md,self.state,event,sender,payload or {'issue':'Missing field','manager_request':'Repair native field reader'})
        return {k:p[k] for k in ('threadId','hostId','prompt')}
    def event(self,args=None,session='writer',phase='PreToolUse',response=None):
        return {'session_id':session,'tool_name':SEND_TOOL,'tool_input':args or self.args(),
                'hook_event_name':phase,'tool_use_id':'call1','tool_response':response}
    def run_hook(self,event):return hook(event,self.md,self.state,self.receipts)
    def denied(self,event):return self.run_hook(event)['hookSpecificOutput']['permissionDecision']=='deny'
    def test_raw_progress_to_manager_rejected(self):
        for text in ['已保存，请核图','5个对象位置已调整','普通成功回执']:
            self.assertTrue(self.denied(self.event({'threadId':'manager','prompt':text})))
    def test_real_interface_failure_allowed_without_fake_error(self):
        self.assertEqual({},self.run_hook(self.event()))
        row=json.loads(self.receipts.read_text(encoding='utf-8').splitlines()[-1])
        self.assertEqual('DELIVERY_ATTEMPT',row['status']);self.assertIn('issued_utc',row)
        self.assertFalse(row['business_replay_on_delivery_failure'])
    def test_unsettled_request_is_not_a_manager_fault(self):
        payload={'issue':'switch超过2分钟','observed':'SWITCH_NOT_SETTLED','manager_request':'请恢复'}
        p=packet(self.md,self.state,'程序故障','执行',payload)
        self.assertFalse(p['send']);self.assertNotIn('threadId',p)
        old={'threadId':'manager','prompt':json.dumps({'事项':'程序故障','内容':payload})}
        self.assertTrue(self.denied(self.event(old)))
    def test_confirmed_failure_after_pending_remains_reportable(self):
        a=self.args(payload={'issue':'SWITCH_NOT_SETTLED后宿主已退出',
            'error_code':'HOST_EXITED','manager_request':'按保存稿恢复专属宿主','evidence':['existing.json']})
        self.assertEqual({},self.run_hook(self.event(a)))
    def test_manager_packet_keeps_facts_without_repeated_rules(self):
        payload={'issue':'Missing field','manager_request':'Repair reader','evidence':['source.json']}
        body=json.loads(self.args(payload=payload)['prompt'])
        self.assertEqual(payload,body['内容'])
        self.assertNotIn('结束检查',body);self.assertNotIn('管理自测边界',body)
        self.assertIn('规则入口',body)
    def test_other_chats_and_direct_review_routes_untouched(self):
        for sender,target in [('writer','reviewer'),('reviewer','writer'),('other','manager'),('manager','writer')]:
            self.assertEqual({},self.run_hook(self.event({'threadId':target,'prompt':'ordinary handoff'},sender)))
    def test_no_other_tool_interception(self):
        e=self.event();e['tool_name']='mcp__cad__inspect';self.assertEqual({},self.run_hook(e))
    def test_blank_manager_request_blocked_even_with_event_name(self):
        args={'threadId':'manager','prompt':json.dumps({'事项':'程序故障','内容':{'issue':'Saved'}})}
        self.assertTrue(self.denied(self.event(args)))
    def test_module_feedback_and_engineering_return_not_manager_events(self):
        for name in ['模块反馈','返修差异','图面送审']:
            self.assertTrue(self.denied(self.event({'threadId':'manager','prompt':json.dumps({'事项':name,'内容':{'issue':'x'}})})))
    def test_appended_engineering_body_cannot_bypass(self):
        a=self.args();b=json.loads(a['prompt']);b['工程正文']='Inspect each drawing';a['prompt']=json.dumps(b)
        self.assertTrue(self.denied(self.event(a)))
    def test_model_and_host_override_blocked(self):
        for key,value in [('model','anything'),('hostId','other-host')]:
            a=self.args();a[key]=value;self.assertTrue(self.denied(self.event(a)))
    def test_user_choice_keeps_question_only(self):
        a=self.args('用户取舍',payload={'issue':'conflict','question':'A or B?','why_user_required':'Conflicting user-approved sources'})
        self.assertEqual({},self.run_hook(self.event(a)))
        self.assertNotIn('共享MD需求与验收',json.loads(a['prompt']))
    def supplement(self,**changes):
        return {'issue':'登记用户明确补充','user_text':'道牙用标准图已有的150道牙',
                'source_thread_id':'writer','source_message_id':'human-1','node':'repair',**changes}
    def test_explicit_user_supplement_can_register_without_question(self):
        for role,session in [('执行','writer'),('校审','reviewer')]:
            a=self.args('用户补充',role,self.supplement())
            self.assertEqual({},self.run_hook(self.event(a,session=session)))
            body=json.loads(a['prompt'])
            self.assertNotIn('待答接续',body)
            self.assertIn('登记接续',body)
    def test_supplement_requires_source_and_rejects_review_payload(self):
        for changes in [{'source_message_id':''},{'source_thread_id':'another-project'},
                        {'node':'unknown'},{'candidate':'draft.dwg'},
                        {'observed':'局部对象已通过'},{'question':'是否同意'},
                        {'requirement_ids':['not-a-requirement']},{'attachments':'image.png'}]:
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                self.args('用户补充',payload=self.supplement(**changes))
    def test_same_human_message_deduplicates_across_sender_and_summary(self):
        a=self.args('用户补充',payload=self.supplement())
        self.run_hook(self.event(a,phase='PostToolUse',response={
            'content':[{'type':'text','text':'{"threadId":"manager"}'}],'isError':False}))
        b=self.args('用户补充','校审',self.supplement(issue='换摘要不能重发'))
        self.assertTrue(self.denied(self.event(b,session='reviewer')))
        c=self.args('用户补充',payload=self.supplement(source_message_id='human-2'))
        self.assertEqual({},self.run_hook(self.event(c)))
    def test_partial_review_cannot_be_reported_as_whole_result(self):
        with self.assertRaisesRegex(ValueError,'WHOLE_REVIEW_NOT_COMPLETE'):
            self.args('整项结论','校审',{'issue':'12 pages reviewed','result':'PASS','evidence':['proof']})
    def test_whole_completed_review_can_reach_manager_before_manager_node(self):
        for n in self.nodes[:2]:n['state']='done'
        self.nodes[1]['evidence']={'candidate':'saved.dwg','sha256':'abc'};self.write_flow()
        a=self.args('整项结论','校审',{'issue':'Whole review passed','result':'PASS','evidence':['proof'],
                                    'candidate':'saved.dwg','sha256':'abc'})
        self.assertEqual({},self.run_hook(self.event(a,session='reviewer')))
        self.assertTrue(self.denied(self.event(a,session='writer')))

    def staged_whole(self):
        for n in self.nodes[:2]:n['state']='done'
        self.nodes[1]['evidence']={'candidate':'saved.dwg','sha256':'abc'}
        self.nodes.extend([
            {'id':'later-repair','title':'later repair','owner':'执行','after':['final'],'state':'pending'},
            {'id':'later-review','title':'later review','owner':'校审','after':['later-repair'],'state':'pending'}])
        self.write_flow()
        return {'issue':'Current stage reviewed','node':'review','result':'PASS','evidence':['proof'],'candidate':'saved.dwg','sha256':'abc'}
    def test_explicit_completed_stage_not_blocked_by_future_stage(self):
        payload=self.staged_whole();a=self.args('整项结论','校审',payload)
        self.assertEqual({},self.run_hook(self.event(a,session='reviewer')))
        self.assertEqual('pending',self.nodes[3]['state'])
    def test_explicit_stage_blocks_current_unfinished_work(self):
        for index in (0,1):
            with self.subTest(index=index):
                payload=self.staged_whole();self.nodes[index]['state']='pending';self.write_flow()
                with self.assertRaisesRegex(ValueError,'WHOLE_REVIEW_NOT_COMPLETE'):self.args('整项结论','校审',payload)
                self.nodes=self.nodes[:3]
    def test_explicit_stage_blocks_stale_completion(self):
        from unittest.mock import patch
        payload=self.staged_whole()
        with patch('cad_runtime.project_flow.pending_nodes',return_value=[{**self.nodes[1],'reason':'latest requirement not covered'}]):
            with self.assertRaisesRegex(ValueError,'WHOLE_REVIEW_NOT_COMPLETE'):self.args('整项结论','校审',payload)
    def test_stage_requires_exact_selected_review_artifact(self):
        payload=self.staged_whole();self.nodes.extend([{'id':'other-review','title':'other','owner':'校审','after':[],'state':'done','evidence':{'candidate':'other.dwg','sha256':'other'}}]);self.write_flow()
        with self.assertRaisesRegex(ValueError,'WHOLE_REVIEW_VERSION_MISMATCH'):
            self.args('整项结论','校审',{**payload,'candidate':'other.dwg','sha256':'other'})
    def test_stage_rejects_unknown_or_non_review_node(self):
        payload=self.staged_whole()
        for node in ('unknown','repair','final'):
            with self.subTest(node=node),self.assertRaisesRegex(ValueError,'WHOLE_REVIEW_NODE'):
                self.args('整项结论','校审',{**payload,'node':node})
    def test_legacy_unscoped_whole_still_blocks_future_work(self):
        payload=self.staged_whole();payload.pop('node')
        with self.assertRaisesRegex(ValueError,'WHOLE_REVIEW_NOT_COMPLETE'):self.args('整项结论','校审',payload)
    def test_scope_keeps_parallel_same_requirement_but_excludes_downstream(self):
        from cad_runtime.project_flow import whole_review_scope
        self.nodes[1]['requirement_ids']=['r51']
        self.nodes.extend([
            {'id':'parallel','owner':'执行','after':[],'requirement_ids':['r51']},
            {'id':'later','owner':'执行','after':['final'],'requirement_ids':['r51','r52']},
            {'id':'unrelated','owner':'执行','after':[],'requirement_ids':['r52']}])
        selected,scope=whole_review_scope({'nodes':self.nodes},'review')
        self.assertEqual({'repair','review','parallel'},scope)

    def retraction(self):
        self.nodes[0]['state']='done'
        self.nodes[1].update(state='pending',reopen_reason='one boundary requires evidence',
                            previous_submissions=[{'path':'old-review.json','candidate':'saved.dwg','sha256':'abc'}])
        self.write_flow()
        return {'issue':'Previous whole conclusion withdrawn pending evidence','node':'review',
                'candidate':'saved.dwg','sha256':'abc','withdrawn_evidence':'old-review.json','evidence':['boundary.json']}

    def test_reopened_review_can_retract_whole_result(self):
        p=self.retraction();a=self.args('结论撤回','校审',p)
        self.assertEqual({},self.run_hook(self.event(a,session='reviewer')))
        self.assertTrue(self.denied(self.event(a,session='writer')))
        self.assertIn('状态接续',json.loads(a['prompt']))
        with self.assertRaisesRegex(ValueError,'WHOLE_REVIEW_NOT_COMPLETE'):
            self.args('整项结论','校审',{'issue':'not yet passed','candidate':'saved.dwg','sha256':'abc','evidence':['x'],'result':'PASS'})

    def test_retraction_rejects_unrelated_stale_and_unreopened_result(self):
        p=self.retraction()
        for change in ({'node':'repair'},{'candidate':'another.dwg'},{'withdrawn_evidence':'older-review.json'},
                       {'sha256':'changed'},{'observed':'detailed drawing review'},{'evidence':[]}):
            with self.subTest(change=change),self.assertRaises(ValueError):self.args('结论撤回','校审',{**p,**change})
        self.nodes[1]['state']='done';self.write_flow()
        with self.assertRaisesRegex(ValueError,'RETRACTION_REOPENED_REVIEW_REQUIRED'):self.args('结论撤回','校审',p)
        self.nodes[1]['state']='pending';self.nodes[2]['state']='done';self.write_flow()
        with self.assertRaisesRegex(ValueError,'RETRACTION_FINAL_NOT_REOPENED'):self.args('结论撤回','校审',p)

    def test_retraction_deduplicates_changed_summary_for_same_withdrawn_result(self):
        p=self.retraction();a=self.args('结论撤回','校审',p)
        self.run_hook(self.event(a,session='reviewer',phase='PostToolUse',response={'content':[{'type':'text','text':'{"threadId":"manager"}'}],'isError':False}))
        b=self.args('结论撤回','校审',{**p,'issue':'same withdrawal new summary'})
        self.assertTrue(self.denied(self.event(b,session='reviewer')))
    def test_whole_result_requires_matching_saved_review_version(self):
        for n in self.nodes[:2]:n['state']='done'
        self.nodes[1]['evidence']={'candidate':'saved.dwg','sha256':'abc'};self.write_flow()
        with self.assertRaisesRegex(ValueError,'WHOLE_REVIEW_VERSION_MISMATCH'):
            self.args('整项结论','校审',{'issue':'Whole review passed','result':'PASS','evidence':['proof'],
                                     'candidate':'other.dwg','sha256':'abc'})
    def test_success_receipt_deduplicates_and_new_fact_can_send(self):
        a=self.args();self.run_hook(self.event(a,phase='PostToolUse',response={
            'content':[{'type':'text','text':json.dumps({'threadId':'manager','status':'queued'})}]}))
        self.assertTrue(self.receipts.exists());self.assertTrue(self.denied(self.event(a)))
        self.assertEqual({},self.run_hook(self.event(self.args(payload={'issue':'New failure','manager_request':'Repair other field'}))))
    def test_failed_or_unrecognized_send_does_not_create_success(self):
        for response in [{'isError':True},{'effect':'template_only_not_sent'},
                         {'threadId':'other','status':'queued'},{'content':[{'type':'text','text':'unknown'}]}]:
            self.run_hook(self.event(phase='PostToolUse',response=response))
            rows=[json.loads(x) for x in self.receipts.read_text(encoding='utf-8').splitlines()]
            self.assertTrue(all(x['status']=='DELIVERY_UNCONFIRMED' for x in rows))
            self.assertTrue(all(x['native_started_utc'] is None and not x['business_replay_on_delivery_failure'] for x in rows))
            self.assertFalse(native_send_succeeded(response,'manager'))
    def test_observed_native_ack_requires_success_wrapper(self):
        response={'content':[{'type':'text','text':'{"threadId":"manager"}'}],'isError':False}
        self.assertTrue(native_send_succeeded(response,'manager'))
        self.run_hook(self.event(phase='PostToolUse',response=response))
        self.assertTrue(self.denied(self.event()))
        self.assertFalse(native_send_succeeded({'threadId':'manager'},'manager'))
    def test_oversize_payload_rejected(self):
        with self.assertRaisesRegex(ValueError,'MANAGER_RECEIPT_TOO_LONG'):
            self.args(payload={'issue':'x'*2400,'manager_request':'fix'})


    def test_structured_peer_delivery_is_direct_and_timed(self):
        payload={'issue':'ready for review','candidate':'same.dwg','sha256':'a'*64,'scope':['original1'],'evidence':['existing.json']}
        a=self.args('图面送审','执行',payload)
        self.assertEqual(a['threadId'],'reviewer')
        ident=json.loads(a['prompt'])['派单身份']
        self.assertEqual(ident['source_thread_id'],'writer')
        self.assertEqual({},self.run_hook(self.event(a)))
        ack={'content':[{'type':'text','text':'{"threadId":"reviewer"}'}],'isError':False}
        self.assertEqual({},self.run_hook(self.event(a,phase='PostToolUse',response=ack)))
        rows=[json.loads(x) for x in self.receipts.read_text(encoding='utf-8').splitlines()]
        self.assertEqual(['DELIVERY_ATTEMPT','SENT'],[x['status'] for x in rows])
        self.assertEqual(rows[0]['delivery_id'],rows[1]['delivery_id'])
        self.assertTrue(self.denied(self.event(a)))
        self.assertNotIn('manager',[x['target'] for x in rows])

    def test_failed_delivery_can_reconcile_same_packet_without_business_replay(self):
        a=self.args();before=self.md.read_bytes()
        self.run_hook(self.event(a,phase='PostToolUse',response={'isError':True,'content':[{'type':'text','text':'Transport closed'}]}))
        b=self.args()
        self.assertEqual(json.loads(a['prompt'])['派单身份'],json.loads(b['prompt'])['派单身份'])
        self.assertEqual('ALLOW',send_check(self.md,self.state,'writer',b,self.receipts)['decision'])
        self.assertEqual(before,self.md.read_bytes())

    def test_suggestion_has_no_delivery_target(self):
        result=packet(self.md,self.state,'返修差异','校审',{'issue':'could look nicer','suggestion_only':True})
        self.assertFalse(result['send']);self.assertNotIn('threadId',result)

if __name__=='__main__':unittest.main()
