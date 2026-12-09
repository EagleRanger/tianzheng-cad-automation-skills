"""Explicit block/straight-pipe-start correspondence supplied by execution."""
import math,re
from .common import check

def validate(p):
    for key,kind in [('block','AcDbBlockReference'),('pipe','AcDbPolyline')]:
        t=p[key]
        check(isinstance(t,dict) and set(t)=={'handle','type','layer','bounds'},'EXACT_TARGET_FIELDS')
        check(isinstance(t['handle'],str) and re.fullmatch(r'[0-9A-Fa-f]+',t['handle']) and t['type']==kind and isinstance(t['layer'],str) and t['layer'].strip(),'TARGET_TYPE_LAYER')
        check(isinstance(t['bounds'],list) and len(t['bounds'])==4 and all(isinstance(v,(float,int)) and not isinstance(v,bool) and math.isfinite(v) for v in t['bounds']),'FINITE_TARGET_BOUNDS')
    check(p['block']['handle'].upper()!=p['pipe']['handle'].upper(),'DISTINCT_TARGETS_REQUIRED')
    for key in ('translation','expected_start','protected_far_end'):
        v=p[key];check(isinstance(v,list) and len(v)==3 and all(isinstance(x,(float,int)) and not isinstance(x,bool) and math.isfinite(x) for x in v),'FINITE_XYZ_REQUIRED')
    d=p['translation'];check(abs(d[2])<1e-10 and math.dist(d,[0,0,0])>1e-10,'PLANAR_NONZERO_TRANSLATION')
    check(isinstance(p['proposal'],str) and p['proposal'].strip() and isinstance(p['proposal_sha256'],str) and re.fullmatch('[a-f0-9]{64}',p['proposal_sha256']),'PROPOSAL_IDENTITY_REQUIRED')
