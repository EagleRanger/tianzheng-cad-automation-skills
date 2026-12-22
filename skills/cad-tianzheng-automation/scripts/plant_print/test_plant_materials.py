"""Offline checks of the bound native hatch and the printed footprint."""
import copy
import sys
import unittest
from pathlib import Path

scripts=Path(__file__).resolve().parents[2]
skills=scripts.parent
sys.path[:0]=[str(skills/'cad-check-review/scripts'),str(skills/'cad-dimension-annotation/scripts/grid_runtime/deps'),
              str(Path(__file__).resolve().parent)]
import plant_materials as material


def scene():
    cfg=dict(nodes=[dict(name='a',views=['V1','V2'])],sheets=['one','two'],paving=[['A','B']])
    snap=dict(views=[dict(h='V1',frozen=['gray','labels']),dict(h='V2',frozen=['gray']),
                     dict(h='section',frozen=['gray'])],
              paving=[dict(h='83',key='A/B',layer='gray',visible=True,dedicated=True)])
    return cfg,snap


class PlantPaving(unittest.TestCase):
    def test_both_identically_frozen_and_keep_other_role(self):
        cfg,raw=scene()
        self.assertEqual(len(material.display_changes(cfg,raw)),2)
        after=copy.deepcopy(raw)
        for v in after['views'][:2]:v['frozen'].remove('gray')
        self.assertEqual(len(material.verify_views(cfg,raw,after)),2)
        self.assertEqual(material.display_changes(cfg,after),[])
        self.assertEqual(after['views'][0]['frozen'],['labels'])
        self.assertEqual(after['views'][2]['frozen'],['gray'])

    def test_do_not_touch_unrelated_layers_or_change_camera(self):
        cfg,raw=scene()
        after=copy.deepcopy(raw)
        for v in after['views']:v['frozen'].clear()
        with self.assertRaises(ValueError):material.verify_views(cfg,raw,after)
        after=copy.deepcopy(raw)
        for v in after['views'][:2]:v['frozen'].remove('gray')
        after['views'][0]['CustomScale']=42
        with self.assertRaises(ValueError):material.verify_views(cfg,raw,after)

    def test_hidden_or_mixed_model_requires_explicit_review(self):
        for field in ['visible','dedicated']:
            cfg,raw=scene()
            raw['paving'][0][field]=False
            with self.assertRaises(ValueError):material.display_changes(cfg,raw)

    def test_exact_ring_set_and_unique_binding(self):
        cfg,raw=scene()
        cfg['paving']=[['b','a']]
        self.assertEqual(len(material.display_changes(cfg,raw)),2)
        cfg['paving']=[['A']]
        with self.assertRaises(ValueError):material.display_changes(cfg,raw)
        cfg,raw=scene()
        raw['paving'].append(dict(raw['paving'][0],h='84'))
        with self.assertRaises(ValueError):material.display_changes(cfg,raw)

    def test_mismatched_views_or_incomplete_evidence(self):
        cfg,raw=scene()
        cfg['nodes'][0]['views']=['V1','V1']
        with self.assertRaises(ValueError):material.display_changes(cfg,raw)
        cfg,raw=scene()
        raw['views'].pop(1)
        with self.assertRaises(ValueError):material.display_changes(cfg,raw)
        cfg,raw=scene()
        raw['paving'].clear()
        with self.assertRaises(ValueError):material.display_changes(cfg,raw)

    def test_no_hatch_scope_leaves_original_unchanged(self):
        cfg,raw=scene()
        cfg['paving']=[]
        self.assertEqual(material.display_changes(cfg,raw),[])
        self.assertEqual(material.verify_views(cfg,raw,raw),[])

    def test_unfixed_window_rejected(self):
        cfg,raw=scene()
        with self.assertRaisesRegex(ValueError,'remains frozen'):
            material.verify_views(cfg,raw,copy.deepcopy(raw))
