"""Printed sheet IDs and index leader clearances. Units in paper mm."""
import math,re
from pathlib import Path
import json

def require(test,message):
    if not test: raise ValueError(message)

def label(target, codes, source=None):
    # Shorten only with an explicit, complete, unambiguous single-volume list.
    if not codes:return target
    names=[str(c).strip().upper() for c in codes]
    rows=[re.fullmatch(r'(.+)-(\d+)',c) for c in names]
    if not all(rows) or len({m[1] for m in rows})!=1:return target
    def match(t):
        t=str(t).strip().upper()
        return [m for m in rows if m[0]==t or m[0].endswith('-'+t)]
    if source and len(match(source))!=1:return target
    found=match(target)
    if len(found)!=1 or len(match(found[0][2]))!=1:return target
    return found[0][2]

def check_caption(length_mm,text_end_mm,min_gap_mm=1.5):
    return length_mm-text_end_mm>=min_gap_mm-1e-6

def paper_plan(job):
    cfg=job['index_paper']
    raw=json.loads(Path(cfg['native']).read_bytes())
    require(raw['source_sha256']==job['sha'],'wrong native snapshot')
    records={x['handle']:x for x in raw['entities'] if x['type']=='TDbSymbIndexPointer'}
    require(len(records)==len(raw['entities']) and set(records)==set(cfg['targets']),'check full index inventory')
    changes=[]
    for h,x in records.items():
        parts=x['display']['pieces'][0]['pieces']
        top,bottom=[p['text'] for p in parts[2:4]]
        target=cfg['targets'][h]
        require(target==bottom or target.endswith('-'+bottom),'wrong reference '+h)
        display=label(target,cfg['codes'])
        if display==target:display=bottom
        before=[p[:2] for p in x['grips'][:3]]
        after=cfg['positions'].get(h,before)
        require(len(after)==3 and after[2]==before[2],'anchor changed '+h)
        if h in cfg['positions']:
            require((len(x['grips']) in (6,7) or (len(x['grips'])==8 and before[1:]==after[1:])) and x['properties']['UpText'],'unsupported grip layout')
            rule=cfg['caption'][h]
            length=math.dist(after[0],after[1])*rule['scale']
            require(check_caption(length,rule['ink_end_mm'],rule['gap_mm']),'caption hits own leg '+h)
            require(sum((a-b)*(c-b) for a,b,c in zip(after[0],after[1],after[2]))<=1e-5,'acute leader '+h)
        if display!=bottom or after!=before:
            changes.append(dict(handle=h,layer=x['layer'],top=top,bottom=bottom,display=display,
                up=x['properties']['UpText'],down=x['properties']['DownText'],before=before,after=after))
    require(set(cfg['positions'])<=set(records) and changes,'empty or unknown index selection')
    return changes

def check_inventory(job,records):
    cfg=job['index_paper']
    original=json.loads(Path(cfg['native']).read_bytes())
    edits={r['handle']:r for r in paper_plan(job)}
    for old in original['entities']:
        h=old['handle']
        require(h in records,'missing index '+h)
        r=records[h];spec=edits.get(h)
        require(r['type']==old['type'] and r['properties']==old['properties'] and r['layer']==old['layer'],'changed role or style '+h)
        a,b=[v['display']['pieces'][0]['pieces'] for v in (old,r)]
        require(a[2]['text']==b[2]['text'] and b[3]['text']==(spec['display'] if spec else a[3]['text']),'wrong sheet or number '+h)
        expected=spec['after'] if spec else old['grips'][:3]
        require(len(r['grips'])==len(old['grips']) and all(math.dist(u[:2],v[:2])<1e-5 for u,v in zip(expected,r['grips'])),'grip or anchor changed '+h)
        require(abs(a[0]['geometry']['radius']-b[0]['geometry']['radius'])<1e-6,'circle changed '+h)
