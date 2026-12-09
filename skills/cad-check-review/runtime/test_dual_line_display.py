import copy,tempfile,unittest
from cad_runtime.protocol import validate
from cad_runtime.planning import build_job
from cad_runtime.common import ClientError

class DualLineDisplayTests(unittest.TestCase):
    def params(self):
        return {'items':[{'handle':'FEA3','layer':'DIM_LEAD','layout':'Plant',
            'expected':{'up':'堤脚造滩','down':'自然修复','height':'5.0','scale':1,'rotation':0,
                        'grips':[[0,4,0],[18,4,0],[0,0,0],[16.5,10.5,0],[16.5,2.5,0]]},
            'display_delta':[0,8,0]}]}
    def test_full_expected_display_mode_reaches_native_job(self):
        p=self.params();validate('groundcover_update',p)
        with tempfile.TemporaryDirectory() as d:
            j=build_job({'session_dir':d},'groundcover_update',p,'dual',{'can_submit':True,'issues':[],
                'saved_checkpoint':{'last_saved':d+'/source.dwg','last_sha256':'x'}})
            self.assertEqual(j['items'][0]['display_delta'],[0,8,0])
            self.assertEqual(j['items'][0]['expected'],p['items'][0]['expected'])
            self.assertNotIn('grips',j['items'][0])
    def test_mode_cannot_change_text_scale_or_anchor_targets(self):
        for key,value in [('up_text','changed'),('down_text',''),('scale',2),('rotation',15),('text_grip',[0,0,0]),('grips',[[0,1,0],[5,1,0],[1,0,0]])]:
            p=self.params();p['items'][0][key]=value
            with self.subTest(key=key),self.assertRaisesRegex(ClientError,'DISPLAY_MOVE_ONLY_REQUIRED'):validate('groundcover_update',p)
    def test_partial_or_single_line_expected_rejected(self):
        for change in ('partial','single','four','six'):
            p=self.params();e=p['items'][0]['expected']
            if change=='partial':p['items'][0]['expected']={'up':e['up'],'down':e['down']}
            elif change=='single':e['down']=''
            elif change=='four':e['grips'].pop()
            else:e['grips'].append([1,2,0])
            with self.subTest(change=change),self.assertRaises(ClientError):validate('groundcover_update',p)
    def test_invalid_or_nonplanar_delta_rejected(self):
        for d in ([0,0,0],[1,0,1],[float('nan'),0,0],[True,0,0],[1,2],None):
            p=self.params();p['items'][0]['display_delta']=d
            with self.subTest(delta=d),self.assertRaises(ClientError):validate('groundcover_update',p)

if __name__=='__main__':unittest.main()
