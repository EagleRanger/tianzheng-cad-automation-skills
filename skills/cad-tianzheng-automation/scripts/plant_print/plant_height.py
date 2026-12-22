"""Existing native text resize followed by a separate, verified layout job."""
from pathlib import Path
from collections import defaultdict,Counter
import math
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from river_notes.viewport_text import FLOOR,NORMAL,nominal,paper_height

def need(cond,msg):
    if not cond:raise ValueError(msg)

def bindings(cfg,src):
    need(src.get('status')=='READ' and src['sha256']==cfg['sha256'],'require matching native source')
    entities={r['h']:r for r in src['rows']}
    views={v['h']:v for v in src['views']}
    controls={}
    boxes=[]
    used_leads=set()
    for node in cfg['nodes']:
        scales={float(views[v]['CustomScale']) for v in node['views']}
        need(len(scales)==1 and next(iter(scales))>0,'multiple scales in one planting group')
        for g in node['groups']+node['areas']:
            key=g.get('text') or g['label']
            need(key not in controls,'label assigned twice')
            row=entities[key]
            lead=g.get('lead')
            role='TDbText' if lead else 'TDbSymbMultiLeader'
            need(row['rx']==role and row['Visible'] and row.get('tt'),'unsupported planting label '+key)
            if lead:
                need(lead not in used_leads and len(entities[lead]['v'])==3,'unbound tree leader '+key)
                used_leads.add(lead)
            parts=row['tt']
            if not lead and len(parts)>2 and parts[-1]['s'].strip() in ('2','²') and parts[-2]['s'].strip().lower().endswith('m'):
                parts=parts[:-1]
            heights=[p['Height'] for p in parts]
            need(heights and min(heights)>0 and max(heights)-min(heights)<1e-5,'mixed body heights '+key)
            controls[key]=dict(rx=role,lay=row['Layer'],lead=lead,views=node['views'],
                               scale=next(iter(scales)),body=min(heights),words=[t['s'] for t in row['tt']])
            for text in row['tt']:
                a,b,c,d=text['b']
                boxes.append([a-1,b-1,c+1,d+1])
    need(controls and not used_leads.intersection(controls),'insufficient planting scope')
    return controls,boxes

def resize_request(controls,raw,dense):
    views={v['vp']:v for v in raw['views']}
    words=defaultdict(list)
    for word in raw['words']:
        if not word.get('via') and not word.get('layout') and word['root'] in controls:
            words[word['root']].append(word)
    marks=[]
    for key,item in controls.items():
        scale=item['scale']
        need(all(abs(views[v]['z']-scale)<1e-8 and views[v]['on'] for v in item['views']),'viewport changed')
        parts=words[key]
        need(Counter(t['s'] for t in parts)==Counter(item['words']),'planting text changed '+key)
        need(all(t['type']==item['rx'] for t in parts),'role changed '+key)
        need(all(abs(t['height']-item['body'])<1e-5 or t['s'].strip() in ('2','²') for t in parts),'native height changed '+key)
        if paper_height(item['body'],scale)>=FLOOR-1e-7:continue
        # Up-round in model units only to the precision of native text controls.
        want=math.ceil(nominal(scale,dense=dense)*1e5)/1e5
        factor=want/item['body']
        need(1<factor<3,'unsupported resize ratio '+key)
        marks.append(dict(root=key,rx=item['rx'],lay=item['lay'],lead=item['lead'],factor=factor))
    return marks

def prepare(cfgfile,root,before,dense,host):
    cfg=host.load(cfgfile)
    src=Path(cfg['drawing']);refs=Path(cfg['references'])
    need(host.sha(src)==cfg['sha256'] and not root.exists(),'source changed or existing output')
    controls,boxes=bindings(cfg,host.load(before/'native.json'))
    root.mkdir(parents=True)
    native=HERE.parent/'river_notes/textnative'
    need(host.sha(native/'GridNative.dll')==host.load(native/'build.json')['sha'],'verify native height module')
    scope=dict(boxes=boxes,sheets=cfg['sheets'])
    def plan(raw,folder):
        rows=resize_request(controls,raw,dense)
        host.write(root/'height-targets.json',rows)
        need(bool(rows),'no undersized labels in this scope')
        return rows
    previous=host.ROOT
    try:
        host.ROOT=native
        out=host.run_stage(src,root/'resize','种植正文',existing=scope,plan=plan,
                           references=host.Dependencies(src,cfg['sha256'],refs))
    finally:
        host.ROOT=previous
    outcome=host.load(root/'resize/host.json')['result']
    need(outcome['exited'] and not outcome['exit_code'] and not outcome['timed_out'] and
         not outcome['private_cad_observed_foreground'],'verify private resize host')
    written=host.load(root/'resize/write.json');expected=host.load(root/'height-targets.json')
    need(not written.get('held') and Counter(x['root'] for x in written['rows'])==Counter(x['root'] for x in expected),
         'native height edits incomplete, inspect resize/write.json')
    digest=host.sha(out)
    binding=root/'resized-refs.json'
    host.write(binding,dict(host.load(refs),source_sha256=digest))
    job=dict(cfg,sha256=digest,drawing=str(out.resolve()),references=str(binding.resolve()))
    host.write(root/'resized.json',job)
    need(host.sha(src)==cfg['sha256'],'original changed')
    print('RESIZED_COPY_REQUIRES_LAYOUT',len(expected),str(root/'resized.json'))
