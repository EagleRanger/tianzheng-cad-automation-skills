import copy,unittest
from cad_runtime.protocol import validate
from cad_runtime.common import ClientError

class RootCopyContract(unittest.TestCase):
    def params(self):return dict(targets=[dict(handle='663F',type='AcDbBlockReference',layer='frame',bounds=[0,0,1,1]),dict(handle='6640',type='AcDbText',layer='text',bounds=[0,0,1,1])],offsets=[[100,0]],protected_original='original.dwg',protected_original_sha256='a'*64)
    def test_explicit_single_and_multiple_positions(self):
        p=self.params();validate('model_roots_copy',p);p['offsets'].append([200,0]);validate('model_roots_copy',p)
    def test_reject_duplicate_source_or_position(self):
        for part in ('targets','offsets'):
            p=self.params();p[part].append(copy.deepcopy(p[part][0]))
            with self.assertRaises(ClientError):validate('model_roots_copy',p)
    def test_reject_non_root_type(self):
        p=self.params();p['targets'][0]['type']='TDbDrawingName'
        with self.assertRaises(ClientError):validate('model_roots_copy',p)
    def test_reject_unsupplied_or_nonfinite_position(self):
        for offsets in ([],[[0,0]],[[float('nan'),1]],[[1,2,3]]):
            p=self.params();p['offsets']=offsets
            with self.assertRaises(ClientError):validate('model_roots_copy',p)
    def test_reject_unknown_scaling_or_missing_protection(self):
        p=self.params();p['scale']=.48
        with self.assertRaises(ClientError):validate('model_roots_copy',p)
        p=self.params();p.pop('protected_original_sha256')
        with self.assertRaises(ClientError):validate('model_roots_copy',p)
