import unittest
from dimension_tick_contact import audit,measure


class Contacts(unittest.TestCase):
    def example(self,name,gap):
        arc=dict(type="arc",first=[-4+gap,3],last=[4-gap,3])
        ticks=[dict(type="poly",vertices=[dict(p=[x-.4,2.6]),dict(p=[x+.4,3.4])])for x in (-4.,4.)]
        return dict(h="AB",rx="AcDb3PointAngularDimension",block=name,parts=[arc]+ticks)
    def test_shape_not_renaming(self):
        for name in ('_ARCHTICK','$0$_ArchTick','Incoming_alias'):
            self.assertEqual(measure(self.example(name,0))['state'],'CONTACT')
            for gap in (.001,.25,.8):
                self.assertEqual(measure(self.example(name,gap))['state'],'OPEN')
    def test_no_false_acceptance_from_missing_or_duplicated_geometry(self):
        r=self.example('slash',0)
        r['parts'][2]=r['parts'][1]
        self.assertNotEqual(measure(r)['state'],'CONTACT')
        self.assertNotEqual(audit(dict(rows=[r]),['missing'])['status'],'TICK_CONTACT_VERIFIED')
        r['parts'].pop()
        self.assertEqual(measure(r)['state'],'NO_TWO_TICKS')
    def test_fragmented_arc_uses_both_different_ends(self):
        r=self.example('slash',0)
        r['parts'][0]['last']=[-1,2];r['parts'].append(dict(type='arc',first=[1,2],last=[4,3]))
        self.assertEqual(measure(r)['state'],'CONTACT')
    def test_crossed_strokes_not_just_short_span(self):
        f=dict(ends=[[0,0],[.5,0]],ticks=[[0,0],[.5,0]],lengths=[1.414,1.414],
                widths=[.15,.15],strokes=[[[-.5,-.5],[.5,.5]],[[0,-.5],[1,.5]]])
        self.assertEqual(measure(dict(angle=dict(tickProof=f)))['state'],'CONTACT')
        f['strokes'][1]=[[0,.5],[1,-.5]]
        self.assertEqual(measure(dict(angle=dict(tickProof=f)))['state'],'CHECK_SHORT_CLEARANCE')
