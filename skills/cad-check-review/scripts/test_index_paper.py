import unittest
from index_paper import label,check_caption
from plan_native_leaders import index_stem_hits
from cad_sheet_template import catalogue_targets

class Policy(unittest.TestCase):
    def test_volume(self):
        sheets=['EXAMPLE-SHEET-BG-01','EXAMPLE-SHEET-BG-09']
        self.assertEqual(label('BG-09',sheets,'BG-01'),'09')
        self.assertEqual(label(sheets[0],sheets),'01')
        for target in ('BZ01','BZ-09','BG-11','A-S851-BG-09'):
            self.assertEqual(label(target,sheets),target)
        for catalog in ([],sheets+sheets,sheets+['EXAMPLE-SHEET-GH-01']):
            self.assertEqual(label('BG-09',catalog),'BG-09')
    def test_catalogue(self):
        rows=[dict(sheet_id='a',code='X-BG-01',references=['09']),dict(sheet_id='b',code='X-BG-09')]
        self.assertEqual(catalogue_targets(rows)[0]['a'],{'b'})
        rows.append(dict(sheet_id='c',code='X-BZ-09'))
        self.assertEqual(catalogue_targets(rows)[1]['a'],['09'])
    def test_own_stem(self):
        box=[(1.75,1.3,15.134,6.2)]
        self.assertTrue(index_stem_hits(box,[],(14,30),(14,0)))
        self.assertTrue(index_stem_hits(box,[],(16,30),(16,0)))
        self.assertFalse(index_stem_hits(box,[],(20,30),(20,0)))
        self.assertFalse(check_caption(14,15.134))
        self.assertTrue(check_caption(20,15.134))
    def test_keep_circle_divider(self):
        self.assertFalse(index_stem_hits([(-2,-1,2,1)],[(0,0,5)],(0,10),(0,0)))
