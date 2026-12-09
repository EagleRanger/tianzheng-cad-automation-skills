import copy,unittest
from cad_runtime.protocol import validate
from cad_runtime.common import ClientError

class ScaledRootCopy(unittest.TestCase):
    def params(self):return dict(targets=[dict(handle='663F',type='AcDbBlockReference',layer='frame',bounds=[0,0,1,1]),dict(handle='6640',type='AcDbText',layer='text',bounds=[0,0,1,1])],offsets=[[100,0]],protected_original='original.dwg',protected_original_sha256='a'*64,scale=.48,base_point=[1,2,0])
    def test_explicit_uniform_copy(self):validate('model_roots_copy_scaled',self.params())
    def test_scale_must_be_positive_finite_number(self):
        for s in (0,-1,float('nan'),float('inf'),True):
            p=self.params();p['scale']=s
            with self.assertRaises(ClientError):validate('model_roots_copy_scaled',p)
    def test_base_must_be_explicit_finite_xyz(self):
        for b in (None,[1,2],[1,2,float('nan')]):
            p=self.params();p['base_point']=b
            with self.assertRaises(ClientError):validate('model_roots_copy_scaled',p)
    def test_missing_scale_and_nonuniform_extensions_rejected(self):
        p=self.params();p.pop('scale')
        with self.assertRaises(ClientError):validate('model_roots_copy_scaled',p)
        p=self.params();p['scale_x']=.48
        with self.assertRaises(ClientError):validate('model_roots_copy_scaled',p)
    def test_old_translation_contract_still_rejects_scale_fields(self):
        with self.assertRaises(ClientError):validate('model_roots_copy',self.params())
