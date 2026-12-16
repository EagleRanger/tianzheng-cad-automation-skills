"""Offline replay of the shared intake, execution receipt and independent pass."""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import cad_revision_measurement as measure


ACCEPTED = '2026-12-08T09:00:00+08:00'
SIGNED = '2026-12-08T09:06:00+08:00'
PUBLISHED = '2026-12-08T09:20:00+08:00'
BASE = 'a' * 64
RESULT = 'b' * 64
REVIEW = 'c' * 64
SCOPE = {'drawing_type':'园建', 'engineering_role':'铺装', 'review_scope':'全部受影响图位',
         'affected_units':{'区域':1}, 'deliverables':['DWG','正式图']}


def start(identity, kind):
    return {'start_id':identity,'kind':kind,'evidence':'native/process.json'}


def page(identity, view):
    return {'print_id':identity,'view':view,'evidence':'original/plot.json'}


class SharedRevisionMeasurementTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.db = self.directory / 'metrics.db'

    def accept(self, request_id='revision-01', **kwargs):
        args = {'request_id':request_id, 'scope_id':'园建批次', 'input_sha256':BASE, 'executor':'executor',
                'reviewer':'reviewer', 'manager':'manager', 'cursor':lambda _:None, 'now':lambda:ACCEPTED,
                'comparison_scope':SCOPE}
        accepted = measure.accept_revision(self.db,**{**args,**kwargs})
        self.assertEqual(accepted['status'],'accepted')
        return accepted['batch_id']

    def execute(self, batch, receipt='original-execution', **kwargs):
        args = {'batch_id':batch, 'executor':'executor', 'receipt_id':receipt, 'saved_sha256':RESULT}
        return measure.record_execution(self.db,**{**args,**kwargs})

    def sign(self, batch, **kwargs):
        args = {'batch_id':batch, 'saved_sha256':RESULT, 'reviewer':'reviewer', 'review_sha256':REVIEW,
                'signed_at':SIGNED, 'cursor':lambda _:None, 'now':lambda:PUBLISHED,
                'required_views':['01-103','02-106'], 'reviewed_views':['01-103','02-106'],
                'comparison_scope':SCOPE}
        return measure.record_independent_pass(self.db,**{**args,**kwargs})

    def test_each_start_and_generated_page_count_once_across_receipts(self):
        batch = self.accept()
        self.assertEqual(batch, self.accept())
        self.assertEqual(batch, measure.revision_batch_id(
            request_id='revision-01',scope_id='园建批次',input_sha256=BASE))
        fresh = start('host-A/42/01:01:01Z','necessary_execution')
        reopened = start('host-A/43/01:04:00Z','necessary_independent_reopen')
        unknown = start('host-A/42/01:05:05Z','unknown')  # Same PID was reused by a new launch.
        duplicate = start('host-A/44/01:05:30Z','confirmed_redundant')
        execution = self.execute(batch,cad_starts=[fresh,unknown],
                                 printed_pages=[page('plot1/page1','01-103'),page('plot1/page2','02-106')])
        self.assertEqual(execution, self.execute(batch,cad_starts=[unknown,fresh],
                         printed_pages=[page('plot1/page2','02-106'),page('plot1/page1','01-103')]))
        self.execute(batch,'original-execution-readback',cad_starts=[fresh],printed_pages=[page('plot1/page1','01-103')])
        final = self.sign(batch,cad_starts=[reopened,duplicate],reused_views=['02-106'],
                          printed_pages=[page('plot2/page1','01-103')],
                          coverage={'cad_starts':True,'printed_pages':True,'reused_views':True})
        self.assertEqual(final['total_wall_ms'],360_000)
        self.assertEqual(final['timing_basis'],measure.SIGNED_TIME)
        self.assertEqual(final['cad_starts']['total'],4)
        self.assertFalse(final['cad_starts']['classification_complete'])
        self.assertEqual(final['cad_starts']['by_kind'],dict.fromkeys(measure.START_KINDS,1))
        self.assertEqual(final['reprints']['paper_page_times'],3)
        self.assertEqual(final['reprints']['distinct_view_count'],2)
        self.assertEqual(final['reprints']['reused_final_view_count'],1)
        self.assertEqual(final['comparison']['status'],'no_same_scope_baseline')
        self.assertEqual(final,self.sign(batch))
        self.assertEqual(self.execute(batch,'unrelated-after-sign')['status'],'already_signed')
        hits = measure.find_revisions(self.db,saved_sha256=RESULT)
        self.assertEqual([hit['batch_id'] for hit in hits],[batch])
        self.assertEqual(len(hits[0]['executions']),2)
        self.assertEqual(measure.find_revisions(self.db,scope_id='园建批次',pending=True),[])

    def test_wrong_roles_and_versions_or_incomplete_scope_cannot_sign(self):
        batch = self.accept()
        self.assertEqual(self.execute(batch,executor='reviewer')['status'],'executor_mismatch')
        self.assertEqual(self.sign(batch)['status'],'no_matching_independent_execution')
        self.execute(batch)
        self.assertEqual(self.execute(batch,saved_sha256=BASE)['status'],'conflicting_execution_receipt')
        self.assertEqual(self.sign(batch,saved_sha256=BASE)['status'],'no_matching_independent_execution')
        self.assertEqual(self.sign(batch,reviewer='executor')['status'],'no_matching_independent_execution')
        checked = self.sign(batch,reviewed_views=['02-106'])
        self.assertEqual(checked['status'],'incomplete_final_review_coverage')
        self.assertEqual(measure.find_revisions(self.db,pending=True)[0]['batch_id'],batch)

    def test_missing_data_stays_unknown_and_elapsed_does_not_use_publication_time(self):
        batch = self.accept(accepted_at=ACCEPTED, now=lambda:PUBLISHED)
        self.execute(batch,printed_pages=[page('plot-original/page1','01-103')])
        result = self.sign(batch,signed_at=None,reused_views=None,external_models=[['google','gemini-test']])
        self.assertIsNone(result['total_wall_ms'])
        self.assertIsNone(result['signed_utc'])
        self.assertEqual(result['publication_proxy_wall_ms'],1_200_000)
        self.assertEqual(result['token_usage']['status'],'partial_or_unknown')
        self.assertEqual(result['token_usage']['by_model'][0]['status'],'unknown')
        self.assertIsNone(result['cad_starts']['total'])
        self.assertIsNone(result['reprints']['paper_page_times'])
        self.assertEqual(result['reprints']['observed_paper_page_times'],1)
        self.assertIsNone(result['reprints']['reused_final_view_count'])

    def test_another_batch_cannot_reclaim_one_occurrence(self):
        first = self.accept()
        second = self.accept('revision-02')
        evidence = start('cad-host/17/01:02:00Z','unknown')
        item = page('plot1/page1','01-103')
        self.execute(first,cad_starts=[evidence],printed_pages=[item])
        self.execute(second,cad_starts=[evidence],printed_pages=[item])
        replay = self.sign(second,coverage={'cad_starts':True,'printed_pages':True})
        self.assertIsNone(replay['cad_starts']['total'])
        self.assertIsNone(replay['reprints']['paper_page_times'])
        self.assertEqual(replay['cad_starts']['conflicted_event_ids'],[evidence['start_id']])
        self.assertEqual(replay['reprints']['conflicted_event_ids'],[item['print_id']])
        original = self.sign(first,coverage={'cad_starts':True,'printed_pages':True})
        self.assertEqual(original['cad_starts']['total'],1)
        self.assertEqual(original['reprints']['paper_page_times'],1)

    def test_complete_final_receipt_does_not_hide_unobserved_intermediate(self):
        batch = self.accept()
        self.execute(batch,'earlier-save',saved_sha256=BASE)
        self.execute(batch,cad_starts=[],printed_pages=[page('plot/page1','01-103')])
        result = self.sign(batch,coverage={'cad_starts':True,'printed_pages':True})
        self.assertIsNone(result['cad_starts']['total'])
        self.assertIsNone(result['reprints']['paper_page_times'])
        self.assertEqual(result['reprints']['observed_paper_page_times'],1)
        self.assertEqual(result['reprints']['unobserved_receipts'],['earlier-save'])

    def test_partial_execution_retains_its_individual_start_and_print_evidence(self):
        batch = self.accept()
        self.execute(batch,'partial-save',saved_sha256=BASE,
                     cad_starts=[start('cad-host/24/01:01:00Z','unknown')],
                     printed_pages=[page('plot/page1','01-103')],
                     coverage={'cad_starts':False,'printed_pages':False})
        self.execute(batch,cad_starts=[],printed_pages=[])
        result = self.sign(batch,coverage={'cad_starts':True,'printed_pages':True})
        self.assertIsNone(result['cad_starts']['total'])
        self.assertEqual(result['cad_starts']['observed_total'],1)
        self.assertIsNone(result['reprints']['paper_page_times'])
        self.assertEqual(result['reprints']['observed_paper_page_times'],1)
        self.assertEqual(result['reprints']['observed_views'],['01-103'])
        self.assertEqual(result['reprints']['unobserved_receipts'],['partial-save'])

    def test_same_review_scope_baseline_required_for_halving(self):
        first = self.accept()
        self.execute(first)
        self.sign(first)
        second = self.accept('same-scope',now=lambda:'2026-12-08T09:10:00+08:00')
        self.execute(second)
        result = self.sign(second,signed_at='2026-12-08T09:13:00+08:00')
        self.assertEqual(result['comparison']['baseline_batch_id'],first)
        self.assertTrue(result['comparison']['elapsed_reduction_at_least_50pct'])
        third = self.accept('different-scope',now=lambda:'2026-12-08T09:14:00+08:00')
        self.execute(third)
        changed = self.sign(third,comparison_scope={**SCOPE,'affected_units':{'区域':2}},
                            signed_at='2026-12-08T09:15:00+08:00')
        self.assertEqual(changed['comparison']['status'],'no_same_scope_baseline')
        self.assertNotIn('elapsed_reduction_at_least_50pct',changed['comparison'])

    def test_trial_keeps_missing_effort_and_unfinished_work_unranked(self):
        batch=self.accept()
        self.execute(batch,timing={"read":10,"write":25})
        view=measure.trial_report(self.db,[batch],now=lambda:SIGNED)
        self.assertEqual(view["runs"][0]["elapsed_ms"],360000)
        self.assertEqual(view["runs"][0]["execution_phase_ms"]["original-execution"]["write"],25)
        self.assertIsNone(view["fastest"])
        self.sign(batch)
        observed=measure.trial_report(self.db,[batch])
        self.assertIn("executor_effort_unknown_or_mixed",observed["runs"][0]["ineligible"])
        self.assertIsNone(observed["lowest_tokens"])

    def test_file_bound_model_effort_and_role_windows(self):
        def cursor(thread):
            p=self.directory/thread
            stat=p.stat()
            return dict(path=str(p),file_id=[stat.st_dev,stat.st_ino],offset=stat.st_size,provider="fixture")
        for thread in ("manager","executor","reviewer"):
            (self.directory/thread).write_text("{}\n")
        batch=self.accept(cursor=cursor)
        for thread in ("manager","executor","reviewer"):
            row={"timestamp":SIGNED,"type":"token_usage_record","payload":dict(thread_id=thread,model="test-model",
                 effort="low" if thread=="executor" else "high",response_id=thread,
                 usage=dict(zip(measure.FIELDS,(7,1,3,1,10))))}
            with (self.directory/thread).open("a") as fp:
                print(json.dumps(row),file=fp)
        self.execute(batch)
        self.sign(batch,cursor=cursor)
        run=measure.trial_report(self.db,[batch])["runs"][0]
        self.assertTrue(run["signed"])
        self.assertEqual(run["tokens"],30)
        self.assertEqual([r["effort"] for r in run["model_usage"] if r["role"]=="executor"],["low"])

    def test_comparable_only_when_same_source_task_and_complete_model_evidence(self):
        for name in ("manager","executor","reviewer"):
            (self.directory/name).write_text("{}\n")
        def cursor(thread):
            p=self.directory/thread
            st=p.stat()
            return dict(path=str(p),file_id=[st.st_dev,st.st_ino],offset=st.st_size,provider="fixture")
        def run(request, start_minute, stop_minute, effort, tokens, base=BASE):
            start=f"2026-12-08T09:{start_minute:02d}:00+08:00"
            stop=f"2026-12-08T09:{stop_minute:02d}:00+08:00"
            batch=self.accept(request,cursor=cursor,input_sha256=base,now=lambda:start)
            for thread in ("manager","executor","reviewer"):
                turn=request+"-"+thread
                actual=effort if thread=="executor" else "standard"
                context={"type":"turn_context","timestamp":start,
                         "payload":dict(turn_id=turn,model="fixture",effort=actual)}
                used=tokens if thread=="executor" else 2
                usage={"type":"token_usage_record","timestamp":stop,
                       "payload":dict(thread_id=thread,turn_id=turn,model="fixture",response_id=turn,
                                      usage=dict(zip(measure.FIELDS,(used,0,2,0,used+2))))}
                with (self.directory/thread).open("a") as out:
                    print(json.dumps(context),file=out)
                    print(json.dumps(usage),file=out)
            self.execute(batch,receipt=request)
            self.sign(batch,signed_at=stop,cursor=cursor)
            return batch
        a=run("one",0,3,"tier-A",40)
        b=run("two",4,9,"tier-B",20)
        c=run("three",10,13,"tier-C",25,"c"*64)
        result=measure.trial_report(self.db,[a,b])
        self.assertEqual(result["status"],"same_task_signed")
        self.assertEqual(result["fastest"],a)
        self.assertEqual(result["lowest_tokens"],b)
        self.assertIsNone(measure.trial_report(self.db,[a,c])["fastest"])

    def test_native_tokens_group_by_actual_model_and_exclude_later_publication(self):
        def cursor(thread):
            path = self.directory / thread
            stat = path.stat()
            return {'path':str(path),'file_id':[stat.st_dev,stat.st_ino],'offset':stat.st_size,'provider':'openai'}

        def write(thread, model, response, stamp):
            usage = dict(zip(measure.FIELDS,(6,1,4,2,10)))
            row = {'type':'token_usage_record','timestamp':stamp,'payload':{
                'thread_id':thread,'response_id':response,'model':model,'usage':usage}}
            with (self.directory/thread).open('a',encoding='utf-8') as writer:
                print(json.dumps(row),file=writer)

        for thread in ('executor','reviewer','manager'):
            (self.directory/thread).write_text('{}\n',encoding='utf-8')
        batch = self.accept(cursor=cursor)
        write('executor','model-A','01',SIGNED)
        write('executor','model-A','01',SIGNED)
        write('reviewer','model-B','02',SIGNED)
        write('manager','model-A','03',SIGNED)
        write('reviewer','model-B','04',PUBLISHED)
        self.execute(batch)
        measured = self.sign(batch,cursor=cursor)['token_usage']
        self.assertEqual(measured['status'],'observed_role_windows')
        self.assertEqual({row['model']:row['total_tokens'] for row in measured['by_model']},{'model-A':20,'model-B':10})
        self.assertIsNone(measured['whole_project_total_tokens'])

    def test_yutangxi_original_signoff_reads_its_frozen_physical_pages_and_launch(self):
        original = {'request_id':'original-ytx','node':'N04','input_version':BASE,
                    'target_thread_id':'executor','source_thread_id':'manager'}
        batch = measure.begin(self.db,original,'reviewer',cursor=lambda _:None,now=lambda:ACCEPTED)['batch_id']
        proof = self.directory / 'original-plot'
        proof.mkdir()
        printed, reused = proof / '01-103.pdf', self.directory / '02-106.pdf'
        for pdf in (printed,reused):
            pdf.write_bytes(b'%PDF-1.7\n')
        native, receipt = proof / 'proof.json', self.directory / 'frozen.json'
        page = {'code':'01-103','file':str(printed),'bytes':printed.stat().st_size}
        native.write_text(json.dumps({'status':'PLOTTED_1','sha256':RESULT,'pages':[page]}),encoding='utf-8')
        entered = datetime.fromisoformat(ACCEPTED).timestamp() + 60
        created = int(entered * 10_000_000) + 116444736000000000
        (proof / 'launch.json').write_text(json.dumps({'pid':217,'created':created,'job':str(proof)}),encoding='utf-8')
        receipt.write_text(json.dumps({'status':'COMBINED_WITH_NAMED_VIEW_DEPENDENCY_PROOF','sha256':RESULT,
            'pages':[{**page,'physical_plot_sha256':RESULT,'proof_source':str(native)},
                     {'code':'02-106','file':str(reused),'physical_plot_sha256':BASE}],
            'actually_reprinted':['01-103'],'reused':['02-106']}),encoding='utf-8')
        evidence = [{'path':str(path),'sha256':measure.hashlib.sha256(path.read_bytes()).hexdigest()}
                    for path in (receipt,native)]
        marker = {'revision_batch_id':batch,'review_signed_at':SIGNED}
        observed = measure.signoff(self.db,'N04',marker,RESULT,REVIEW,publish=True,evidence=evidence,
                                   now=lambda:PUBLISHED,cursor=lambda _:None)
        self.assertEqual(observed['batch_id'],batch)
        self.assertTrue(batch.startswith('ytx-revision-'))
        self.assertEqual(observed['total_wall_ms'],360_000)
        self.assertEqual(observed['reprints']['observed_paper_page_times'],1)
        self.assertIsNone(observed['reprints']['paper_page_times'])
        self.assertEqual(observed['reprints']['observed_views'],['01-103'])
        self.assertEqual(observed['reprints']['reused_final_view_count'],1)
        self.assertEqual(observed['cad_starts']['observed_total'],1)
        self.assertEqual(observed['cad_starts']['observed_by_kind']['unknown'],1)
        self.assertEqual(observed,measure.signoff(self.db,'N04',marker,RESULT,REVIEW))


if __name__ == '__main__':
    unittest.main()
