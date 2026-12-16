"""Continuity issues are physical measurements on the same road and the same sheet."""
import unittest
import grid_dimensions as grid
from road_chain_layout import native_guide_joints

def screen(offsets,indices=(0,1,2),kink=False):
    points=[[0,0],[20,0],[40,0],[60,5 if kink else 0]]
    rows=[dict(h=str(i),linear=dict(first=points[i],last=points[i+1],guide=[i*20+8,d]))
          for i,d in enumerate(offsets)]
    data=dict(model=[dict(h="AA",Closed=False,v=[dict(p=p,b=0.)for p in points])],annotations=rows)
    joints=native_guide_joints(data,[str(i)for i in indices],1.)
    return grid.orphan_guides(dict(guide_joints={"demo":dict(review=[p for p in joints if p["check_alignment"]])}))

class Continuity(unittest.TestCase):
    def test_single_reversal_both_orientations(self):
        for d in (6.76,-6.76):
            result=screen([d,-d,d])
            self.assertEqual(len(result),1)
            self.assertEqual(result[0]["handle"],"1")
            self.assertAlmostEqual(result[0]["gap_mm"],13.52)
    def test_natural_side_change_remains_visual(self):
        self.assertFalse(screen([6,6,-6]))
        self.assertFalse(screen([6,7,6]))
        self.assertFalse(screen([6,6,6]))
    def test_no_guessed_join(self):
        self.assertFalse(screen([6,-6,6],(0,1)))
        self.assertFalse(screen([6,-6,6],kink=True))

class PavingTradeoff(unittest.TestCase):
    def solve(self,clean,release=True,compact_ok=True,ref=6.5):
        from grid_plan import choose_road_band
        history=[];record={}
        def fit(offset,soft=None):
            history.append((offset,soft))
            if offset in clean or (soft=='only_paving' and compact_ok):
                return 0,{},offset
        picked=choose_road_band(ref,3,[abs(ref)],[2*ref],fit,
            lambda far:({'plaza':'blocked'},'only_paving') if release else None,record)
        return picked,history,record

    def test_turn_whole_chain_before_borrowing(self):
        for ref in (6.5,-6.5):
            chosen,calls,record=self.solve({-ref,2*ref},ref=ref)
            self.assertEqual(chosen[2],-ref)
            self.assertEqual(calls,[(ref,None),(-ref,None)])
            self.assertEqual(record['compact_side'],'opposite')

    def test_no_advantage_from_remote_guide(self):
        chosen,calls,record=self.solve({13})
        self.assertEqual(chosen[2],6.5)
        self.assertEqual(record['avoided_offset_mm'],13)
        self.assertEqual(calls[-1],(6.5,'only_paving'))

    def test_keep_required_objects_and_real_obstructions(self):
        self.assertEqual(self.solve({13},release=False)[0][2],13)
        self.assertIsNone(self.solve(set(),compact_ok=False)[0])
        self.assertIsNone(self.solve(set(),release=False)[0])

    def test_already_near_is_stable(self):
        chosen,calls,record=self.solve({6.5,-6.5})
        self.assertEqual(calls,[(6.5,None)])
        self.assertEqual(record['compact_side'],'same')
