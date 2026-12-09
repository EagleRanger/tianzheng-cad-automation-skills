import copy,unittest
from cad_runtime.protocol import validate
from cad_runtime.common import ClientError

class Contracts(unittest.TestCase):
    def move(self):
        return dict(block=dict(handle='10',type='AcDbBlockReference',layer='rain',bounds=[0,0,1,1]),pipe=dict(handle='11',type='AcDbPolyline',layer='pipe',bounds=[0,0,0,10]),translation=[0,-2,0],expected_start=[0,0,0],protected_far_end=[0,10,0],proposal='proposal.json',proposal_sha256='a'*64)
    def title(self):
        return dict(expected_source_sha256='a'*64,texts=[dict(handle='12',type='AcDbMText',layer='0',owner='13',owner_name='frame',instances=['14','15'],before_text='施工图',after_text='竣工图')])
    def test_move_accepts_explicit_pair(self):validate('block_endpoint_move',self.move())
    def test_move_rejects_partial_or_same_target(self):
        for mutate in (lambda p:p.pop('protected_far_end'),lambda p:p['pipe'].update(handle='10')):
            p=self.move();mutate(p)
            with self.assertRaises(ClientError):validate('block_endpoint_move',p)
    def test_move_rejects_nonfinite_or_z_shift(self):
        for d in ([0,float('nan'),0],[0,-2,1],[0,0,0]):
            p=self.move();p['translation']=d
            with self.assertRaises(ClientError):validate('block_endpoint_move',p)
    def test_shared_title_requires_source_and_instances(self):
        validate('shared_block_text',self.title())
        for mutate in (lambda p:p.update(expected_source_sha256='unknown'),lambda p:p['texts'][0].update(instances=[]),lambda p:p['texts'][0].update(after_text='a\nb')):
            p=self.title();mutate(p)
            with self.assertRaises(ClientError):validate('shared_block_text',p)
    def test_shared_title_rejects_duplicate_field(self):
        p=self.title();p['texts'].append(copy.deepcopy(p['texts'][0]))
        with self.assertRaises(ClientError):validate('shared_block_text',p)
