"""Read-only repair regressions. Do not launch an editor or rewrite fixtures."""
import copy
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import repair_existing as r
from old_tree_repair import choose, validate_diff
from shapely.geometry import LineString


def scope(**kw):
    return r.selection(dict(sheets=["A"],**kw))


class Scope(unittest.TestCase):
    def test_road_crossing_can_be_legal_but_need_visual_review(self):
        from cad_project_audit import count_line_review
        def checkpath(gap,order):
            roots=dict(A=dict(center=[0,0]),B=dict(center=[5,0]),C=dict(center=[5,gap]),D=dict(center=[10,gap]))
            scene=dict(groups=[dict(id="x",members=["A","B"]),dict(id="y",members=["C","D"])],trees=roots)
            saved=dict(groups=[dict(id="x",members=list(order))])
            mark=dict(merged=True,text="x",retiredText="y",newName="树 4株",crossing=dict(across=2.))
            return count_line_review(scene,saved,[mark])["attention"]
        self.assertEqual(checkpath(6,"ABCD"),[])
        self.assertEqual(checkpath(15,"ABCD"),["x"])
        self.assertEqual(checkpath(3,"BADC"),["x"])
        with self.assertRaises(ValueError): checkpath(6,"ABCC")

    def test_stationary_bend_on_merge_is_not_a_missing_write(self):
        mark=dict(kind='tree',key='A',chain='B',text='C',merged=[[0,0],[1,1]],
                  old=[[0,0],[0,1],[4,1]],delta=[0,0],shelfEnd=[4,1],textShift=[0,0])
        self.assertEqual(r.moved_handles([mark]),{'B','C'})
        mark['shelfEnd']=[5,1]
        self.assertEqual(r.moved_handles([mark]),{'A','B','C'})

    def test_numeric_advance_preserves_reading_axis_and_shelf(self):
        def frag(name,x0,x1):
            return dict(s=name,Height=1.5,Rotation=0,b=[x0,.42,x1,1.92])
        initial=[frag('树',.32,1.3),frag('11',1.5,2.55),frag('株',2.9,3.9)]
        after=[frag('树',.32,1.3),frag('13',1.5,2.90),frag('株',3.25,4.25)]
        m=dict(textShift=[0,0],merged=True,shelfEnd=[4.34,0])
        r.check_text(initial,after,m,[0,0])
        with self.assertRaisesRegex(ValueError,'越过'):
            r.check_text(initial,after,dict(m,shelfEnd=[4.2,0]),[0,0])
        for i in range(3):
            bad=copy.deepcopy(after)
            bad[i]['b'][0]+=.05
            with self.assertRaises(ValueError):r.check_text(initial,bad,m,[0,0])
        with self.assertRaisesRegex(ValueError,'侵线'):
            r.check_text(initial,after,dict(m,shelfEnd=[4.34,.42]),[0,.42])

    def test_whole_layer_is_never_inferred_from_one_handle(self):
        with self.assertRaises(ValueError): scope()
        with self.assertRaises(ValueError): scope(ticks=['F'],tick_layers=['DIM'])
        with self.assertRaises(ValueError): scope(ticks=['F'],protect=['f'])
        with self.assertRaises(ValueError): scope(ticks=['F','f'])
        with self.assertRaises(ValueError): scope(ticks=['F'],unknown=['0'])
        self.assertEqual(scope(ticks=['fe'])['ticks'],['FE'])

    def test_tree_requires_current_roots_and_barriers(self):
        with self.assertRaises(ValueError):scope(labels=['1F'])
        with self.assertRaises(ValueError):scope(labels=['1F'],tree_scene={})
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'scene.json'
            r.write(p,{"basis":"saved_native_export","drawing_sha256":"b"*64})
            with self.assertRaises(ValueError):r.read_tree(dict(path=p.name,sha256=r.sha(p)),Path(d)/'job.json','a'*64)

    def test_missing_ref_or_ambiguous_root(self):
        with self.assertRaises(ValueError):r.by_handle(dict(rows=[],refs=[{'XrefStatus':4}]))
        with self.assertRaises(ValueError):r.by_handle(dict(rows=[{'h':'A'},{'h':'A'}],refs=[]))

    def test_two_distinct_ends_and_protected_items(self):
        def angle(k,gap):
            return dict(h=k,Layer='DIM',angle=dict(tickProof=dict(ends=[[gap,0],[10-gap,0]],ticks=[[0,0],[10,0]],
                                  widths=[.1,.1],lengths=[.4,.4])))
        native={k:angle(k,gap) for k,gap in [('F',.8),('B',0),('A',.8)]}
        native['E']=dict(h='E',Layer='DIM',angle=dict(tickProof=dict(ends=[[0,0],[10,0]],ticks=[])))
        marks,report=r.plan_ticks(native,scope(tick_layers=['DIM'],protect=['A']))
        self.assertEqual([x['key']for x in marks],['F'])
        self.assertIn('E',report['review_handles'])
        with self.assertRaises(ValueError):r.plan_ticks(native,scope(ticks=['C']))

    def test_file_identity_rejected_before_cad(self):
        with tempfile.TemporaryDirectory() as d, patch.object(r,'run_stage') as host:
            root=Path(d)
            (root/'base.dwg').write_bytes(b'isolated mock file')
            r.write(root/'job.json',dict(drawing='base.dwg',sha256='0'*64,sheets=['one'],ticks=['2A']))
            with self.assertRaisesRegex(ValueError,'底稿'):r.execute(root/'job.json',root/'result')
            host.assert_not_called()

    def test_ready_angle_cannot_cancel_new_contact(self):
        a={'issues':[],'crown_review':[],'missing':[],'checks':[]}
        b=copy.deepcopy(a)
        b['issues'].append(dict(issue='chain_leader',owner='A1',other='B1'))
        with self.assertRaises(ValueError):validate_diff(a,b,['A1'])

    def test_healthy_label_stationary_and_road_end_excluded(self):
        g=dict(id='A',chain=[[-1.,0.],[0.,0.]],leader=[[0.,0.],[0.,3.],[3.,3.]],
           rotation=0.,views=['main'],members=['p','q'],body=[[[0.3,3.2],[2.8,3.2],[2.8,4],[0.3,4]]])
        scene=dict(trees={},groups=[g])
        self.assertEqual(choose(g,scene,[],1.,1e-6),(0.,0.))
        road=[LineString([(2.4,3.5),(4,3.5)])]
        delta=choose(g,scene,road,1.,1e-6)
        self.assertNotEqual(delta,(0.,0.))

    def test_missing_module_cannot_claim_ready(self):
        with tempfile.TemporaryDirectory() as d,patch.object(r,"GRID",Path(d)):
            r.write(Path(d)/'repair-build.json',dict(sources={},assembly="x"))
            with self.assertRaises(ValueError):r.verify_install()

    def test_report_without_proof_not_accepted(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'result.json'
            r.write(p,dict(status='REOPENED_FOR_REVIEW',entry='repair-existing',files={}))
            with self.assertRaises(ValueError):r.evidence(p)


if __name__=="__main__":unittest.main()
