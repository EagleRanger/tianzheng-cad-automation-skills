import math,re
from .common import check

def validate(p):
    t=p['target'];check(isinstance(t,dict) and set(t)=={'handle','type','layer','bounds'} and t['type']=='AcDbBlockReference','EXACT_MODEL_BLOCK_TARGET')
    check(isinstance(t['handle'],str) and re.fullmatch('[0-9A-Fa-f]+',t['handle']) and isinstance(t['layer'],str) and t['layer'].strip(),'BLOCK_IDENTITY')
    check(isinstance(t['bounds'],list) and len(t['bounds'])==4 and all(type(x) in (int,float) and math.isfinite(x) for x in t['bounds']),'FINITE_BLOCK_BOUNDS')
    v=p['offset'];check(isinstance(v,list) and len(v)==2 and all(type(x) in (int,float) and math.isfinite(x) for x in v) and any(v),'FINITE_NONZERO_XY_OFFSET')
    check(isinstance(p['protected_original'],str) and p['protected_original'].strip() and isinstance(p['protected_original_sha256'],str) and re.fullmatch('[a-f0-9]{64}',p['protected_original_sha256']),'PROTECTED_ORIGINAL_IDENTITY')
