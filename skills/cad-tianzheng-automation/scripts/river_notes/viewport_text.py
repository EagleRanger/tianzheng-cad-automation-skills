"""Effective heights in plotted millimetres. Input is the visible native child, not its style name."""
import math,sys,hashlib,json,csv,argparse
from pathlib import Path
from collections import Counter,defaultdict
HERE=Path(__file__).resolve().parent
FLOOR=3.5
NORMAL=4.0
def positive(*values):
    if not all(isinstance(q,(float,int))and not isinstance(q,bool)and math.isfinite(q)and q>0 for q in values):
        raise ValueError('Invalid scale or text height')
def nominal(custom,plot=1.,existing=0.,dense=False,date=4.):
    positive(custom,plot,date)
    if existing!=0:positive(existing)
    paper=max(FLOOR if dense else max(NORMAL,date),existing*custom*plot)
    return paper/(plot*custom)
def paper_height(height,scale,plot=1.):
    positive(height,scale,plot)
    return height*scale*plot
def project(v,x,y):
    c,s=math.cos(v['twist']),math.sin(v['twist'])
    x-=v['target'][0];y-=v['target'][1]
    return v['pc'][0]+(c*x-s*y-v['view'][0])*v['z'],v['pc'][1]+(s*x+c*y-v['view'][1])*v['z']
def visible(v,r):
    if r.get('layout'):
        if r['layout']!=v['layout']:return None
        x,y=r['lo'];X,Y=r['hi']
    else:
        if not v['on'] or v['_mask'].intersection(r['mask']):return None
        ps=[project(v,x,y)for x in (r['lo'][0],r['hi'][0])for y in (r['lo'][1],r['hi'][1])]
        xs,ys=zip(*ps);x,y,X,Y=min(xs),min(ys),max(xs),max(ys)
    a,b=v['pc'];a1,b1,a2,b2=a-v['w']/2,b-v['h']/2,a+v['w']/2,b+v['h']/2
    if x>a2 or X<a1 or y>b2 or Y<b1:return None
    return 'edge' if x<a1 or y<b1 or X>a2 or Y>b2 else 'inside'
def role(q):
    if q['via']:return '地形外参'
    if q['lay']=='RV-FLOW':return '河名'
    names={'AcDb3PointAngularDimension':'圆心角','AcDbAlignedDimension':'线性尺寸','TDbRadiusDim':'半径','TDbDimension2':'天正尺寸','TDbSymbElevation':'标高','TDbSymbCoord':'坐标','TDbSymbIndexPointer':'索引','TDbSymbNorthThumb':'指北针','TDbSymbSection':'剖切'}
    if q['type']=='TDbText' and '乔木'in q['lay']:return '乔木'
    if q['type']=='TDbSymbMultiLeader' and '地被'in q['lay']:return '地被'
    return names.get(q['type'],'其他文字')
def index_status(q,raw,scale):
    # Native height is the control. The label inside a ring is automatically fitted by TCH.
    meta=raw.get("indices",{}).get(q['root'])
    if not meta or q.get('via') or not meta.get('circles'):return 'INDEX_CHECK',None,None
    ht=meta['height'];factor=meta['scale']
    positive(ht,factor)
    center=[(a+b)*.5 for a,b in zip(q['lo'],q['hi'])]
    internal=any(math.dist(center,[c['x'],c['y']]) < c['r'] for c in meta['circles'])
    if abs(ht-FLOOR)>1e-5 or abs(ht*factor*scale-FLOOR)>1.e-4:
        return 'INDEX_CHECK',ht,internal
    if not internal and q['height']*scale<FLOOR-1e-7:return 'LOW',ht,False
    return 'OK',ht,internal
def area_exponent(q,parts,v):
    """Require a smaller raised exponent beside the same native area's metre unit."""
    if q['s'].strip() not in ('2','²') or q.get('mixed') or q.get('via'):
        return False
    def centre(w):
        x,y=[(a+b)/2 for a,b in zip(w['lo'][:2],w['hi'][:2])]
        return (x,y) if w['layout'] else project(v,x,y)
    x,y=centre(q)
    for unit in parts:
        if (unit['type']!=q['type'] or unit['lay']!=q['lay'] or
                not unit['s'].strip().lower().endswith('m') or
                not any(ch.isdigit() for ch in unit['s']) or unit.get('mixed') or
                visible(v,unit) is None or not 0<q['height']<unit['height']):
            continue
        u,b=centre(unit)
        h=unit['height']*(1. if q['layout'] else v['z'])
        if 0<x-u<6*h and 0<y-b<h:
            return True
    return False


def screen(raw,scope):
    if raw['sha256']!=scope['sha256'] or raw.get('status')!='READ':raise ValueError('wrong or incomplete source')
    found={q['vp']:q for q in raw['views']}
    selected=scope['viewports']
    if not selected or len(selected)!=len({q['vp']for q in selected}):raise ValueError('empty or duplicate viewport')
    items=[];warnings=list(raw.get('errors',[]));stats=[];shared=defaultdict(set)
    groups=defaultdict(list)
    for word in raw['words']:
        if role(word)=='地被':
            groups[(word['layout'],word['root'])].append(word)
    for r in selected:
        v=found[r['vp']].copy();v['_mask']=set(v['frozen']);vkey=v['vp']
        if v['clip']or v['perspective']or v['dir']!=[0,0,1] or not v['on']:
            warnings.append(dict(viewport=vkey,issue='unsupported/disabled viewport'));continue
        plot=r.get('plot',1.);positive(v['z'],plot);seen=[]
        for q in raw['words']:
            kind=visible(v,q)
            if kind is None:continue
            scale=(1. if q['layout']else v['z'])*plot
            h=q['height'];p=paper_height(h,scale);flag='LOW' if p<FLOOR-1e-7 else 'OK'
            if q.get('mixed'):flag='INLINE_CHECK'
            group=role(q);token=(q['via'],q['root'])
            exponent=group=='地被' and area_exponent(q,groups[(q['layout'],q['root'])],v)
            if exponent:
                group='面积上标'
                flag='OK'
            control=None;ring=None
            if q['type']=='TDbSymbIndexPointer':
                flag,control,ring=index_status(q,raw,scale)
            shared[token].add(round(scale,8))
            row=dict(code=r['code'],vp=vkey,role=group,owner=q['root'],part=q['addr'],space='paper' if q['layout']else 'model',origin=q['via'],layer=q['lay'],native=q['type'],content=q['s'],position=kind,scale=scale,actual=round(p,6),minimum=round(nominal(scale,existing=h,dense=True),8),preferred=round(nominal(scale,existing=h,date=r.get('date',NORMAL)),8),status=flag,control_mm=control,inside_index=ring)
            if exponent:
                row['superscript_verified']=True
            if exponent or q['type']=='TDbSymbIndexPointer':
                row['minimum']=row['preferred']=None
            items.append(row);seen.append(row)
        stats.append(dict(code=r['code'],vp=vkey,count=len(seen),low=sum(i['status']=='LOW'for i in seen),index_checks=sum(i['status']=='INDEX_CHECK'for i in seen),height_min=min((i['actual']for i in seen if not i.get('inside_index') and not i.get('superscript_verified')),default=None)))
        if not seen:warnings.append(dict(viewport=vkey,issue='no text evidence'))
    for item in items:
        item['multiscale']=len(shared[item['origin'],item['owner']])>1
    return dict(status='REVIEW_REQUIRED' if warnings or any(i['status']!='OK'for i in items) else 'HEIGHT_ONLY_OK',
                sha256=raw['sha256'],floor_mm=FLOOR,preferred_mm=NORMAL,issues=warnings,views=stats,items=items)
def export(path,result):
    (path/'height.json').write_text(json.dumps(result,ensure_ascii=False,allow_nan=False),encoding='utf8')
    if result['items']:
        with (path/'height.csv').open('w',encoding='utf-8-sig',newline='')as f:
            w=csv.DictWriter(f,fieldnames=list(result['items'][0]));w.writeheader();w.writerows(result['items'])
def load(f):return json.loads(Path(f).read_bytes())
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def goals(status,raw,tree_leads=None):
    vs={v["vp"]:v for v in raw["views"]}
    objects=defaultdict(list)
    for q in status['items']:
        if not q['origin'] and q['role']!='面积上标' and q['native']!='TDbSymbIndexPointer':
            objects[q['owner']].append(q)
    todo=[]
    for h,rows in objects.items():
        if any(q['multiscale'] or q['status']=='INLINE_CHECK' for q in rows):continue
        smallest=min(x['actual'] for x in rows)
        if smallest>=FLOOR-1.e-7 or smallest<=0:continue
        example=rows[0];factor=(FLOOR+.0001)/smallest
        if factor>=3:continue
        bounds={}
        if example['role']=='乔木':
            if not tree_leads or not tree_leads.get(h):continue
            bounds.update(lead=tree_leads[h])
        todo.append(dict(root=h,rx=example['native'],lay=example['layer'],factor=factor,**bounds))
    return todo

def area_lines(raw,report):
    """Read actual child extents. Detect a new wrap even when the stored name is unchanged."""
    angles={v['vp']:v['twist'] for v in raw['views']}
    seen={r['owner']:angles[r['vp']] for r in report['items'] if r['role']=='地被'}
    parts=defaultdict(list)
    for q in raw['words']:
        if not q['via'] and q['root'] in seen:parts[q['root']].append(q)
    output={}
    for k,words in parts.items():
        if len(words)!=3 or words[-1]['s']!='2':
            output[k]='check';continue
        a,b,c=words
        def center(w):return [(x+y)*.5 for x,y in zip(w['lo'],w['hi'])]
        co=math.cos(seen[k]);si=math.sin(seen[k])
        def vec(x,y):
            u,v=[i-j for i,j in zip(center(y),center(x))]
            return (u*co-v*si,u*si+v*co)
        ab,bc=vec(a,b),vec(b,c)
        if bc[0]<=0 or bc[1]<=0:output[k]='check'
        elif abs(ab[1])<.32*a['height'] and ab[0]>0:output[k]='inline'
        else:output[k]='dual'
    return output
def verify_trial(old,new,scope):
    # Native handles remain stable. Explosion order and viewport freeze list order need not.
    def atoms(raw):return Counter((t['via'],t['root'],t['s'])for t in raw['words'])
    def views(raw):return {v['vp']:dict(v,frozen=sorted(v['frozen']))for v in raw['views']}
    a,b=atoms(old),atoms(new)
    original=screen(old,scope);current=screen(new,dict(scope,sha256=new['sha256']))
    def windows(result):
        return Counter((r['vp'],r['owner'],r['content']) for r in result['items'] if not r['origin'] and r['position']=='inside')
    present=Counter((r['vp'],r['owner'],r['content'])for r in current['items']if not r['origin'])
    src=area_lines(old,original);dst=area_lines(new,current)
    def indexes(z):
        return (z.get('indices',{}),sorted((w['root'],w['s'],w['height'],w['lo'],w['hi']) for w in z['words']if w['type']=='TDbSymbIndexPointer'))
    return dict(changed_indices=indexes(old)!=indexes(new),changed_rows=[k for k in src if dst.get(k)!=src[k] or dst.get(k)=='check'],lost=list((a-b).elements()),added=list((b-a).elements()),lost_in_view=list((windows(original)-present).elements()),
                view_changes=views(old)!=views(new),read_errors=old['errors']+new['errors'])
def trial(job,root,gh):
    # Creates only a disposable, non-issued copy. No source edits or xref changes.
    src=Path(job['drawing']);refs=Path(job['references'])
    pages=sorted(job.get('print_sheets') or dict.fromkeys(m['code'] for m in job['viewports']))
    if not set(pages)<={m['code']for m in job['viewports']}or len(set(pages))!=len(pages):raise ValueError('check proof list')
    opts=dict(boxes=job['boxes'],sheets=pages)
    def changes(raw,folder):
        result=screen(raw,job)
        if result['issues']:raise ValueError('incomplete readback')
        targets=goals(result,raw,job.get('tree_leads'))
        links=[m['lead']for m in targets if 'lead'in m]
        if len(links)!=len(set(links)):raise ValueError('reused planting leader')
        gh.write(root/'targets.json',targets)
        if not targets:raise ValueError('no editable single-scale undersized objects')
        return targets
    new=gh.run_stage(src,root/'write','全视口文字',plan=changes,references=gh.Dependencies(src,job['sha256'],refs),existing=opts)
    gh.write(root/'refs.json',dict(load(refs),source_sha256=gh.sha(new)))
    data=gh.run_stage(new,root/'reopen','全视口文字',plot=True,references=gh.Dependencies(new,gh.sha(new),root/'refs.json'),existing=opts)
    report=confirm(root,job)
    print(report['status'],report['unresolved'],report['proof_pages'])
    return 2 if report['status']=='HOLD' or report['unresolved'] else 0
def confirm(folder,scope,reprint=None):
    old=load(folder/'write/native.json');new=load(folder/'reopen/native.json')
    proof_root=Path(reprint) if reprint else folder/'reopen'
    if reprint:
        replay=load(proof_root/'native.json')
        if replay['sha256']!=new['sha256'] or replay['words']!=new['words'] or replay['errors'] or verify_trial(new,replay,dict(scope,sha256=new['sha256']))['view_changes']:
            raise ValueError('reprint not identical')
        prior=load(folder/'reopen/proof.json');actual=load(proof_root/'proof.json')
        for p0,p1 in zip(prior['pages'],actual['pages'],strict=True):
            if any(p0[k]!=p1[k] for k in ('code','layout','ratio','window','units','media','ctb','origin')):raise ValueError('different window')
    proof=load(proof_root/'proof.json');written=load(folder/'write/write.json')
    if not (old['sha256']==scope['sha256']==digest(scope['drawing']) and digest(folder/'write/saved.dwg')==new['sha256']==proof['sha256']==written['sha256']):
        raise ValueError('input, output or proof version changed')
    diff=verify_trial(old,new,scope)
    diff['held']=written['held']
    for phase in ('write','reopen'):
        h=load((proof_root if phase=='reopen'else folder/phase)/'host.json')['result']
        if h['exit_code']or not h['exited']or h['timed_out']or h['private_cad_observed_foreground']:diff[phase]='check host'
    sel=sorted(scope.get('print_sheets') or dict.fromkeys(v['code']for v in scope['viewports']))
    if [p['code']for p in proof['pages']]!=sel or any(not Path(p['file']).is_file() or Path(p['file']).stat().st_size!=p['bytes']for p in proof['pages']):diff['print']='incomplete'
    checked=screen(new,dict(scope,sha256=new['sha256']))
    export(folder,checked)
    result=dict(status='HOLD'if any(diff.values())or checked['issues'] else 'REVIEW_PRINTS',diff=diff,
                unresolved=Counter(r['role'] for r in checked['items'] if r['status']!='OK'),proof_pages=len(proof['pages']),
                actual_sha256=new['sha256'],source_sha256=old['sha256'],changed=len(written['rows']),visual_acceptance=False)
    if reprint:
        result['reprint']=str(proof_root);result['first_host']=load(folder/'reopen/host.json')['result']
    (folder/('checked_reprint.json' if reprint else 'trial.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    return result

def main():
    ap=argparse.ArgumentParser(description='按真实视口核全部文字及纸空间覆盖。只读原稿，输出逐窗逐字清单。')
    ap.add_argument('--job',type=Path,required=True);ap.add_argument('--out',type=Path)
    ap.add_argument('--scan',type=Path,help='Reuse matching native.json without starting a CAD host')
    ap.add_argument('--trial',action='store_true',help='only create a new sizing trial on a copy, reopen and re-measure')
    ap.add_argument('--recheck',type=Path,help='check saved trial with original source')
    ap.add_argument('--reprint',type=Path,help='verify a same-version second native print after an abnormal exit')
    a=ap.parse_args();job=load(a.job);src=Path(job['drawing'])
    if digest(src)!=job['sha256']:raise ValueError('stale drawing')
    if a.recheck:
        report=confirm(a.recheck,job,a.reprint);print(report['status'],report['unresolved'])
        return 2 if report['status']=='HOLD' or report['unresolved'] else 0
    if not a.out:ap.error('--out required')
    if a.scan and a.trial:ap.error('fresh native read required for trial')
    folder=a.out.resolve();folder.mkdir(parents=True,exist_ok=False)
    if a.scan:raw=load(a.scan)
    else:
        skills=HERE.parents[2]
        if not (skills/'cad-dimension-annotation/scripts/grid_runtime/grid_host.py').exists():skills=Path.home()/'.codex/skills'
        sys.path.insert(0,str(skills/'cad-dimension-annotation/scripts/grid_runtime'))
        import grid_host as gh
        gh.ROOT=HERE/'textnative'
        if gh.sha(gh.ROOT/'GridNative.dll')!=load(gh.ROOT/'build.json')['sha']:raise ValueError('native module changed')
        if a.trial:return trial(job,folder,gh)
        refs=gh.Dependencies(src,job['sha256'],Path(job['references']))
        raw=gh.run_stage(src,folder/'read','全视口文字',references=refs,existing=dict(boxes=job['boxes']))
        h=load(folder/'read/host.json')['result']
        if h['exit_code']or not h['exited']or h['timed_out']or h['private_cad_observed_foreground']:raise ValueError('check native host')
    result=screen(raw,job);export(folder,result)
    print(result['status'],len(result['views']),len(result['items']),Counter(x['status']for x in result['items']))
    return 0 if result['status']=='HEIGHT_ONLY_OK' else 2
if __name__=='__main__':sys.exit(main())
