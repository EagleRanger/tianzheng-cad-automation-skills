"""Viewport alpha is explicit, scoped and routed without replacing legacy calls."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from cad_runtime import bound_edits
from test_cad_release_fixture import fixture_release
import cad_session_client as c
from cad_runtime.bound_edits import verified_release

class ViewportAlphaTests(unittest.TestCase):
 def params(self):
  v=dict(handle='A',type='AcDbViewport',layer='视口',bounds=[0,0,100,100])
  return dict(source='source.dwg',source_layout='布局1',target_layout='布局1',pairs=[dict(source=v,target=v)],layer_pairs=[dict(source='道路背景',target='道路背景',color=253,transparency_alpha=100)],protected_layers=['PIPE-雨水'])
 def test_explicit_byte_alpha_schema(self):
  for alpha in (0,100,255):
   p=self.params();p['layer_pairs'][0]['transparency_alpha']=alpha;c.validate('viewport_layers',p)
 def test_invalid_alpha_rejected_before_dispatch(self):
  for alpha in (-1,256,True,'100',float('nan')):
   p=self.params();p['layer_pairs'][0]['transparency_alpha']=alpha
   with self.subTest(alpha=alpha),self.assertRaises(c.ClientError):c.validate('viewport_layers',p)
 def test_only_explicit_alpha_uses_new_component(self):
  with tempfile.TemporaryDirectory() as root, patch.object(bound_edits,'RUNTIME',Path(root)):
   fixture_release(root,'ViewportLayersAlphaV1','HLCADVIEWPORTALPHAV1','viewport_layers')
   fixture_release(root,'ViewportLayersV1','HLCADVIEWPORTDOCUMENTV5','viewport_layers')
   p=self.params();r=verified_release({},'viewport_layers',p);self.assertEqual(r['entry'],'HLCADVIEWPORTALPHAV1');self.assertEqual(r['status'],'ISOLATED_NATIVE_VERIFIED')
   del p['layer_pairs'][0]['transparency_alpha'];old=verified_release({},'viewport_layers',p);self.assertEqual(old['entry'],'HLCADVIEWPORTDOCUMENTV5');self.assertEqual(old['status'],'ISOLATED_NATIVE_VERIFIED')
 def test_protected_water_layer_cannot_be_selected(self):
  p=self.params();p['layer_pairs'][0]['target']='PIPE-雨水'
  with self.assertRaises(c.ClientError):c.validate('viewport_layers',p)

if __name__=='__main__':unittest.main()
