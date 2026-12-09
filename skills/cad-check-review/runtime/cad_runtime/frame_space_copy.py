"""Explicit frame transformations; no inferred sheet selection or scale."""
import math
from .common import check
from .paper_roots_copy import validate_paper_roots_copy

TYPES = {'AcDbBlockReference','AcDbPolyline','AcDbLine','AcDbArc','AcDbCircle','AcDbText','AcDbMText','TDbText'}

def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

def point(v):
    return isinstance(v, list) and len(v) == 3 and all(number(x) for x in v)

def validate(p):
    check(p['target_layout'] == 'Model', 'FRAME_TARGET_MODEL_REQUIRED')
    validate_paper_roots_copy({**p, 'target_layout': p['source_layout']})
    check(all(t['type'] in TYPES for t in p['source_targets']), 'FRAME_ROOT_TYPE_UNSUPPORTED')
    check(point(p['source_origin']), 'FINITE_SOURCE_ORIGIN_REQUIRED')
    check(isinstance(p['placements'], list) and 0 < len(p['placements']) <= 100, 'EXPLICIT_PLACEMENTS_REQUIRED')
    for item in p['placements']:
        check(isinstance(item, dict) and set(item) == {'point', 'scale', 'rotation'}, 'EXACT_PLACEMENT_FIELDS')
        check(point(item['point']) and number(item['scale']) and item['scale'] > 0
              and number(item['rotation']), 'FINITE_POSITIVE_TRANSFORM_REQUIRED')
    check(len({tuple(x['point']) + (x['scale'], x['rotation']) for x in p['placements']}) == len(p['placements']),
          'DUPLICATE_FRAME_PLACEMENT')
