"""Plan, apply to an isolated copy, then re-open. The sheet job carries every site hint."""
from pathlib import Path
import json,sys,argparse
import layout_policy as lp
import numpy as np
from shapely.geometry import LineString
from layout_policy import need,js,digest
ROOT=Path(__file__).resolve().parent
def write(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')

def detect_paper_straights(survey,links):
    """Report only real endpoint matches, including paper marks omitted from model inventory."""
    hits=[]
    for mark in links['straights']:
        if mark['model']:continue
        roots=[]
        ob=mark['obj'];g=np.array(ob['g'])[:,:2]
        for sheet,v in zip(survey['plots'],survey['view'],strict=True):
            if mark['layout']!=sheet['layout'] or not v['On'] or v['PerspectiveOn']:continue
            if np.any(np.abs(g[:2]-v['paper'][:2])>np.array([v['Width'],v['Height']])*.5+.0001):continue
            proj,_=lp.transform(v,sheet['window'])
            for e in survey['model']:
                for i,(s,t) in enumerate(zip(e['v'],e['v'][1:])):
                    if abs(s['b'])>1.e-10:continue
                    w=np.array([s['p'][:2],t['p'][:2]])
                    if abs(np.linalg.norm(w[1]-w[0])*1000-ob['measure'])>.001:continue
                    pp=proj(w)*[1,-1]+[sheet['window'][0],sheet['window'][3]]
                    if min(np.linalg.norm(g[:2]-pp),np.linalg.norm(g[:2]-pp[::-1]))>.0001:continue
                    peers=[]
                    for page,window in zip(survey['plots'],survey['view'],strict=True):
                        if not window['On'] or abs(window['CustomScale']-v['CustomScale'])>1e-8 or abs(window['TwistAngle']-v['TwistAngle'])>1e-8:continue
                        paper,_=lp.transform(window,page['window'])
                        coords=paper(w)*[1,-1]+[page['window'][0],page['window'][3]]
                        if np.all(np.abs(coords-window['paper'][:2])<=np.array([window['Width'],window['Height']])*.5):
                            peers.append(page['code'])
                    roots.append(dict(sheet=sheet['code'],axis=e['h'],segment=i,axis_layer=e['Layer'],peers=peers))
        if roots:
            drift=float((g[4]-g[2:4].mean(axis=0))@lp.unit(g[1]-g[0]))
            hits.append(dict(h=ob['h'],matches=roots,measured=ob['measure'],guide_mm=float(np.linalg.norm(g[2]-g[0])),
                             along_mm=abs(drift),action='review' if len(roots)!=1 or mark['DimensionText'] else 'check_shared_model'))
    return hits

def options(job,S0):
    if 'isolated_angles' not in job:
        job=dict(job,coordinate_layout=job.get("coordinate_layout",[]))
    need(S0['sha256']==job['version'],'stale survey')
    sheets=job['peers']
    need(len(sheets)==len(set(sheets))>0 and set(sheets)==set(job['proof_files']),'missing peer sheets')
    for s in job['proof_files'].values():need(digest(s['path'])==s['digest'],'stale reference plot')
    if 'isolated_angles' in job:
        from isolated_angle_layout import plan_only
        return plan_only(job,S0)
    index={p['code']:(p,v) for p,v in zip(S0['plots'],S0['view'],strict=True)}
    sel,frames=zip(*(index[k] for k in sheets))
    pro,_=lp.transform(frames[0],sel[0]['window'])
    WQ={r['h']:r for r in S0['annotations']}
    items=dict(WQ);moves=[]
    planned_angles=list(job.get('angle_runs',[]))
    planned_flips=list(job.get('radius_side',[]))
    planned_stations=list(job.get('radius_station',[]))
    shared=[];coverage=[]
    for case in job.get('plaza_returns',[]):
        from joint_arc_coverage import qualify,layout_groups
        p,v=index[case['sheet']]
        need(case['sheet'] in sheets,'missing plaza view')
        center=(np.asarray(v['paper'][:2])-[p['window'][0],p['window'][3]])*[1,-1]
        frame=np.array([v['Width'],v['Height']])*.5
        project,_=lp.transform(v,p['window'])
        def covers(pt):return np.all(abs(project(pt)-center)<=frame+.00001)
        inventory=js(job['display_inventory'])
        edits,proof=qualify(case,S0,covers,v,case['sheet'],inventory)
        for q in edits:
            need(q['h'] in items,'shared group repeated')
            items.pop(q['h'])
        coverage.extend(proof);shared.extend(edits)
        ar,fl,st=layout_groups(case,S0,v,proof)
        planned_angles.extend(ar);planned_flips.extend(fl);planned_stations.extend(st)
    for t in planned_stations:
        items[t['h']],op=lp.radius_station(items[t['h']],items[t['arc']],t['step_mm'],frames[0]['CustomScale']);moves.append(op)
    tails=[]
    for nr in job.get('radius_ink',[]):
        from joint_arc_coverage import fit_ends
        page=nr['sheet']
        pos,results=fit_ends(nr,S0,items,index[page][1],index[page][0],job['proof_files'][page]['path'])
        moves.extend(pos);tails.extend(results)
    angles,notes=lp.local_band(WQ,planned_angles,frames[0],pro)
    flips=[]
    for flip in planned_flips:
        from copy import deepcopy
        obj=deepcopy(items[flip['h']]);parent=items[flip['angle']]
        c,r,u,_,_=lp.calc_angle(parent)
        g=np.array(obj['g'])[:,:2];point=g[2]
        need(obj.get('tradius') and np.linalg.norm(g[0]-c)<1.e-5 and abs(np.linalg.norm(point-c)-r)<1e-5,'mismatched radius')
        _,check=lp.radius_station(obj,parent,0,frames[0]['CustomScale'])
        guide=next(t for t in angles if t['h']==flip['angle'])
        side=1 if guide['offset']>0 else -1
        direction=lp.unit(point-c)*side
        need(float(direction@lp.unit(g[1]-point))<-.9999,'radius already on target side')
        length=np.linalg.norm(g[1]-point)
        end=point+direction*length
        normal=1 if (pro(point+direction)[0]-pro(point)[0])>=0 else -1
        flips.append(dict(kind='flip_radius',h=obj['h'],layer=obj['Layer'],before=deepcopy(obj['g']),value=r,tail=end.tolist(),normal=normal))
        obj['g'][1]=[*end.tolist(),0.]
        for t in obj['tt']:
            bb=np.array(t['b']).reshape(2,2)
            # Reverse the rod, keeping the lettering upright on the readable side.
            delta=direction*(2*abs(float((bb.mean(axis=0)-point)@direction)))
            t['b']=(bb+delta).ravel().tolist()
        items[obj['h']]=obj
    ctl=[dict(t,banks=t.get('banks') or job['banks'])for t in job.get('river_controls',[])]
    br=[q for p,s in zip(sel,frames)for q in lp.spare_leaders(job['proof_files'][p['code']]['path'],WQ,s,p['window'])]
    lines=lp.physical_edges(S0['model'],job['physical_layers'])
    rnew,rs=lp.river_notes(job.get('river_entries',{}),ctl,{k:lp.river_obstacles(items,job,v) for k,v in zip(sheets,frames)})
    clear=[]
    for p,s in zip(sel,frames):
        inv=lp.transform(s,p['window'])[1];x0,y0,x1,y1=p['window']
        for n in job.get('north',[]):
            c,t=n['g'][0][:2],n['g'][1][:2]
            if x0<c[0]<x1 and y0<c[1]<y1:
                center=pro(inv([c[0]-x0,y1-c[1]]))
                clear.append(lp.Point(center).buffer(np.linalg.norm(np.subtract(c,t))+2.75))
    for t in rnew:
        m=t['symbol']
        if m['code'] in sheets:
            u=lp.unit(np.subtract(m['head'],m['at']))
            clear.append(LineString(pro([np.asarray(m['at'])-u*2.25*m['height']/m['fingerprint'][6],m['head']])).buffer(m['height']))
    reloc,cs=lp.route_coords(items,frames,sel,job['coordinate_layout'],angles,clear,lines,br)
    border=[]
    for layer,aci in job.get('boundary_style',{}).items():
        ids=sorted(q['h']for q in S0['model']if q['Layer']==layer)
        need(layer in job['physical_layers'] and ids and type(aci)==int and 0<aci<256,'invalid physical layer')
        border.append(dict(kind='plaza',h='role:'+layer,layer=layer,handles=ids,color=aci))
    adopted=[];measurements=[]
    if job.get('paper_linear'):
        links=js(Path(job['survey']).with_name('links.json'))
        found=detect_paper_straights(S0,links)
        external=clear+[LineString(pro(g)) for g in br]
        for q in job['paper_linear']:
            op,rec=lp.linear_from_paper(q,S0,links,frames,sel,job['physical_layers'],external)
            match=next((z for z in found if z['h']==op['h']),None)
            need(match and match['action']=='check_shared_model' and set(match['matches'][0]['peers'])==set(sheets),'include all peer plots and resolve duplicate sources')
            adopted.append(op);measurements.append(rec)
    commands=[*shared,*flips,*border,*angles,*moves,*reloc,*rnew,*adopted]
    need(commands and len(set(q['h']for q in commands))==len(commands),'empty or duplicate operation')
    return commands,dict(radius_ends=tails,shared_arcs=coverage,linear=measurements,notes=notes,rivers=rs,coords=cs,existing_paper_leaders=len(br))

def verify(before,after,cmd,links1,links2):
    need(before['view']==after['view'] and before['model']==after['model'],'view or measured model changed')
    need(links1['north']==links2['north'] and links1['hatch']==links2['hatch'] and not links2['LineWeightDisplay'],'protected display changed')
    a={r['h']:r for r in before['annotations']};b={r['h']:r for r in after['annotations']}
    transfers=[q for q in cmd if q['kind']=='paper_linear']
    retired={q['h']for q in cmd if q['kind']=='shared_arc'}
    need(a.keys()-b.keys()==retired and len(b)-len(a)+len(retired)==len(transfers),'annotation set changed')
    added=set(b)-set(a)
    matched=[]
    if transfers:
        paper={m['obj']['h'] for m in links1['straights'] if not m['model']}
        remaining={m['obj']['h'] for m in links2['straights'] if not m['model']}
        need(paper-remaining=={q['h'] for q in transfers} and remaining<=paper,'paper removal')
        for t in transfers:
            keys=[k for k in added if b[k].get('linear') and np.allclose(np.asarray(b[k]['g'])[:2,:2],[t['a'],t['b']],atol=1e-6,rtol=0)]
            need(len(keys)==1,'not a unique model replacement')
            key=keys[0];added.remove(key)
            r=b[key];d=r['linear'];pt=np.array(r['g'])[:,:2]
            need(abs(d['Measurement']-t['value'])<1e-4 and r['Layer']==t['layer'] and r['Visible'] and r['IsPlottable'],'wrong length or layer')
            need(len(r['tt'])==1 and r['tt'][0]['s']==str(round(t['value'])) and abs(r['tt'][0]['height']/t['scale']-t['height'])<.001,'effective glyph mismatch')
            need(np.linalg.norm(pt[4]-t['text'])<1e-5 and np.linalg.norm(pt[2:4].mean(axis=0)-t['guide'])<1e-5,'auto-fit moved label or guide')
            u=lp.unit(pt[1]-pt[0]);mid=pt[:2].mean(axis=0)
            need(abs((pt[4]-mid)@u)<1.e-5,'off centre')
            matched.append(dict(retired=t['h'],model=key,actual_mm=d['Measurement'],offset_mm=float(np.linalg.norm(pt[2]-pt[0])/t['scale']),tangent_mm=float((pt[4]-mid)@u/t['scale'])))

    ids={q['h']for q in cmd}
    for h in a.keys()-ids:need(a[h]==b[h],'unplanned change '+h)
    p1={r['key']:r for r in links1['paper']};p2={r['key']:r for r in links2['paper']}
    need(p1.keys()==p2.keys(),'river inventory')
    for k in p1:
        if k.split('|')[2] not in ids:need(p1[k]==p2[k],'unplanned name edit')
    for q in cmd:
        h=q['h']
        if q['kind']=='shared_arc':
            need(set(q['handles'])<=b.keys(),'support lost')
            continue
        if q['kind']=='paper_linear':continue
        if q['kind']=='plaza':
            rows=[m for m in links2['output'] if m['Layer']==q['layer']]
            need(sorted(m['h']for m in rows)==q['handles'] and all(m['layerACI']==q['color'] and m['ColorIndex']==256 and m['lt']=='Continuous' and m['Linetype']=='ByLayer'for m in rows),'edge display')
        elif q['kind']=='river':
            m=q['symbol'];key='|'.join([m['space'],m['vp'],m['code'],m['reach']])
            p=p2[key]['parts'];attr=p[-1]
            need(attr['text']==m['river'] and attr['style']=='_TCH_DIM' and abs(attr['ht']-m['height'])<1e-5,'river name')
            f=m['fingerprint'];cos=np.cos(f[7]);sin=np.sin(f[7])
            def xy(pt):return (np.asarray(pt)-f[2:4])@np.array([[cos,sin],[-sin,cos]])*f[6]+f[:2]-np.array(f[4:6])*f[6]
            need(np.allclose(p[0],[xy(m['tail']),xy(m['head'])],atol=.002,rtol=0) and np.linalg.norm(attr['center']-xy(m['at']))<.1,'river projection mismatch')
        else:
            old,new=a[h],b[h];g=np.array(new['g'])[:,:2]
            need([t['s'] for t in old['tt']]==[t['s']for t in new['tt']],'text changed '+h)
            if q['kind']=='coordinate':
                need(old['ncoord']==new['ncoord'] and lp.lead_angle(g)>=89.99999 and np.max(abs(g-[old['g'][0][:2],q['knee'],q['tail']]))<1e-5,'leader readback '+h)
            elif q['kind']=='angle':
                _,_,_,offset,normal=lp.calc_angle(new)
                if q.get('isolated'):
                    from road_ink_screen import angular_binding
                    angle=new['angle']; tx,=new['tt']; old_tx,=old['tt']
                    import math
                    cx,cy,X,Y=tx['b']; point=[(cx+X)/2,(cy+Y)/2]
                    binding=angular_binding(angle['first'],angle['last'],angle['center'],angle['arc'],point,tx['height'],label=tx['s'])
                    need(binding['inside'] and tx['s']==old_tx['s'] and
                         abs(tx['height']-old_tx['height'])<1e-6 and
                         abs(math.remainder(tx['Rotation']-old_tx['Rotation'],math.tau))<1e-6 and
                         abs(angle['Measurement']-old['angle']['Measurement'])<1e-7,'isolated angle changed '+h)
                need(all(old['angle'][k]==new['angle'][k] for k in ('first','last','center')) and abs(offset-q['offset'])<.00001 and abs(normal-q['normal'])<.00001,'angle readback '+h)
            elif q['kind']=='flip_radius':
                need(np.linalg.norm(g[1]-q['tail'])<1e-5 and np.linalg.norm(g[[0,2]]-np.asarray(old['g'])[[0,2],:2])<1e-5,'changed radius')
            elif q['kind'] in ('radius','radius_end'):
                if q['kind']=='radius_end':need(np.linalg.norm(g[1]-q['tail'])<1e-5,'free end lost')
                need(np.linalg.norm(g[0]-np.array(old['g'][0])[:2])<1e-5 and np.linalg.norm(g[2]-q['mid'][:2])<1e-5 and abs(np.linalg.norm(g[2]-g[0])-q['value'])<1e-5,'radius readback '+h)
    return dict(retired_shared=sorted(retired),linear=matched,sha256=after['sha256'],unchanged=len(a.keys()-ids),north=len(links2['north']),hatches=len(links2['hatch']),scope='native placement and projection only')

def check_printed(out,commands,spacing=()):
    """Use actual ink from re-opened native drawings, independent of candidate costs."""
    import subprocess
    script=ROOT/'dimension_repair.py'
    survey=out/'reopen/native.json'
    proof=out/'reopen/proof.json'
    ver=digest(out/'write/saved.dwg')
    need(js(survey)['sha256']==js(proof)['sha256']==ver,'wrong print version')
    result=subprocess.run([sys.executable,'-B','-X','utf8',str(script),str(survey),
       '--paper-lines',str(proof),'--dwg-sha',ver],capture_output=True)
    need(result.returncode in (0,2) and result.stdout,'missing print review')
    report=json.loads(result.stdout)
    need(report.get('drawing_sha256')==ver and 'affected_contacts' in report,'incomplete print assessment')
    changed={q['h'] for q in commands if q['kind'] in ('angle','coordinate','radius','flip_radius','radius_end')}
    changed.update(q["new_handle"] for q in js(out/'write/write.json')['rows'] if q.get('kind')=='paper_linear')
    overlaps=[m for m in report['affected_contacts'] if m.get('handle') in changed or m.get('other') in changed]
    gaps=[m for m in report['gaps'] if m.get('handle') in changed]
    missing=changed.intersection(report['missing_complete_view'])
    measured=[]
    if spacing:
        from joint_arc_coverage import printed_spacing
        for case in spacing:
            measured.extend(printed_spacing(js(survey),js(proof),case,report))
        write(out/'radius-spacing.json',measured)
    write(out/'sheet-audit.json',report)
    return dict(target_contacts=overlaps,target_gaps=gaps,missing=sorted(missing),
                whole_sheet=report['status'],visual_acceptance=False,
                spacing_pairs=len(measured),action='replan' if overlaps or gaps or missing or any(not m['ok']for m in measured) else 'inspect_print')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--job',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--apply',action='store_true')
    p.add_argument('--check',action='store_true',help='Recheck an existing copy without writing CAD')
    p.add_argument('--scan',action='store_true',help='read model annotations and paper witnesses in the same host')
    args=p.parse_args();job=js(args.job);out=args.out
    src=Path(job['drawing']);need(digest(src)==job['version'],'drawing changed')
    if args.scan:
        need(not args.apply and not args.check,'scan only')
        sys.path.insert(0,str(ROOT/'grid_runtime'))
        import grid_host as gh
        gh.ROOT=ROOT/'layout_native'
        scan=gh.run_stage(src,out,job['area'],references=gh.Dependencies(src,job['version'],Path(job['references'])))
        write(out/'paper-straights.json',detect_paper_straights(scan,js(out/'links.json')))
        return
    survey=js(job['survey']);cmd,audit=options(job,survey)
    if args.check:
        need(not args.apply and js(out/'plan.json')==cmd,'revision mismatch, not a replay')
        saved=out/'write/saved.dwg'
        need(js(out/'write/write.json')['input']==job['version'],'wrong source')
        new=js(out/'reopen/native.json')
        need(digest(saved)==new['sha256'],'saved drawing changed')
        check=verify(survey,new,cmd,js(out/'write/links.json'),js(out/'reopen/links.json'))
        return finish(out,cmd,check,job)
    out.mkdir(parents=True,exist_ok=False)
    write(out/'plan.json',cmd);write(out/'layout.json',audit)
    if not args.apply:return
    if 'isolated_angles' in job:
        need({q['h'] for q in cmd}==set(job['isolated_angles']),'no complete isolated solution; do not write')
    sys.path.insert(0,str(ROOT/'grid_runtime'))
    import grid_host as gh
    gh.ROOT=ROOT/'layout_native'
    manifest=js(gh.ROOT/'build.json')
    need(digest(gh.ROOT/'GridNative.dll')==manifest['sha'] and digest(gh.ROOT/'LayoutEdits.cs')==manifest['sources']['LayoutEdits.cs'],'rebuild placement module')
    def callback(data,folder):
        need(all(data[k]==survey[k] for k in ['sha256','annotations','model','view','plots']),'survey mismatch')
        if job.get('north'):
            import time
            for _ in range(200):
                if (folder/'links.json').is_file():break
                time.sleep(.05)
            need(js(folder/'links.json')['north']==job['north'],'compass differs')
        return cmd
    saved=gh.run_stage(src,out/'write',job['area'],plan=callback,references=gh.Dependencies(src,job['version'],Path(job['references'])))
    refs=out/'refs.json';write(refs,dict(js(job['references']),source_sha256=digest(saved)))
    new=gh.run_stage(saved,out/'reopen',job['area'],plot=True,references=gh.Dependencies(saved,digest(saved),refs))
    check=verify(survey,new,cmd,js(out/'write/links.json'),js(out/'reopen/links.json'))
    return finish(out,cmd,check,job)
def finish(out,cmd,check,job):
    check['paper']=check_printed(out,cmd,job.get('radius_ink',[]))
    if 'isolated_angles' in job:
        report=js(out/'sheet-audit.json')
        selected=set(job['isolated_angles'])
        blocked=set(report['missing_text_ink'])|{x['handle'] for x in report['text_across_source']}
        blocked.update(x[1] for x in report['pending'])
        blocked.update(report['angular_ends']['open_handles'])
        blocked.update(report['angular_ends']['review_handles'])
        if blocked & selected:check['paper']['action']='replan'
        check['paper']['targeted_read_needed']=sorted(blocked & selected)
    write(out/'verification.json',check);print(json.dumps(check))
    if check['paper']['action']=='replan':raise SystemExit(2)
if __name__=='__main__':main()
