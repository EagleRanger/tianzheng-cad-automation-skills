import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"cad-check-review"/"scripts"))
from cad_dispatch_contract import apply_program_delivery, check_program_args
from cad_project_assembly import group_companion_sheets

class TestDelivery(unittest.TestCase):
    def setUp(self):
        self.args=dict(threadId='exec',hostId='local',prompt='同号\n图纸')
        self.notice=dict(status='desktop_send_required',native_send_args=self.args)
    def test_typed_local_after_role_check(self):
        for event in ('business_request','review_defect','review_instruction','返修差异','校审判定','接口交付执行'):
            s=apply_program_delivery(self.notice,event,'exec')['native_send_args']
            self.assertEqual(s,{**self.args,"model":"gpt-6.2-sol","thinking":"low"})
            self.assertEqual(check_program_args(s,event,'exec'),self.args)
        self.assertNotIn('model',self.args)
    def test_no_override_elsewhere(self):
        for event in ('review_complete','ordinary_progress','共享接口问题','execution_result','图面送审','execution_question'):
            self.assertIs(apply_program_delivery(self.notice,event,'exec'),self.notice)
        for change in [dict(hostId='durable'),dict(model='manual'),dict(thinking='medium'),dict(threadId='unbound')]:
            n=dict(self.notice,native_send_args={**self.args,**change})
            self.assertIs(apply_program_delivery(n,'business_request','exec'),n)
        self.assertIs(apply_program_delivery(self.notice,'business_request','exec',preserve_selection=True),self.notice)
        n=dict(status='queued',queue={})
        self.assertIs(apply_program_delivery(n,'business_request','exec'),n)
    def test_reject_unauthorized_model_fields(self):
        for change in [dict(model='other'),dict(model='gpt-6.2-sol',thinking='high'),dict(thinking='low')]:
            with self.assertRaises(ValueError):
                check_program_args({**self.args,**change},'business_request','exec')
    def test_batch_only_when_group_complete(self):
        items=[dict(code=i,title='园路尺寸定位图（'+str(j+1)+'/2）',model='a',family='dimensions',mode='绘制') for j,i in enumerate(('D1','D2'))]
        self.assertEqual([x.get('review_batch') for x in group_companion_sheets(items)],['D1..D2']*2)
        self.assertNotIn('review_batch',items[0])
        for rows in [items[:1],items[::-1],[items[0],dict(items[1],model='b')],
                    [items[0],dict(items[1],workstream='other')],[items[0],dict(items[1],scale=300)],
                    [items[0],dict(items[1],review_batch='fixed')]]:
            self.assertEqual(group_companion_sheets(rows),rows)

if __name__=="__main__":unittest.main()
