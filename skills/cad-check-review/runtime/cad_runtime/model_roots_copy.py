"""Explicit same-DWG model block/text clone parameters; no layout inference."""
import math,re
from .common import check

def validate(p):
    rows=p['targets'];check(isinstance(rows,list) and 0<len(rows)<=30,'BOUNDED_EXPLICIT_ROOTS_REQUIRED');seen=set()
    for row in rows:
        check(isinstance(row,dict) and set(row)=={'handle','type','layer','bounds'},'EXACT_COPY_TARGET_FIELDS')
        check(row['type'] in ('AcDbBlockReference','AcDbText','AcDbMText'),'BLOCK_OR_PLAIN_TEXT_ROOT_ONLY')
        check(isinstance(row['handle'],str) and re.fullmatch('[0-9A-Fa-f]+',row['handle']) and row['handle'].upper() not in seen,'UNIQUE_COPY_HANDLE');seen.add(row['handle'].upper())
        check(isinstance(row['layer'],str) and row['layer'].strip() and isinstance(row['bounds'],list) and len(row['bounds'])==4 and all(type(x) in (int,float) and math.isfinite(x) for x in row['bounds']),'COPY_SOURCE_IDENTITY')
    moves=p['offsets'];check(isinstance(moves,list) and 0<len(moves)<=100,'BOUNDED_CALLER_POSITIONS_REQUIRED')
    for move in moves:check(isinstance(move,list) and len(move)==2 and all(type(x) in (int,float) and math.isfinite(x) for x in move) and any(move),'NONZERO_FINITE_XY_OFFSET_REQUIRED')
    check(len(set(tuple(x) for x in moves))==len(moves),'DUPLICATE_COPY_POSITION')
    check(isinstance(p['protected_original'],str) and p['protected_original'].strip() and isinstance(p['protected_original_sha256'],str) and re.fullmatch('[a-f0-9]{64}',p['protected_original_sha256']),'PROTECTED_CHECKPOINT_REQUIRED')
