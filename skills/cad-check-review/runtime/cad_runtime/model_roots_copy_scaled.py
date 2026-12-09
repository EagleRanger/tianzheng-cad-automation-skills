"""Uniform similarity transform of explicit copied model roots."""
import math
from .common import check
from .model_roots_copy import validate as validate_copy

def validate(p):
    validate_copy({k:v for k,v in p.items() if k not in ('scale','base_point')})
    s=p['scale'];check(type(s) in (int,float) and math.isfinite(s) and s>0,'EXPLICIT_POSITIVE_UNIFORM_SCALE_REQUIRED')
    b=p['base_point'];check(isinstance(b,list) and len(b)==3 and all(type(x) in (int,float) and math.isfinite(x) for x in b),'EXPLICIT_FINITE_WCS_BASE_POINT_REQUIRED')
