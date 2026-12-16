"""Follow a verified planted or paved hatch to its actual native boundary.
Only explicitly approved span roles are editable. Never suppress a physical curb.
"""
import argparse,sys,hashlib,math,json,re
from collections import defaultdict
from pathlib import Path
import numpy as np
from shapely import Polygon,LineString,points,distance
import viewport_materials as display
import paving_shared_boundary as edge
from paving_trend import scan,smooth

HERE=Path(__file__).resolve().parent
AUX="00-绿化填充辅助边界-不打印"
def read(f):return json.loads(Path(f).read_bytes())
def digest(f):return hashlib.sha256(Path(f).read_bytes()).hexdigest()
def need(ok,reason):
    if not ok:raise ValueError(reason)

def ring(v):
    a=np.array(v,float)[:,:3]
    if math.dist(a[0,:2],a[-1,:2])>1.e-7:a=np.vstack([a,a[0]])
    return edge.chain(a,True)
def area(v):return float(edge.area(ring(v)))
def polygon(v):
    g=Polygon(edge.dense(ring(v),.018,.00001))
    need(g.is_valid and g.area>.001,'invalid connected loop')
    return g

def matched(vertices,target):
    """Find exact finite ordered primitives including bulges. Never match by extent."""
    v=np.array(vertices,float);n=len(target)
    for flip,ref in [(False,target),(True,edge.reversed_chain(target))]:
        for i in np.flatnonzero(np.linalg.norm(v[:,:2]-ref[0,:2],axis=1)<1e-6):
            if i+n>len(v):continue
            s=v[i:i+n]
            if np.max(abs(s[:,:2]-ref[:,:2]))<1e-6 and np.max(abs(s[:-1,2]-ref[:-1,2]))<1e-8:
                yield int(i),flip
def locate(v,target,closed):
    duplicate=closed and math.dist(v[0,:2],v[-1,:2])<1e-7
    u=v[:-1]if duplicate else v
    run=np.vstack([u,u[:len(target)-1]]) if closed else u
    for begin,flip in matched(run,target):
        if begin<len(u):yield begin,flip

def trace_spans(db,owners,parents,green_layers,limit):
    """Partition only approved plaza edges. Shared corners, gaps and real roads are guards."""
    result=[]
    bodies={h:np.array(q['data']['v']) for h,q in db.items()if q['rx']=='AcDbPolyline' and q['data']['Closed']}
    for name in owners:
        need(name in bodies and parents[name],"missing associative paving")
        v=ring(bodies[name]);n=len(v)-1
        def companions(ref):
            low,high=ref[:,:2].min(0),ref[:,:2].max(0)
            return sorted(h for h,b in bodies.items() if h!=name and
                np.all(np.array(db[h]['lo'])<=low+1.e-6) and np.all(np.array(db[h]['hi'])>=high-1.e-6)
                and next(locate(b,ref,True),None)!=None)
        tangent=np.arctan2(*np.diff(v[:,:2],axis=0).T[::-1]);half=2*np.arctan(v[:-1,2])
        active=[]
        for i in range(n):
            links=companions(v[i:i+2])
            use=links if any(db[r]['layer']in green_layers for h in links for r in parents[h]) else []
            if active and active[-1][2]==use and abs(math.remainder(tangent[i]-half[i]-tangent[i-1]-half[i-1],math.tau))<math.radians(2):
                active[-1][1]=i+1
            else:active.append([i,i+1,use])
        for first,end,links in active:
            if links and end-first>=3:
                need(links==companions(v[first:end+1]),'shared edge split across unrelated loops')
                result.append(dict(owner=name,start=first,stop=end,links=[name,*links],max_shift_m=limit))
    return result

def smooth_shared(job,db,ops,output,parents):
    from fit_fewer_tangent_arcs import reduce_run
    estimates={}
    for row in job.get('smooth_spans',[]):
        h=row['owner'];first=row['start'];stop=row['stop'];r=db[h]
        need(h not in job.get('physical',[]) and 0<=first<stop<=len(r['data']['v']),'unapproved edge')
        source=ring(r['data']['v'])[first:stop+1]
        need(len(source)>=4 and len(source)==stop-first+1,'incomplete source')
        az=np.arctan2(*np.diff(source[:,:2],axis=0).T[::-1]);turn=2*np.arctan(source[:-1,2])
        delta=np.diff(az)-turn[1:]-turn[:-1]
        need(all(abs(math.remainder(i,math.tau))<=math.radians(row.get('allowed_breaks_deg',2)) for i in delta),'retain designed corners')
        cand=reduce_run([dict(x=x,y=y,bulge=b)for x,y,b in source],len(source)-1,tolerance=row['max_shift_m'],free_paving=True)
        patch=np.array([[q['x'],q['y'],q['bulge']]for q in cand['vertices']])
        az=np.arctan2(*np.diff(patch[:,:2],axis=0).T[::-1]);turn=2*np.arctan(patch[:-1,2])
        need(all(abs(math.remainder(i,math.tau))<1.e-6 for i in np.diff(az)-turn[1:]-turn[:-1]),'new tangent break')
        drawn=LineString(edge.dense(patch,.02,.000002));previous=LineString(edge.dense(source,.02,.000002))
        shift=drawn.hausdorff_distance(previous)
        need(shift<=row['max_shift_m'] and drawn.is_simple and len(patch)<len(source),'insufficient improvement')
        hits={}
        for name,q in db.items():
            if q['rx']!='AcDbPolyline':continue
            before=ops.get(name,{}).get('after',q['data']['v']);v=np.asarray(before);matches=list(locate(v,source,q['data']['Closed']))
            if not matches:continue
            need(len(matches)==1 and name in row['links'] and name not in job.get('physical',[]) and q['data']['Closed'],'unapproved match '+name)
            i,flip=matches[0];hits[name]=True
            closed=math.dist(v[0,:2],v[-1,:2])<1.e-7
            u=v[:-1]if closed else v
            if i+len(source)>len(u):
                u=np.roll(u,-i,axis=0);i=0
            need(np.max(abs(u[i:i+len(source)-1,3:]))<1e-8,'preserve widths')
            sub=edge.reversed_chain(patch) if flip else patch
            nxt=np.vstack([u[:i],np.c_[sub[:-1],np.zeros((len(sub)-1,2))],u[i+len(source)-1:]])
            if closed:nxt=np.vstack([nxt,[*nxt[0,:2],0.,0.,0.]])
            polygon(nxt);total=area(nxt)
            ops[name]=dict(h=name,layer=q['layer'],action='shared_helper' if name in output['helpers']else 'shared',before=q['data']['v'],after=nxt.tolist(),area=total,links=parents[name])
            for f in parents[name]:
                item=db[f];data=item['data']
                need(data['assoc']and data['links']==[name]and len(data['loops'])==1,'do not replace island')
                ops[f]=dict(h=f,layer=item['layer'],action='fill',area=total,links=[name],pattern=data['pattern'])
                estimates[f]=dict(before=item['area'],after=total)
        need(set(hits)==set(row['links']),'missing companion '+h)
        output.setdefault('spans',[]).append(dict(owner=h,start=first,old=len(source)-1,new=len(patch)-1,max_shift_m=shift))
    if estimates:
        output.setdefault('areas',{}).update(estimates)
        need(abs(sum(t['before']-t['after']for t in output['areas'].values()))<.0001,'shared material total changed')
        for row in job['smooth_spans']:
            linked=[polygon(ops[x]['after'])for x in row['links']if parents[x]]
            need(len(linked)==2 and linked[0].intersection(linked[1]).area<.0001,'overlapping materials')

def physical_style(job,raw,db,layers):
    name=job.get('road_layer','01-园建')
    names=[name,*job.get('plaza_edge_layers',['01-广场'])]
    grouped={}
    for layer in dict.fromkeys(names):
        members=raw.get('members',{}).get(layer,[])
        if not members or layer not in layers:continue
        need(all(k in db and db[k]['rx']=='AcDbPolyline' and db[k]['layer']==layer for k in members),
             'mixed road layer: isolate actual boundaries first')
        grouped[layer]=sorted(members)
    if not grouped:return {}
    aci=job.get('road_aci',30)
    need(type(aci)==int and 1<=aci<=255,'invalid road ACI')
    op=dict(roadLayer=next(iter(grouped)),roadColor=aci,roadEdges=sorted(h for ids in grouped.values() for h in ids))
    if len(grouped)>1:op['boundaryGroups']=grouped
    return op

def check_road_style(draw,after,src,db):
    need(after.get('lwdisplay')==0,'reopened DWG must have LWDISPLAY off')
    road=set(draw.get('roadEdges',[]))
    groups=draw.get('boundaryGroups') or {draw.get('roadLayer'):road}
    owners={h:name for name,handles in groups.items() for h in handles}
    need(set(owners)==road and sum(map(len,groups.values()))==len(road),'ambiguous boundary groups')
    for h in road:
        q=db[h];old=src[h]
        need(q['layer']==owners[h]==old['layer'] and q['layerColor']==draw['roadColor']
             and q['ColorIndex']==256 and q['lt'].lower()=='bylayer' and q['layerLt'].lower()=='continuous',
             'effective road style mismatch '+h)
        need(q['lw']==old['lw'] and q['layerLw']==old['layerLw'],'unexpected lineweight change '+h)
        if not any(any(abs(v)>1e-9 for v in row[3:])for row in old['data']['v']):
            need(not any(any(abs(v)>1e-9 for v in row[3:])for row in q['data']['v']),'introduced test width '+h)
    if road:
        need(set(after['order'][-len(road):])==road,'overlying boundary hides physical road')
        for vp in after['viewLayers']:
            for rule in vp.get('overrides',[]):
                if rule['Name'] in groups:
                    need(rule['color'] in (-1,draw['roadColor']) and not rule['lt'] and rule['weight']==-99,
                         'inspect road viewport override '+vp['h'])
    return road

def check_print(job,pdf):
    expected=job.get('print_baseline',{})
    pages=pdf['pages']
    if expected:need(set(expected)=={p['code']for p in pages},'different print scope')
    for p in pages:
        if p['code'] in expected:
            need(all(p.get(k)==value for k,value in expected[p['code']].items()),'print setup changed '+p['code'])
        if job.get('ctb'):
            need(p.get('useStyles')==True and p.get('ctb','').casefold()==job['ctb'].casefold(),'project plot style missing')
        need(p.get('useStyles')!=False,'plot style disabled')

def prepare(job,raw):
    need(raw['status']=='READ' and raw['sha256']==job['sha256'] and not raw['errors'],'require complete same-version readback')
    rows=raw['rows'];db={x['h']:x for x in rows}
    need(len(rows)==len(db),'duplicate handles')
    ops={};parents=defaultdict(list);greens=set(job['green_layers']);boundary=set(job['helper_layers'])
    touched=set();protected=set(job.get('physical',[]));approved=set(job.get('shared',[]))
    for h,z in db.items():
        if z['rx']!='AcDbHatch' or not z['data']['assoc']:continue
        for q in z['data']['links']:parents[q].append(h)
    helpers=[]
    for h,refs in parents.items():
        if not any(db[q]['layer'] in greens and db[q]['IsPlottable']for q in refs):continue
        need(h in db,'missing hatch owner '+h)
        ob=db[h]
        if h in protected:continue
        if ob['layer']==AUX and not ob['IsPlottable'] and ob['IsOff']:
            helpers.append(h);continue
        need(ob['layer'] in boundary and ob['rx']=='AcDbPolyline' and ob['data']['Closed'] and all(db[q]['layer']in greens for q in refs),'confirm material vs helper role '+h)
        ops[h]=dict(h=h,layer=ob['layer'],action='helper',before=ob['data']['v'],links=refs)
        helpers.append(h)
    if job.get('auto_plazas'):
        need(not job.get('smooth_spans'),'duplicate span source')
        job=dict(job,smooth_spans=trace_spans(db,job['auto_plazas'],parents,greens,job['fair_tolerance_m']))
    output=dict(helpers=helpers,protected=sorted(protected))
    if 'edge' in job:
        import cv2
        cfg=job['edge'];base=db[cfg['owner']]
        need(cfg['owner']in approved and not approved.intersection(protected),'unapproved span')
        seq=np.array(base['data']['v'],float)[cfg['start']:cfg['stop']+1,:3]
        need(len(seq)>2 and cfg['start']>=0 and cfg['stop']<len(base['data']['v']),'bad finite span')
        matches={}
        for h,z in db.items():
            if z['rx']!='AcDbPolyline':continue
            items=list(matched(z['data']['v'],seq))
            if items:
                need(len(items)==1,'ambiguous coincident segment '+h)
                matches[h]=items[0]
        need(set(matches)==approved,'unresolved common edge '+str(sorted(set(matches)^approved)))
        plate=cfg['plate'];ref=db[plate['handle']]['data']
        need(digest(plate['file'])==plate['sha256'] and all(np.allclose(plate[n],ref[n][:2],atol=1e-8,rtol=0)for n in ('origin','u','v')),'registered plate mismatch')
        src=cv2.imdecode(np.fromfile(plate['file'],np.uint8),cv2.IMREAD_COLOR)
        need(src is not None,'cannot open plate')
        guide=scan(src,plate,seq)
        fit=smooth(seq,guide,cfg['budget_m'])
        patch=np.asarray(fit['vertices'])
        before=LineString(edge.dense(seq,.01,.000005));after=LineString(edge.dense(patch,.01,.000005))
        peak=before.hausdorff_distance(after)
        need(peak<=cfg['max_shift_m'],'outside approved local band')
        fit.update(max_move_m=float(peak),samples=len(guide),guide=guide.tolist())
        output['fit']=fit
        for h,(i,flip) in matches.items():
            z=db[h];original=z['data']['v'];v=np.array(original,float)
            need(z['data']['Closed'] and np.max(abs(v[i:i+len(seq)-1,3:]))<1.e-8,'keep widths or open edges')
            repl=edge.reversed_chain(patch) if flip else patch
            a=np.vstack([v[:i],np.c_[repl[:-1],np.zeros((len(repl)-1,2))],v[i+len(seq)-1:]])
            need(abs(area(original)-z['area'])<.00005,'source area mismatch')
            polygon(a);total=area(a)
            ops[h]=dict(h=h,layer=z['layer'],action='shared_helper'if h in helpers else 'shared',before=original,after=a.tolist(),area=total,links=parents[h])
            for link in parents[h]:
                hrow=db[link];data=hrow['data']
                need(data['assoc']and data['links']==[h]and len(data['loops'])==1,'complex island, keep original')
                need(abs(hrow['area']-z['area'])<.00005,'original hatch mismatch')
                ops[link]=dict(h=link,layer=hrow['layer'],action='fill',area=total,links=[h],pattern=data['pattern'])
                touched.add(link)
        need(touched==set(job['fills']),'missing dependent material')
        ds={h:ops[h]['area']-db[h]['area']for h in touched}
        if len(ds)==2:
            need(abs(sum(ds.values()))<.00005,'area not conserved')
            hosts=[ops[h]['links'][0]for h in sorted(touched)]
            for q in ('before','after'):
                p1,p2=[polygon(ops[h][q])for h in hosts]
                need(p1.intersection(p2).area<.0001,'overlapping fills')
        output['areas']={h:dict(before=db[h]['area'],after=ops[h]['area']) for h in touched}
        smooth_shared(job,db,ops,output,parents)
        output['names']={}
        for plant in job.get('areas',[]):
            src=plant['ring'];key=plant['label']
            need(src in ops and 'after'in ops[src]and db[key]['rx']=='TDbSymbMultiLeader','missing planting relation')
            s=db[key]['data'];expected=plant['plant']+' '+str(int(math.floor(db[src]['area']+.5)))+'m^U2^U'
            need(s['up']==expected and not s['down'],'preserve native plant name, unit and order')
            desired=plant['plant']+' '+str(int(math.floor(ops[src]['area']+.5)))+'m^U2^U'
            if desired!=expected:ops[key]=dict(h=key,layer=db[key]['layer'],action='area',expected=expected,up=desired)
            output['names'][key]=desired
    layers=set(job['hardscape_layers'])
    hard=[q['h']for q in rows if q['IsPlottable']and q['layer']in layers and q['rx']=='AcDbPolyline' and q['h']not in helpers]
    fills=[q['h']for q in rows if q['IsPlottable']and q['layer'] in greens|set(job.get('paving_layers',[])) and q['rx']=='AcDbHatch']
    need(hard and fills and not set(hard).intersection(helpers),'no confirmed display roles')
    if raw.get('members'):
        hard=[s for name in sorted(layers)for s in raw['members'].get(name,[])]
        need(not set(hard).intersection(helpers+fills),'mixed helpers or hatch and physical layers')
    op=dict(topLayers=sorted(layers),h='drawing-order',action='display',links=helpers,hardscape=hard,fills=fills)
    if job.get('views'):
        need({v['code'] for v in job['views']}==set(job['sheets']),'unregistered or unassigned sheet')
        paper={v['h']:v['frozen']for v in raw['viewLayers']}
        layers_paved=set(job.get('paving_layers',[]))&{db[h]['layer']for h in fills}
        output['view_edits']=display.requirements(job['views'],layers_paved,paper)
        output['applies']=display.views_for_paving(job['views'])
        op.update(planViews=sorted({x['viewport']for x in output['view_edits']}),paving=sorted({x['layer'] for x in output['view_edits']}))
        need(all(z['rx']=='AcDbHatch' and z['Visible'] and z['IsPlottable'] and not z['IsOff'] and not z['IsFrozen'] for z in rows if z['layer']in op['paving']),'mixed or unavailable paving layer')
    op.update(physical_style(job,raw,db,layers))
    output.update(sha256=raw['sha256'],updates=[*ops.values(),op])
    return output

def verify(job,before,after):
    plan=prepare(job,before)
    need(not after['errors']and after['status']=='READ','bad readback')
    db={q['h']:q for q in after['rows']};src={q['h']:q for q in before['rows']}
    need(db.keys()==src.keys()and len(db)==len(after['rows']),'object set changed')
    ops={m['h']:m for m in plan['updates']}
    roads=check_road_style(ops['drawing-order'],after,src,db)
    for h in set(src)-set(ops):
        expected=src[h]
        if h in roads:
            expected=dict(expected,ColorIndex=256,layerColor=ops['drawing-order']['roadColor'],lt=db[h]['lt'],layerLt=db[h]['layerLt'])
        need(expected==db[h],'unplanned change '+h)
    diffs={}
    for h,m in ops.items():
        if m['action']=='display':continue
        q=db[h];old=src[h]
        need(q['rx']==old['rx'] and q['Visible']==old['Visible'] and (h in roads or q['ColorIndex']==old['ColorIndex']),'visibility or role changed '+h)
        if h not in plan['helpers']:
            need(q['layer']==old['layer'] and q['IsPlottable']==old['IsPlottable'] and q['IsOff']==old['IsOff'],'changed printed layer '+h)
        if m['action']=='fill':
            data=q['data'];stamp=old['data']
            need(all(data[k]==stamp[k]for k in ('pattern','scale','origin','angle','assoc','links')) and len(data['loops'])==1,'wrong linked fill '+h)
            boundary=db[data['links'][0]]['data']['v']
            d=polygon(boundary).symmetric_difference(polygon(data['loops'][0]['v'])).area
            need(d<1e-4 and abs(q['area']-m['area'])<1e-4,'unfilled, overlapping or stale '+h)
            diffs[h]=d
        if m['action']in ('shared','shared_helper','helper'):
            need(q['data']['Closed'] and np.allclose(q['data']['v'],m.get('after',m['before']),rtol=0,atol=1e-7),'mismatched finite edge '+h)
        if m['action']=='area':need(q['data']['up']==m['up'],'stale displayed area')
    draw=ops['drawing-order'];idx={h:i for i,h in enumerate(after['order'])}
    for h in draw['links']:
        need(not db[h]['IsPlottable']and db[h]['IsOff']and db[h]['layer']==AUX,'visible auxiliary boundary '+h)
    for h in draw['fills']:
        need(db[h]['IsPlottable']==src[h]['IsPlottable']and db[h]['IsOff']==src[h]['IsOff']and db[h]['data']['links']==src[h]['data']['links'],'missing hatch or lost link')
    low=max((idx[h]for h in draw['links']),default=-1)
    bottom=min(idx[h]for h in draw['fills']);high=max(idx[h]for h in draw['fills']);top=min(idx[h]for h in draw['hardscape'])
    need(low<bottom and high<top,'helpers / hatches / hardscape overlap in display order')
    need((after['sortents']&96)==96,'regenerate or plot ignores draw order')
    need(set(after['order'][-len(draw['hardscape']):])==set(draw['hardscape']),'not all hardscape was raised')
    if job.get('views'):
        vp0={z['h']:z for z in before['viewLayers']};vp1={z['h']:z for z in after['viewLayers']}
        need(vp0.keys()==vp1.keys() and set(draw['planViews'])<=vp0.keys(),'invalid viewport list')
        for handle,v in vp0.items():
            allowed=draw['paving'] if handle in draw['planViews']else []
            need(dict(v,frozen=[x for x in v['frozen']if x not in allowed])==vp1[handle],'changed viewport or missing paving '+handle)
    moved=set(draw['links']+draw['hardscape'])
    need([h for h in before['order']if h not in moved]==[h for h in after['order']if h not in moved],'unrelated order changed')
    return dict(status='VERIFIED_NATIVE',road_edges=len(roads),lwdisplay=after['lwdisplay'],sha=after['sha256'],plotted_helpers=0,helpers=len(draw['links']),fills=len(draw['fills']),hardscape=len(draw['hardscape']),order=[low,bottom,high,top],hatch_difference_m2=diffs,protected=plan['protected'],spans=plan.get('spans',[]),affected_views=draw.get('planViews',[]),display_checked=plan.get('applies',[]),areas=plan.get('areas',{}),fit={k:v for k,v in plan.get('fit',{}).items()if k!='guide'})
def main(args):
    parser=argparse.ArgumentParser(description='Use real associative hatches. Plan or verify offline, or write a private CAD trial.')
    parser.add_argument('action',choices=('plan','trial','verify'))
    for q in ('job','out'):parser.add_argument('--'+q,type=Path,required=True)
    for q in ('source','reopen','saved','proof'):parser.add_argument('--'+q,type=Path)
    a=parser.parse_args(args);job=read(a.job);src=Path(job['drawing'])
    need(digest(src)==job['sha256'],'stale input')
    need(not a.out.exists(),'new output required')
    if a.action=='trial':
        runtime=HERE.parents[1]/'cad-dimension-annotation/scripts/grid_runtime'
        if not runtime.exists():runtime=Path.home()/'.codex/skills/cad-dimension-annotation/scripts/grid_runtime'
        sys.path.insert(0,str(runtime))
        import grid_host as gh
        gh.ROOT=HERE/'pavinghost'
        need(digest(gh.ROOT/'GridNative.dll')==read(gh.ROOT/'build.json')['sha'],'unregistered native module')
        a.out.mkdir(parents=True)
        def callback(data,path):
            result=prepare(job,data);gh.write(path/'paving-plan.json',result);return result['updates']
        cfg=dict(boxes=job['boxes'],sheets=[])
        dwg=gh.run_stage(src,a.out/'write','关联铺装',plan=callback,existing=cfg,references=gh.Dependencies(src,job['sha256'],Path(job['refs'])))
        rf=a.out/'refs.json';gh.write(rf,dict(read(job['refs']),source_sha256=digest(dwg)))
        cfg['sheets']=sorted(job['sheets'])
        gh.run_stage(dwg,a.out/'reopen','关联铺装',existing=cfg,plot=True,references=gh.Dependencies(dwg,digest(dwg),rf))
        a.source=a.out/'write/native.json';a.saved=dwg;a.reopen=a.out/'reopen/native.json';a.proof=a.out/'reopen/proof.json'
        a.out=a.out/'verified.json'
    if not a.source:parser.error('--source required')
    original=read(a.source)
    if a.action=='plan':out=prepare(job,original)
    else:
        if not(a.saved and a.reopen and a.proof):parser.error('--saved, --reopen and --proof required')
        now=read(a.reopen);pdf=read(a.proof)
        need(digest(a.saved)==pdf['sha256']==now['sha256'],'wrong DWG or printed set')
        need([q['code']for q in pdf['pages']]==sorted(job['sheets']) and all(Path(q['file']).is_file()and Path(q['file']).stat().st_size==q['bytes']>0 for q in pdf['pages']),'print proof incomplete')
        check_print(job,pdf)
        out=verify(job,original,now);out['pages']=len(pdf['pages']);out['ctbs']=sorted({x.get('ctb','') for x in pdf['pages']})
        for folder in [a.source.parent,a.reopen.parent]:
            stamp=read(folder/'host.json')['result']
            need(stamp['exit_code']==0 and stamp['exited'] and not stamp['timed_out'] and not stamp['private_cad_observed_foreground'],'check native host')
    a.out.write_text(json.dumps(out,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf8')
    print(out.get('status','PLANNED'),str(a.out))
    return 0
