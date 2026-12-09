"""Exact existing shared block title fields, no inferred text or owner."""
import re
from .common import check

def validate(p):
    check(isinstance(p['expected_source_sha256'],str) and re.fullmatch('[a-f0-9]{64}',p['expected_source_sha256']),'SOURCE_HASH_REQUIRED')
    rows=p['texts'];check(isinstance(rows,list) and rows and len(rows)<=100,'EXPLICIT_TEXT_FIELDS_REQUIRED');seen=set()
    for r in rows:
        check(isinstance(r,dict) and set(r)=={'handle','type','layer','owner','owner_name','instances','before_text','after_text'},'EXACT_SHARED_TEXT_FIELDS')
        check(r['type'] in ('AcDbText','AcDbMText') and all(isinstance(r[k],str) and r[k].strip() for k in ('handle','layer','owner','owner_name','before_text','after_text')),'TEXT_IDENTITY_REQUIRED')
        check(re.fullmatch('[0-9A-Fa-f]+',r['handle']) and re.fullmatch('[0-9A-Fa-f]+',r['owner']) and r['handle'].upper() not in seen,'UNIQUE_NATIVE_HANDLE');seen.add(r['handle'].upper())
        check(isinstance(r['instances'],list) and r['instances'] and len(set(r['instances']))==len(r['instances']) and all(isinstance(x,str) and re.fullmatch('[0-9A-Fa-f]+',x) for x in r['instances']),'EXACT_INSTANCE_SET_REQUIRED')
        check(not any(ord(c)<32 for c in r['after_text']),'PLAIN_SINGLE_LINE_TEXT_REQUIRED')
