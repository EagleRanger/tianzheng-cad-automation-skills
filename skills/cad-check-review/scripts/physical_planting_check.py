"""Physical planting marks and cross-sheet audit. All coordinates are in the native drawing."""
from collections import Counter
import hashlib,json,math,os,subprocess,shutil
from pathlib import Path
import numpy as np
import shapely as sh
from paving_links import digest,filedata

READER=Path(__file__).with_name('read_planting_reference.ps1')
def library():
    return Path(os.getenv('CAD_ACADSHARP_DLL') or Path(os.getenv('TEMP',''))/'cad-section-read-acadsharp-3.6.51/pkg/lib/net8.0/ACadSharp.dll')
def acquire(plan,handles,code):
    existing=plan.get('planting_reference')
    if existing:
        if digest(existing['path'])!=existing['sha256']:raise ValueError('原生树块实测文件不符')
        result=filedata(existing['path'])
    else:
        if not library().is_file() or not shutil.which('pwsh'):raise ValueError('缺 ACadSharp 或 pwsh；须补本版图例实测')
        cmd=['pwsh','-NoProfile','-NonInteractive','-File',str(READER),str(plan['dwg']),str(library()),plan['dwg_sha256']]
        try:
            proc=subprocess.run(cmd,input=json.dumps(dict(code=code,handles=sorted(handles))).encode(),capture_output=True,timeout=80)
        except subprocess.TimeoutExpired as e:raise ValueError('原生树块实测超时')from e
        if proc.returncode:raise ValueError('实读树块失败 '+proc.stderr.decode('utf-8','replace')[-155:])
        result=json.loads(proc.stdout)
    if result['sha'].lower()!=plan['dwg_sha256'] or len(result['trees'])!=len(handles) or {x['h']for x in result['trees']}!=set(handles):
        raise ValueError('树块范围或保存版本不符')
    return result

def world(tree,definition,ref):
    if definition['name']!=ref['name'] or not np.allclose(tree['normal'],[0,0,1]) or not tree['visible']:
        raise ValueError('图例或变换不适用')
    if ref.get('circle'):
        matches=[c for c in definition['circles']if c['h']==ref['circle']]
        if len(matches)!=1 or not math.isclose(matches[0]['r'],ref['radius'],abs_tol=.000001):
            raise ValueError('冠圆母样不符')
        local=matches[0]['center']
        if math.dist(local,ref['center'])>1.e-6:raise ValueError('冠圆局部心已变化')
    else:
        if not ref.get('basis'):raise ValueError('树心母样未核')
        local=ref['center']
    c,s=math.cos(tree['theta']),math.sin(tree['theta'])
    return np.asarray(tree['point'])+np.array([[c,-s],[s,c]])@((np.array(local)-definition['origin'])*tree['scale'])

def text_rect(p,angle,w,h):
    c,s=math.cos(angle),math.sin(angle)
    return sh.Polygon(np.array([[-w,-h],[w,-h],[w,h],[-w,h]])*.5@np.array([[c,s],[-s,c]])+p)

def examine(plan,data,native,scan,make_shape,links):
    opt=plan['planting_controls']
    blocks={x['h']:x for x in filedata(plan['planting']['path'])['blocks']}
    src=acquire(plan,blocks,opt['code'])
    rows=native['rows'];layers={o['Name'] for o in scan['layers']if o['IsPlottable']and not o['IsOff']and not o['IsFrozen']}
    cameras={q['h']:q['camera'] for q in scan['rows'] if q.get('camera')}
    def views(family):
        return [(code,cameras[v['handle']],sh.Polygon(v['outline']))for code,page in data['pages'].items()
                if page['family']==family and not page.get('separate_source') for v in page['viewports']]
    plant=views('plant')
    targets=[o for o in rows if o['type']=='PL' and o['Visible'] and o['Layer']in layers and
             any(o['Layer'].startswith(k) for k in opt['chain_prefixes'])]
    points=[(r['h'],i,v['p'][:2],r['Layer'])for r in targets for i,v in enumerate(r['vertices'])]
    if blocks and not points:raise ValueError('未读取树组串线')
    xy=np.array([a[2]for a in points])
    tree_rows=[];bad=[];unknown=[];owners={}
    for item in src['trees']:
        h=item['h'];record=blocks[h];idx=item['block'];ref=opt['definitions'].get(idx)
        if (not ref or idx!=record.get('bh') or record['block']!=ref['name'] or
                math.dist(item['point'],[record['x'],record['y']])>1.e-6):
            unknown.append(h);continue
        try:center=world(item,src['definitions'][idx],ref)
        except (KeyError,ValueError,TypeError):unknown.append(h);continue
        distance=np.linalg.norm(xy-center,axis=1)
        i=next((i for i in np.argsort(distance) if any(cam['CustomScale']>0 and
               record['layer']not in cam['frozen'] and points[i][3] not in cam['frozen'] and
               frame.covers(sh.Point(center)) and frame.covers(sh.Point(points[i][2])) for _,cam,frame in plant)),None)
        if i is None:unknown.append(h);continue
        i=int(i);edge,index,end,_=points[i]
        line=dict(h=h,block=idx,actual_center=center.tolist(),insert=item['point'],chain=edge,vertex=index,end=end,delta_m=float(distance[i]))
        tree_rows.append(line)
        if distance[i]>opt['tree_tolerance_m']:bad.append(h)
        else:
            key=(edge,index)
            if key in owners:bad.extend([owners[key],h])
            owners[key]=h
            links.append((h,edge,'tree_center_hit',dict(index=index,review_upstream_on=['annotation_text'])))
    panels=views(opt['family'])
    codes=[r for r in src['codes']if r['visible']and r['layer']in layers and r['text'].strip().upper()==opt['code']]
    areas=[]
    for o in rows:
        if not(o['type']=='HATCH'and o['Visible']and o['Layer']in layers and
               [o['Layer'],o['PatternName']]in opt['grass']):continue
        poly=make_shape(o);possibilities=[];marks=[];clipped=[];visible=[]
        for code,cam,frame in panels:
            if o['Layer']in cam['frozen'] or not frame.intersects(poly):continue
            part=frame.intersection(poly)
            if part.area<=0:continue
            visible.append(code);s=cam['CustomScale']
            # A circle enclosing the entire approved text rectangle proves sufficient space.
            if not part.buffer(-math.hypot(*opt['box_mm'])/(2*s)).is_empty:possibilities.append(code)
            for t in codes:
                if t['layer'] in cam['frozen']:continue
                aligned=t['horizontal']=='Center'and t['vertical']=='Middle'
                if aligned:
                    p=t['alignment'];w=math.sqrt(max(0,4*math.dist(t['point'],p)**2-t['height']**2))
                else:
                    w=opt['box_mm'][0]/s;c0,s0=math.cos(t['theta']),math.sin(t['theta'])
                    p=np.asarray(t['point'])+np.array([c0*w-s0*t['height'],s0*w+c0*t['height']])/2
                if not part.covers(sh.Point(p)):continue
                rect=text_rect(p,t['theta'],w,t['height'])
                if w>0 and part.buffer(1.e-6).covers(rect):marks.append([t['h'],code])
                else:clipped.append([t['h'],code])
        state='present' if marks else 'missing' if possibilities else 'narrow_or_border' if visible else 'outside_or_hidden'
        areas.append(dict(h=o['h'],area=o['area'],state=state,visible=visible,room=possibilities,marks=marks,edge=clipped))
    return dict(trees=len(blocks),checked=len(tree_rows),bad_trees=sorted(set(bad)),unresolved_trees=unknown,
                tree_rows=tree_rows,code=opt['code'],code_count=len(codes),areas=areas,
                missing_codes=[o['h']for o in areas if o['state']=='missing'],basis='同版图例变换、串点及同图种净闭区。边界窄带另核，实印仍需原项目复验。')

def visibility_change(current,old,frame):
    """Compare projected members, not layer names or just changed objects on the active sheet."""
    def index(p):
        scan=filedata(p['scan']);native=filedata(p['survey'])
        if scan['sha256'].lower()!=p['dwg_sha256']:raise ValueError('视口模型不同版')
        live={o['Name']for o in scan['layers']if o['IsPlottable'] and not o['IsOff'] and not o['IsFrozen']}
        cameras={v['h']:v['camera']for v in scan['rows']if v.get('camera')}
        models={o['h']:o for o in native['rows'] if o['Visible']and o['Layer']in live}
        return models,cameras,{r['code']:r for r in p['sheets']}
    before,bv,bp=index(old);after,av,ap=index(current)
    result={}
    def touch(code,handle,action):
        result.setdefault(code,{}).setdefault(action,[]).append(handle)
    for code,page in ap.items():
        if page.get('source_kind')=='standard':continue
        if code not in bp or bp[code].get('viewports')!=page.get('viewports'):
            touch(code,code,'changed_frame');continue
        for k in page.get('viewports',[]):
            v=av[k];u=bv[k]
            if any(v[z]!=u[z] for z in ('target','center','Width','Height','TwistAngle','CustomScale','paper')):
                touch(code,k,'changed_frame');continue
            f=frame(v);early=set(u['frozen']);late=set(v['frozen'])
            for h in sorted(before.keys()|after.keys()):
                a=before.get(h);b=after.get(h)
                if a==b and a['Layer']not in early^late:continue
                if not any(x and x.get('bbox')for x in (a,b)):continue
                def hit(x,frozen):
                    return bool(x and x['Layer']not in frozen and x.get('bbox') and f.intersects(sh.box(*x['bbox'][0][:2],*x['bbox'][1][:2])))
                old_hit,new_hit=hit(a,early),hit(b,late)
                if old_hit!=new_hit:touch(code,h,'appeared' if new_hit else 'disappeared')
                elif new_hit and a!=b:
                    fields={f for f in a.keys()|b.keys() if a.get(f)!=b.get(f)}
                    touch(code,h,'style_review' if fields=={'Layer'} else 'changed_visible')
    return result

def compare_prints(plan,frame):
    cfg=plan.get('annotation_check',{})
    previous=plan.get('previous_register')
    if not previous:return {}
    if digest(previous['path'])!=previous['sha256']:raise ValueError('前版索引变化')
    old=filedata(previous['path'])
    if old['project_id']!=plan['project_id']:raise ValueError('前版工程不符')
    for key in ('scan','survey'):
        if digest(old[key])!=old[key+'_sha256']:raise ValueError('前版读回不符 '+key)
    if old['dwg_sha256']==plan['dwg_sha256']:return {}
    effects=visibility_change(plan,old,frame)
    reused=[]
    if 'assembly'in cfg:
        prior=old['annotation_check']['assembly']
        if digest(prior)!=old['annotation_check']['assembly_sha256']:raise ValueError('前版页源变化')
        pages=filedata(cfg['assembly'])['pages'];prev=filedata(prior)['pages']
        reused=[c for c in effects if set(effects[c])-{'style_review'} and c in pages and c in prev and pages[c].get('class')!='final'
               and pages[c].get('sha') and pages[c]['sha']==prev[c].get('sha')]
    return dict(reference=old['dwg_sha256'],affected=effects,stale_reuse=reused)
