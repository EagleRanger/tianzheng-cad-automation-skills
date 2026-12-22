"""River names and directional symbols on verified sheets after viewport tiling."""
import sys,math,json,argparse
from pathlib import Path
BASE=Path(__file__).resolve().parent
SK=BASE.parents[2]
if not (SK/'cad-dimension-annotation').exists():SK=Path.home()/'.codex/skills'
G=SK/'cad-dimension-annotation/scripts/grid_runtime'
sys.path[:0]=[str(BASE),str(G),str(G/'deps')]
import grid_host as host
from grid_host import load,write,sha,Dependencies
from annotate_bank import frame,axes,channel,plan_sheet,validate,project,river_height,RIVER_MM
from plan_river import arrow
import numpy as np
import fitz
def layer(dwg,scope,folder,engine,refs=None,plan=None,plot=False):
    host.ROOT=engine
    refs=refs or scope['references']
    d=Dependencies(dwg,sha(dwg),Path(refs))
    opts=dict(survey=not plot or plan is None,sheets=sorted(r['code']for r in scope['sheets']),boxes=scope['boxes'])
    return host.run_stage(dwg,folder,'河名与流向',existing=opts,plot=plot,plan=plan,references=d)
def check_reaches(cfg):
    for name,r in cfg['catalog'].items():
        validate(name.isascii() and name.isalnum() and (r.get('basis') or '').strip(),'missing reach or evidence')
        flow=r.get('arrow_only',False)
        validate(type(flow) is bool and bool(r['name'].strip())== (not flow),'name and arrow_only conflict')
        validate(r.get('symbols') and len(r.get('banks',[]))==2,'missing flow source or banks')

def check_plan(cfg,layout,scan):
    # Recheck stored positions too. A refresh cannot override a project name, or
    # inherit an old viewport's flow direction just because the handle matches.
    check_reaches(cfg)
    slots={s['code']:s for s in cfg['sheets']}
    validate(len(slots)==len(cfg['sheets'])==len(layout) and set(slots)=={s['code'] for s in layout},'wrong sheet set')
    channels={k:channel(scan,r) for k,r in cfg['catalog'].items()}
    for z in layout:
        spec=slots[z['code']]
        ids=[m['reach'] for m,_ in z['labels']]+[h[0] for h in z['held']]
        validate(len(ids)==len(set(ids)) and sorted(ids)==sorted(spec['reaches']),'duplicate or missing reach')
        for m,ev in z['labels']:
            r=cfg['catalog'][m['reach']]
            flow=bool(r.get('arrow_only'))
            validate(m['code']==z['code'] and m['vp']==z['viewport'] and m['space']=='paper','wrong sheet or viewport')
            validate((m['action']=='flow')==flow and m['river']==' '.join(r['name'].replace(' ','')),'name or flow mismatch')
            if not flow:
                validate(m['height']>=river_height(r,z['date']),'undersized river label')
                if r.get('confirmed_banks') and not spec.get('overview'):
                    validate(m['action']=='local' and ev['normal_shift']==0,'replan on confirmed banks')
            pair=next(((a,b) for h,a,b in channels[m['reach']][1] if h==m['source']),None)
            validate(pair is not None,'unknown survey flow symbol')
            u=pair[1]-pair[0];d=np.subtract(m['head'],m['tail'])
            limit=34 if flow else min(90,r.get('max_turn',25))
            validate(u@d>0 and u@d>=math.cos(math.radians(limit))*np.linalg.norm(u)*np.linalg.norm(d),'survey flow conflict')
            validate(abs(math.remainder(math.atan2(d[1],d[0])-m['azimuth'],2*math.pi))<1e-6,'label and flow disagree')

def check_arrow(m,obj,vp):
    flow=m['action']=='flow'
    validate(len(obj['parts'])==(3 if flow else 4),'wrong number of arrow or text parts')
    tail,head=arrow({'part':obj['parts'][:3]})
    validate(math.dist(tail,project(vp,m['tail']))<1e-5 and math.dist(head,project(vp,m['head']))<1e-5,'moved or reversed river arrow')

def prepare(cfg,scan,pf):
    validate(cfg['sha256']==scan['sha256']==pf['sha256'],'wrong source version')
    recorded={r['code']for r in cfg['sheets']}
    validate(len(recorded)==len(cfg['sheets']) and recorded=={p['code']for p in pf['pages']},'check sheet list')
    check_reaches(cfg)
    geom={name:channel(scan,r)for name,r in cfg['catalog'].items()}
    return [plan_sheet(scan,pf,r,cfg,geom)for r in cfg['sheets']]
def write_copy(base,engine,cfg,scan,layout):
    src=Path(cfg['drawing']);digest=sha(src)
    validate(digest==cfg['sha256']==scan['sha256'],'stale base DWG')
    slots={r['code']:r for r in cfg['sheets']}
    validate(len(layout)==len(slots)==len({r['code']for r in layout}),'insufficient or duplicate sheet rows')
    marks=[]
    for z in layout:
        spec=slots[z['code']]
        validate(set(spec['reaches'])=={m['reach']for m,v in z['labels']}|{h[0]for h in z['held']},'unaccounted reach')
        for m,ev in z['labels']:
            validate(m['vp']==z['viewport'] and m['code']==z['code'] and m['height']>=max(3.5,z['date']['height']),'size or viewport mismatch')
            validate(m['space']=='paper' and m['river'].replace(' ','')==cfg['catalog'][m['reach']]['name'].replace(' ',''),'unexpected river')
            marks.append(m)
    validate(len(marks)>0,'No verified location')
    def cb(new,folder):
        validate(new['views']==scan['views'] and new['dates']==scan['dates'],'viewport or stamp changed')
        return marks
    base.mkdir(parents=True,exist_ok=False)
    write(base/'positions.json',layout);write(base/'scope.json',cfg)
    src2=layer(src,cfg,base/'write',engine,plan=cb)
    write(base/'refs.json',dict(load(Path(cfg['references'])),source_sha256=sha(src2)))
    data=layer(src2,cfg,base/'reopen',engine,base/'refs.json',plot=True)
    return verify(base)
def verify_printed_river(text,center,angle,segs):
    # SHX plots contain strokes, not necessarily searchable text. Check the actual
    # native character string and require ink at each expected character station.
    from pathlib import PureWindowsPath
    pair=tuple(PureWindowsPath(text[s]).stem.upper() for s in ('font','bigfont'))
    validate(text['style']=='_TCH_DIM' and pair==('SIMPLEX','GBCBIG'),'river font pair mismatch')
    validate(text['ht']>=RIVER_MM,'undersized river label')
    label=text['text']
    if not len(segs):return False
    size=text['ht']*72/25.4
    c,s=math.cos(angle),math.sin(angle)
    local=(np.mean(segs,axis=1)-center)@np.array([[c,s],[-s,c]])/size
    outer=(np.max(np.linalg.norm(segs-center,axis=2),axis=1)<size*(len(label)+1))
    stroke=(np.linalg.norm(segs[:,1]-segs[:,0],axis=1)<1.5*size)&outer
    words=label.split()
    if not words:return False
    for i,char in enumerate(words):
        dx=1.55*(i-(len(words)-1)*.5)
        glyph=local[stroke&(np.abs(local[:,0]-dx)<.68)&(np.abs(local[:,1])<.76)]
        if len(glyph)<3 or np.ptp(glyph[:,0])<.16 or np.ptp(glyph[:,1])<.16:return False
    return True
def proof_files(pages):
    files={}
    for page in pages:
        path=Path(page['file'])
        validate(path.is_file() and path.stat().st_size==page['bytes'],'missing or changed print')
        digest=sha(path)
        validate(not page.get('sha256') or digest==page['sha256'],'wrong PDF fingerprint')
        validate(page['code'] not in files,'duplicate printed sheet')
        files[page['code']]=digest
    return files

def verify(base):
    r=load(base/'reopen/native.json');p=load(base/'reopen/proof.json');w=load(base/'write/write.json');layout=load(base/'positions.json')
    src=load(base/'write/native.json')
    validate(w['sha256']==sha(base/'write/saved.dwg')==r['sha256']==p['sha256'],'version mismatch')
    validate(r['views']==src['views'] and r['dates']==src['dates'],'changed source views or title block')
    cfg=load(base/'scope.json')
    validate(cfg['sha256']==src['sha256'],'wrong survey version')
    check_plan(cfg,layout,src)
    bykey={v['key']:v for v in r['marks']if v.get('key')}
    validate(len(bykey)==len([v for v in r['marks']if v.get('key')]),'duplicated labels')
    validate(len(w['rows'])==len(w['repeats']) and all(b['updated']and a['handle']==b['handle']for a,b in zip(w['rows'],w['repeats'])),'repeat failed')
    expected={'paper|'+m['vp']+'|'+rec['code']+'|'+m['reach'] for rec in layout for m,_ in rec['labels']}
    validate(set(bykey)==expected,'unexpected river marks')
    files=proof_files(p['pages'])
    validate(set(files)=={row['code'] for row in layout},'wrong printed sheets')
    previous=base/'verified.json'
    if previous.exists():
        prior=load(previous)
        validate(prior.get('sha')==w['sha256'] and prior.get('pdf_sha256',files)==files,'different drawing or PDF in verified result')
    seen=[];issues=[];holds=[]
    for rec in layout:
        vp,paper,pt,dat=frame(r,p,rec['code'])
        holds.extend([[rec['code']]+item for item in rec['held']])
        with fitz.open(paper['file'])as pdf:
            validate(len(pdf)==1 and Path(paper['file']).stat().st_size==paper['bytes'],'missing or changed print')
            pg=pdf[0]
            segs=np.asarray([[[l[1].x,l[1].y],[l[2].x,l[2].y]] for it in pg.get_drawings()if it.get('color')==(0.,0.,0.) for l in it['items'] if l[0]=='l'and abs(l[1]-l[2])>.64])
            for m,ev in rec['labels']:
                key='paper|'+m['vp']+'|'+m['code']+'|'+m['reach'];obj=bykey[key]
                flow=m['action']=='flow'
                check_arrow(m,obj,vp)
                txt=obj['parts'][-1] if not flow else dict(text='',ht=m['height'],angle=m['azimuth']+vp['twist'],center=project(vp,m['at']))
                raw=txt['text'];ang=m['azimuth']+vp['twist']
                validate(raw==m['river'] and abs(txt['ht']-m['height'])<1e-6 and txt['ht']>=dat['minimum'],'height mismatch')
                validate(abs(math.remainder(txt['angle']-ang,math.pi))<1e-6,'text direction')
                validate(math.dist(project(vp,m['at']),txt['center'])<1e-5,'lost position')
                def proj(ps):return (np.asarray(ps)-pt)*np.array([1,-1])*72/25.4
                center=proj(txt['center'])
                if not flow and not verify_printed_river(txt,center,txt['angle'],segs):
                    issues.append([key,'inspect plotted SHX glyphs'])
                dif=[]
                for line in (obj['parts'] if flow else obj['parts'][:-1]):
                    expected=proj(line)
                    gap=min(np.max(np.linalg.norm(segs-a,axis=2),axis=1).min()for a in (expected,expected[::-1]))*25.4/72
                    dif.append(round(float(gap),4))
                if not dif or max(dif)>.22:issues.append([key,'check printed arrow'])
                seen.append(dict(key=key,word=raw,date=dat['height'],height=None if flow else txt['ht'],source=m['source'],rotate=ev['paper_deg'],world=ev['model_deg'],anchor=m['at'],arrow_error=dif,handle=obj['h'],center=center.tolist(),head=proj(obj['parts'][0][1]).tolist(),tail=proj(obj['parts'][0][0]).tolist()))
    flags=[phase for phase in ('write','reopen')if (lambda h:h['exit_code']!=0 or h['timed_out'] or h['private_cad_observed_foreground'] or not h['exited'])(load(base/phase/'host.json')['result'])]
    report=dict(status='CHECK' if issues or holds or flags else 'VERIFY_VISUAL',hosts=flags,pdf_sha256=files,sha=w['sha256'],labels=seen,issues=issues,held=holds,sheets=len(layout))
    write(base/'verified.json',report)
    return report

def refresh(cfg,raw,pf,prior):
    # Re-project stored survey coordinates. Never copy previous paper coordinates.
    current={r['key']:r for r in raw['marks']if r.get('key')}
    slots={q['code']:q for q in cfg['sheets']}
    validate(len(prior)==len(slots)==len({r['code'] for r in prior}),'changed printing set')
    wanted=set()
    for row in prior:
        spec=slots[row['code']]
        v,pg,o,date=frame(raw,pf,row['code'],cfg.get('min_height',3.5))
        validate(v['vp']==row['viewport'] and not row['held'],'unresolved or replaced viewport')
        row['date']=date
        validate(len(row['labels'])==len(spec['reaches']) and {m['reach']for m,_ in row['labels']}==set(spec['reaches']),'missing reach')
        for m,ev in row['labels']:
            key='paper|'+v['vp']+'|'+m['code']+'|'+m['reach']
            r=cfg['catalog'][m['reach']]
            validate(key in current and current[key]['record'][:2]==[m['vp'],m['source']] and m['source'] in r['symbols'],'lost source')
            validate(m['river'].replace(' ','')==r['name'].replace(' ','') and (m['action']=='flow')==bool(r.get('arrow_only')),'reach changed')
            wanted.add(key)
            for f in ('tail','head','at'):
                validate(np.all(np.abs(project(v,m[f])-v['pc'])<np.array([v['w'],v['h']])*.5),'new crop cuts anchor')
            m.update(fingerprint=axes(v),height=max(date['minimum'] if r.get('arrow_only') else river_height(r,date),m['height']))
            ev.update(date=date,paper_deg=math.degrees(m['azimuth']+v['twist']),screen_center=((project(v,m['at'])-o)*[1,-1]).tolist(),review='check resized symbol and collisions')
            ev.pop('bounds',None)
    validate(wanted==set(current),'old or extra marks')
    return prior
def main():
    import time
    ap=argparse.ArgumentParser(description="分幅后按实测河岸、流向符号及图签字高布置河名。默认仅求位置。")
    ap.add_argument('--job',type=Path)
    ap.add_argument('--out',type=Path)
    ap.add_argument('--base',type=Path,help='same-version native survey and PDF folder')
    ap.add_argument('--apply',action='store_true',help='write only a new isolated copy, reopen and plot')
    ap.add_argument('--refresh',type=Path,help='previous positions.json for re-projection')
    ap.add_argument('--audit',type=Path,help='recheck a completed result')
    a=ap.parse_args()
    if a.audit:
        result=verify(a.audit);print(result['status'],len(result['labels']));return int(result['status']=='CHECK')*2
    if not a.job or not a.out:ap.error('--job and --out required')
    cfg=load(a.job);root=a.out.resolve()
    src=Path(cfg['drawing'])
    validate(sha(src)==cfg['sha256'],'input mismatch')
    validate(len(cfg['sheets'])>0 and all(r['reaches']and len(r['reaches'])==len(set(r['reaches']))for r in cfg['sheets']),'empty or repeated reach')
    engine=BASE/'native'
    if a.apply or not a.base:
        validate(sha(engine/'GridNative.dll')==load(engine/'build.json')['sha'],'unregistered native module')
    root.mkdir(parents=True,exist_ok=False)
    start=time.monotonic()
    if not a.base:layer(src,cfg,root/'survey',engine,plot=True)
    d=a.base or root/'survey'
    raw=load(d/'native.json');pf=load(d/'proof.json')
    validate(raw['sha256']==pf['sha256']==cfg['sha256'],'wrong survey')
    for p in pf['pages']:
        f=Path(p['file'])
        validate(f.is_file() and f.stat().st_size==p['bytes'] and (not p.get('sha256') or sha(f)==p['sha256']),'changed baseline PDF')
    t=time.monotonic()
    if a.refresh:layout=refresh(cfg,raw,pf,load(a.refresh))
    else:
        validate(not raw['marks'],'existing marks need --refresh')
        layout=prepare(cfg,raw,pf)
    check_plan(cfg,layout,raw)
    write(root/'positions.json',layout)
    elapsed=time.monotonic()-t
    held=[(x['code'],r)for x in layout for r in x['held']]
    status='UNPLACED' if held else 'PLANNED'
    if a.apply and not held:
        status=write_copy(root/'result',engine,cfg,raw,layout)['status']
    log=dict(status=status,input_sha256=cfg['sha256'],labels=sum(len(q['labels'])for q in layout),held=held,
             read_s=round(t-start,3),planning_s=round(elapsed,3),total_s=round(time.monotonic()-start,3),activity='native_script',ai_tokens=None)
    write(root/'measurement.json',log);print(json.dumps(log,ensure_ascii=False))
    return 2 if held or status=='CHECK' else 0
if __name__=='__main__':sys.exit(main())
