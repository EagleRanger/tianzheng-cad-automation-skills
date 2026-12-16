import unittest
from copy import deepcopy
from annotation_repair import diff_edits, verify_pa_rename


class EditTests(unittest.TestCase):
    def setUp(self):
        self.base={"status":"READ","sha256":"a"*64,"roots":[
            {"h":"1A","kind":"PA","role":"草地注","word":"草坪","points":[[0,0,0],[2,0,0],[0,2,0],[1,1,0]]}]}
        self.req={"drawing_sha256":"a"*64,"layout":"Model","edits":[
            {"handle":"1A","set":{"up_text":"兰引三号"},"expected":{"down":""}}]}

    def test_text_only_reuses_native_short_payload_and_suppresses_repeat(self):
        before=diff_edits(self.base,self.req)
        self.assertEqual(before["batches"],[{"kind":"groundcover_update","params":{"items":[
            {"handle":"1A","layer":"草地注","expected":{"up":"草坪","down":""},"up_text":"兰引三号"}]}}])
        new=deepcopy(self.base);new["sha256"]="b"*64;new["roots"][0]["word"]="兰引三号"
        new["roots"][0]["points"][3][0]+=1
        self.assertEqual(diff_edits(new,dict(self.req,drawing_sha256="b"*64))["keep"],["1A"])
        save={"status":"SAVED","from":"a"*64,"sha256":"b"*64}
        self.assertEqual(verify_pa_rename(self.base,new,self.req,save)["checked"],["1A"])
        new["roots"][0]["points"][2][1]+=1
        self.assertEqual(verify_pa_rename(self.base,new,self.req,save)["status"],"LOCAL_RECHECK")

    def test_missing_lower_text_is_local_read_not_a_guessed_value(self):
        del self.req["edits"][0]["expected"]
        plan=diff_edits(self.base,self.req)
        self.assertTrue(plan["targeted_read"])
        self.assertFalse(plan["batches"])

    def test_obsolete_parallel_text_shift_never_queued(self):
        self.base["roots"]=[{"h":"A0","type":"TDbDimension2","layout":"Model","layer":"尺寸",
                              "grips":[[0,0,0],[10,0,0],[0,2,0],[10,2,0],[5,2,0]]}]
        self.req["edits"]=[{"handle":"A0","set":{"text_grip":[6,2,0]}}]
        self.assertFalse(diff_edits(self.base,self.req)["batches"])
        self.assertEqual(diff_edits(self.base,self.req)["status"],"PARTIAL")
        self.req["edits"][0]["set"]["text_grip"]=[6,4,0]
        self.assertEqual(diff_edits(self.base,self.req)["status"],"PARTIAL")
