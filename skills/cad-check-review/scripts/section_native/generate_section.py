"""Generate a bound, measured CAD section in an isolated copy of a drawing with an approved model-space template."""
import argparse,csv,json,sys,math,os,time
from pathlib import Path
from section_model import load,save,need,sha,drawing
ROOT=Path(__file__).resolve().parent
BASE=ROOT.parents[2]
def modules():
    index=ROOT.parents[1]/'references/cad-method-index.json'
    library=os.environ.get('CAD_AUTOMATION_ROOT') or load(index)['library_root']
    eng=BASE/library[len('@skills/'):] if library.startswith('@skills/') else Path(library)
    grid=BASE/'cad-dimension-annotation/scripts/grid_runtime'
    sys.path[:0]=[str(grid),str(grid/'deps'),str(eng/'scripts'),str(eng/'.tools/terrain-python')]
    import grid_host as host
    import build_terrain_section as terrain
    return grid,host,terrain

def proof_info(folder):
    raw=load(folder/'host.json')['result']
    need(raw['exited'] and not raw['timed_out'] and raw['exit_code']==0 and not raw['private_cad_observed_foreground'],'check host receipt')

def verify(folder,cfg,manual,terrain):
    root=folder/'build';check=folder/'reopen'
    old=load(root/'native.json');now=load(check/'native.json')
    log=load(root/'write.json');plot=load(check/'proof.json')
    fresh=sha(root/'saved.dwg')
    need(sha(Path(cfg['source']))==old['sha256']==log['input']==cfg['sha256'],'wrong input')
    need(fresh==log['sha256']==plot['sha256']==now['sha256'],'mismatched output')
    need(not now['LineWeightDisplay'] and all(old[k]==now[k]for k in ('section','plan','cut','start','end','control','sources')),'changed source, symbol or layout')
    for path in (root,check):proof_info(path)
    recipe=load(root/'recipe.json')
    support={}
    marks,d=drawing(old,cfg,manual,terrain,support=support)
    need(marks==load(root/'job.json')['marks'] and d==recipe,'input profile changed after output')
    byid={m['id']:m for m in marks}
    actual={q['h']:q for q in now['members']}
    need(len(actual)==len(marks)==len(log['rows']) and len(byid)==len(marks),'object count')
    need(set(actual)=={q['h'] for q in log['rows']} and not set(actual).intersection(log['retired']),'unbound old elements')
    measured=[];ack={};glyphs=[]
    for ref in log['rows']:
        r=actual[ref['h']];m=byid[ref['id']];kind=m['kind'];pts=m['pts']
        need(r['Visible'] and r['Layer']==cfg['style']['layer'],'hidden member')
        ack[m['id']]=r['h']
        if kind=='distance':
            need(r['rx']=='TDbDimension2'and max(math.dist(a[:2],b)for a,b in zip(r['g'][:4],pts*2))<1.e-5,'lost projected endpoints')
            size,height,factor=r['measurement']
            need(abs(size-math.dist(*pts)*1000)<.001 and factor==1000 and height*now['section']['CustomScale']>=3.4999,'wrong dimension or scale')
            measured.append(dict(name=m['id'],handle=r['h'],mm=size,height_mm=height*now['section']['CustomScale']))
        elif kind=='profile':
            vv=r['geometry']['verts']
            need(len(vv)==len(pts)and max(math.dist(a[:2],b)for a,b in zip(vv,pts))<.00001,'changed path '+m['id'])
        elif kind=='stroke':
            need(max(math.dist(a[:2],b)for a,b in zip(r['geometry']['p'],pts))<.00001,'changed hatch or divider')
        elif kind=='symbol':
            need(math.dist(r['geometry']['ins'][:2],pts[0])<.00001,'symbol off its ground point')
        else:
            if kind in ('elevation','leader'):
                i=0 if kind=='elevation' else 2
                need(math.dist(r['g'][i][:2],pts[0])<.00001,'annotation grip moved')
            if kind=='label':
                glyphs_in_order=sorted(r['children'],key=lambda t:t['b'][0])
                word=''.join(t['s'] for t in glyphs_in_order).replace(' ','')
                need(word==m['label'].replace(' ','') and r['props']['Text']==m['label'],'native text/child mismatch '+ref['id'])
            else:need(any(t['s']==m['label']for t in r['children']),'missing printed source label '+ref['id'])
            for t in r['children']:
                height=t.get('Height',t.get('height',0))*now['section']['CustomScale']
                need(height>=3.4999,'undersize text '+ref['id'])
                if kind=='elevation':
                    x,y,u,v=t['b'];x0,y0=d['base']
                    from shapely.geometry import box,LineString
                    shape=box(x-x0,y-y0,u-x0,v-y0)
                    clearance=shape.distance(LineString(d['existing']['trace']))*now['section']['CustomScale']
                    need(clearance>.1,'ground cuts elevation text '+m['label'])
                    glyphs.append(dict(key=m['id'],text=m['label'],height_mm=height,ground_gap_mm=clearance))
    # Do not accept an override merely because its value and grip survived.
    from shapely.geometry import box,LineString,Polygon
    ink=[];hazards=[]
    for key,h in ack.items():
        a=actual[h]
        if key in ('existing','design','green','wall','water'):
            vv=[q[:2]for q in a['geometry']['verts']]
            hazards.append((key,Polygon(vv)if key=='wall' else LineString(vv)))
        if key.startswith(('spot-','wall-toe','slope-toe','water-note')):
            ink.extend((key,box(*g['b'])) for g in a['children'])
            if key!='water-note':
                x,y=a['g'][0][:2]
                hazards.append((key+' triangle',box(x-.44,y,x+.45,y+.19)))
    for i,(k,b) in enumerate(ink):
        for n,geom in hazards+ink[:i]:
            if k!=n:need(b.distance(geom)*now['section']['CustomScale']>.1,'printed ink conflict '+k+' / '+n)
    need(abs(measured[0]['mm']-sum(q['mm']for q in measured[1:]))<.001,'chain does not close')
    need(len(plot['pages'])==len(cfg['scope']['sheets']),'missing print')
    for page in plot['pages']:
        need(page['useStyles'] and page['ctb'] and Path(page['file']).stat().st_size>1000,'unverified print')
    result=dict(sha256=fresh,original=cfg['sha256'],source_preserved=True,template_retired=len(log['retired']),created=len(actual),roles=ack,spot_text=glyphs,dimensions=measured,
                scope='REOPENED_PLOTTED_REVIEW_DESIGN',inputs=recipe['levels'],manual=recipe['extra'],coverage=recipe['existing']['status'],plots=[p['code'] for p in plot['pages']])
    result['survey_support']=support_summary(support)
    return result

def support_summary(support):
    data=support['existing']
    return dict(measured_points=data['unique_samples'],on_axis=data['on_cut'],nearest_m=data['nearest_m'],
                within_m=data['within_m'],tin_sources=data['source_points'],tin_faces=support['face_count'],
                intervals=support['interval_count'],coverage=support['coverage'],terrain_accepted=False,
                review=support['review'],mapped_crossings=len(support.get('features',{}).get('crossings',[])),
                surface_intervals_pending=len(support.get('features',{}).get('intervals',[])),
                unresolved_features=support.get('features',{}).get('unresolved',[]))

def execute(job,folder,settings=None,apply=False,recheck=False):
    grid,gh,terrain=modules()
    cfg=load(job);profile=load(settings or Path(cfg['manual']))
    src=Path(cfg['source']);tag=cfg['sha256']
    need(sha(src)==tag,'source fingerprint differs')
    if recheck:return verify(folder,cfg,profile,terrain)
    need(not folder.exists(),'use a new directory')
    sc=cfg['scope']
    folder.mkdir(parents=True)
    save(folder/'parameters.json',profile);save(folder/'section-input.json',cfg)
    support={}
    def calc(before,where):
        need(before['sha256']==tag,'stale model')
        marks,rec=drawing(before,cfg,profile,terrain,support=support)
        save(where/'survey-support.json',support)
        save(where/'recipe.json',rec)
        with (where/'measures.csv').open('w',encoding='utf-8-sig',newline='')as f:
            w=csv.writer(f);w.writerow(['材料','起点_m','终点_m','母样_mm','实切_mm'])
            for m in rec['details']:w.writerow([m[k]for k in ('label','start','end','original_mm','current_mm')])
        return marks
    if not apply:
        f=folder/'preview';f.mkdir()
        result=calc(load(cfg['native_survey']),f)
        save(f/'commands.json',result)
        return dict(status='PLAN_ONLY',members=len(result),survey_support=support_summary(support))
    gh.ROOT=ROOT/'native';module=load(gh.ROOT/'build.json')
    need(sha(gh.ROOT/'GridNative.dll')==module['sha']and sha(ROOT/'SectionNative.cs')==module['sources']['SectionNative.cs'] and sha(grid/'GridNative.cs')==module['sources']['GridNative.cs'],'rebuild the local section module')
    opts=dict(sc,replace=cfg['style']['membership'],layer=cfg['style']['layer'])
    deps=Path(cfg['references'])
    saved=gh.run_stage(src,folder/'build','设计断面',plan=calc,existing=opts,references=gh.Dependencies(src,tag,deps))
    links=folder/'refs.json';save(links,dict(load(deps),source_sha256=sha(saved)))
    gh.run_stage(saved,folder/'reopen','设计断面复核',plot=True,existing=sc,references=gh.Dependencies(saved,sha(saved),links))
    result=verify(folder,cfg,profile,terrain)
    save(folder/'verified.json',result)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--job',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--parameters',type=Path,help='Manual overrides JSON file, separate from the template')
    group=p.add_mutually_exclusive_group()
    group.add_argument('--apply',action='store_true',help='Write, reopen and print the bound drawing copy')
    group.add_argument('--check',action='store_true',help='Re-evaluate a saved run without starting CAD')
    a=p.parse_args()
    result=execute(a.job,a.out.resolve(),a.parameters,a.apply,a.check)
    print(json.dumps({k:v for k,v in result.items() if k not in ['roles','dimensions','inputs']},ensure_ascii=False))
if __name__=='__main__':main()
