"""Station geometry in metres, native paper-space cut and real signed bulges."""
import json,sys,math,hashlib
from pathlib import Path
from collections import Counter
import numpy as np

def need(b,msg):
    if not b:raise ValueError(msg)
def load(path):return json.loads(Path(path).read_bytes())
def save(path,obj):Path(path).write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def cross(u,v):return u[0]*v[1]-u[1]*v[0]
def hitcurve(row,start,unit,total):
    # Infinite cut against finite primitives. Filter by signed sweep and finite station.
    vs=row['geometry']['verts'];pairs=vs[1:]+([vs[0]] if row['geometry']['closed'] else [])
    hits=[]
    for i,(a,b) in enumerate(zip(vs,pairs)):
        p=np.array(a[:2],float)-start;q=np.array(b[:2],float)-start
        d=q-p;w=a[2]
        if np.linalg.norm(d)<1.e-7:continue
        if abs(w)<1.e-10:
            den=cross(unit,d)
            if abs(den)<1e-10:
                need(abs(cross(unit,p))>1.e-7,'剖线与实边共线，需给明确的分界 '+row['h'])
                continue
            k=cross(p,unit)/den
            if not -1e-8<=k<=1+1e-8:continue
            ss=[float(cross(p,d)/den)]
        else:
            c=(p+q)*.5+np.array([-d[1],d[0]])*((1-w*w)/(4*w))
            r=np.linalg.norm(c-p);h=c@unit
            delta=r*r-cross(unit,c)**2
            if delta< -1.e-8:continue
            ss=[]
            for st in [h-math.sqrt(max(0,delta)),h+math.sqrt(max(0,delta))]:
                vec=unit*st-c
                phi=math.atan2(cross(p-c,vec),np.dot(p-c,vec))
                turn=4*math.atan(w)
                if any(-1.e-7<=(phi+2*math.pi*k)/turn<=1+1.e-7 for k in (-1,0,1)):ss.append(float(st))
        for st in ss:
            if -.00001<=st<=total+.00001 and not any(abs(st-z['s'])<1.e-5 for z in hits):
                hits.append(dict(s=st,segment=i,point=(start+st*unit).tolist(),bulge=w))
    return sorted(hits,key=lambda p:p['s'])
def flatten(p):
    return np.asarray(p,dtype=float)[:2]
def cut_plan(native,cfg):
    c=cfg['cut'];start=flatten(native['start']);v=flatten(native['end'])-start
    dist=float(np.linalg.norm(v));need(dist>0,'zero cut')
    u=v/dist
    if c.get('reverse'):start=start+v;u=-u
    hits={r['h']:hitcurve(r,start,u,dist) for r in native['sources']}
    def locate(binding):
        rows=hits[binding[0]];need(len(rows)==binding[1],'交点数量变化 '+binding[0])
        return rows[binding[2]]['s']
    raw={k:locate(t)for k,t in c['hits'].items()}
    for a,b in c.get('coincident',[]):need(abs(raw[a]-raw[b])<.002,'交点不一致 '+a+' '+b)
    db={q['h']:q for q in native['members']}
    old=db[cfg['style']['overall']]
    length=math.dist(*old['g'][2:4])
    need(abs(length*1000-old['measurement'][0])<.0001,'母样总尺被覆盖')
    # A cut symbol may be longer than the paper drawing. Carry over only the
    # approved total length and terminal context, not the old pavement stations.
    tail=raw[c['end_anchor']]+float(c['end_allowance_m'])
    if 'span_m'in c:length=float(c['span_m'])
    zero=tail-length
    need(0<=zero<tail<=dist+1.e-5,'实际剖线长度不足')
    stations={k:float(s-zero)for k,s in raw.items()}
    stations.update(start=0.,end=length)
    ids=c['divisions'];chain=[stations[k]for k in ids]
    need(chain[0]==0 and chain[-1]==length and min(np.diff(chain))>.0001,'分界顺序异常')
    for n,left,right in c['axis_checks']:
        need(stations[left]<stations[n]<stations[right],'道路中线与路缘错位 '+n)
    return dict(first=(start+zero*u).tolist(),last=(start+tail*u).tolist(),total=length,cut_length=dist,
                start_trim=zero,end_trim=dist-tail,stations=stations,hits=hits,division=chain,unit=u.tolist())
def surface_contacts(feature_ref,section,survey,terrain):
    """Intersect a measured section with mapped features, without assigning elevations."""
    from shapely.geometry import LineString, Point, box
    f=Path(feature_ref['path'])
    need(sha(f)==feature_ref['sha256'],'地物文件版本不符')
    obs=load(f)
    need(obs.get('schema')=='survey_wcs_v1' and obs.get('units')=='m' and
         obs.get('axes')==['E','N','Z'] and survey.get('coordinate_units')=='m' and
         survey.get('drawing_sha256') and obs['sha256']==survey['drawing_sha256'],'测点来源或坐标单位不符')
    cut=LineString([section['first'][:2],section['last'][:2]])
    need(cut.length>0 and box(*obs['bounds']).covers(cut),'实际剖线未被测绘资料覆盖')
    layers=feature_ref['roles']
    need(isinstance(layers,dict) and layers and all(k in obs['layers'] for k in layers),'未指定项目有效的地物层')
    hits=[];pending=[]
    for row in obs['paths']:
        if row['role']!='feature' or row['layer'] not in layers:continue
        points=row['points']
        if len(points)<2:continue
        xy=[p[:2] for p in points]
        if row.get('closed') and xy[0]!=xy[-1]:xy.append(xy[0])
        line=LineString(xy)
        if not line.intersects(cut):continue
        if any(abs(x)>1.e-10 for x in row.get('bulges_local_ocs') or []) or row.get('kind') not in ('polyline','line'):
            pending.append(dict(handle=row['handle'],reason='曲线需按原生弧段复核'))
            continue
        for part in terrain.geometry_parts(line.intersection(cut),'Point','LineString'):
            if part.geom_type!='Point':
                pending.append(dict(handle=row['handle'],reason='地物与剖线有重合段'))
                continue
            station=cut.project(part)
            touches=[p[2] for p in points if len(p)>2]
            hits.append(dict(station=station,xy=list(part.coords[0]),layer=row['layer'],role=layers[row['layer']],
                             handle=row['handle'],source_z_range=[min(touches),max(touches)] if touches else None,
                             measured_ground_elevation=None))
    hits.sort(key=lambda r:r['station'])
    stations=sorted({0.,cut.length,*[q['station'] for q in hits]})
    measured=[(Point(p[:2]),p[2]) for p in survey['surfaces']['existing']]
    segments=[]
    for a,b in zip(stations,stations[1:]):
        if b-a<=1e-7:continue
        line=LineString([cut.interpolate(a),cut.interpolate(b)])
        nearest=min((line.distance(point)for point,z in measured),default=None)
        on_cut=[dict(station=cut.project(point),z=z)for point,z in measured if line.distance(point)<1e-7]
        segments.append(dict(start_m=a,end_m=b,nearest_point_m=nearest,on_section=on_cut,
                             surface_confirmed=False,requires_review=True))
    return dict(source_sha256=feature_ref['sha256'],survey_sha256=obs['sha256'],crossings=hits,
                unresolved=pending,intervals=segments,used_for_grade_or_volume=False,
                note='分段只定位地物，地物顶点 Z 不自动充当地面。无同面及坡折证据的区间须补核。')


def ground(cfg,section,mod, support=None):
    profile=cfg['survey']
    path=Path(profile['path']);need(sha(path)==profile['sha256'],'测绘输入已变')
    info=load(path);r,grid,contours,units,metadata=mod.read_input(info)
    need(info.get('coordinate_units')=='m' and not r.get('design'),'需独立米制原测证据')
    result=mod.calculate_section(section['first'],section['last'],r,grid,contours,float(profile['step_m']),support=support)
    if support is not None:
        data=support['existing']
        if profile.get('feature_readback'):
            support['features']=surface_contacts(profile['feature_readback'],section,info,mod)
        support.update(survey_sha256=profile['sha256'], coverage=result['coverage_status'],
                       cut=[section['first'],section['last']], contours=len(contours),
                       interval_count=len(result['intervals']), explicit_domain=result['explicit_domain'],
                       input_on_axis=bool(data['on_cut']), face_count=len(data['faces']),
                       review='核同面实测、河岸与坡折来源，半径 2 和 5 米只作描述。内插连续不能代替同面或折线证据。',
                       design_accepted=False, terrain_accepted=False)
    need(result['coverage_status']=='continuous' and not result['gaps_m']['existing'],'剖线测点覆盖不足，不能外推')
    steps=result['intervals'];trace=[[q['start_m'],q['levels_m']['existing'][0]] for q in steps]
    trace.append([steps[-1]['end_m'],steps[-1]['levels_m']['existing'][1]])
    need(abs(trace[0][0])<.00001 and abs(trace[-1][0]-section['total'])<.00001,'末端数据缺失')
    need(all(math.isfinite(h) for _,h in trace),'异常标高')
    return dict(path=str(path),sha256=profile['sha256'],points=len(r['existing']),intervals=steps,trace=trace,
                status=result['coverage_status'],contours=len(contours))
def manual(profile,section,native):
    ss=section['stations']
    def st(t):
        value=ss[t] if isinstance(t,str) else float(t)
        need(0<=value<=section['total'],'参数超出站距')
        return value
    def elev(x):need(math.isfinite(float(x)),'缺标高');return float(x)
    def val(v):
        need(isinstance(v,dict),'缺控制点')
        return [st(v['s']),elev(v['z'])]
    anchors={r['h']:r for r in native['control']}
    out=[];hints=[];data=profile['设计标高']
    for rec in data:
        a=anchors[rec['点号']];s=st(rec['位置'])
        original=float(a['props']['Text'])
        point=flatten(a['g'][0])
        station=float((point-section['first'])@section['unit'])
        off=math.dist(point,section['first']+np.array(section['unit'])*station)
        need(abs(s-station)<float(rec['允许桩距差_m']) and off<=float(rec['允许横距_m']),'标高不在对应路段，请重绑 '+rec['点号'])
        value=rec.get('设计高程_m')
        z=original if value is None else elev(value)
        left,right=map(st,rec['平段'])
        need(left<=s<=right,'控制点未落本段')
        out+=[[left,z],[right,z]]
        hints.append(dict(handle=a['h'],station=s,projected=station,across_m=off,original=original,value=z,override=value is not None))
    for rec in profile.get('附加坡折',[]):out.append(val(rec))
    toe=profile.get('坡脚');wall=profile.get('墙趾');water=profile.get('水位')
    if toe is not None:
        p=val(toe);out.append(p)
    out.sort();need(len(out)>=2 and all(b[0]-a[0]>.0001 for a,b in zip(out,out[1:])),'折点重叠')
    def design(s):
        need(out[0][0]-.00001<=s<=out[-1][0]+.00001,'超出设计面')
        return float(np.interp(s,*zip(*out)))
    for a in hints:need(abs(design(a['station'])-a['value'])<.0001,'折点改变已定控制')
    optional={}
    if toe is not None:optional['toe']=val(toe)
    if wall is not None:
        foot=val(wall);top=elev(wall['墙顶高程_m']);side=wall['向']
        need(side in [-1,1] and top>foot[1] and wall['顶宽_m']>0 and wall['底宽_m']>=wall['顶宽_m'],'墙趾构造缺依据')
        outer=st(foot[0]+side*wall['底宽_m']);inner=st(foot[0]+side*wall['顶宽_m'])
        optional['wall']=[foot,[foot[0],top],[inner,top],[outer,foot[1]],foot]
    if water is not None:
        x0,x1=map(st,water['范围']);z=elev(water['高程_m']);need(x1>x0,'水位长度应为正')
        optional['water']=[[x0,z],[x1,z]]
    return out,hints,optional

def drawing(native,cfg,profile,ts, *, support=None):
    section=cut_plan(native,cfg);existing=ground(cfg,section,ts,support)
    surface,levels,extra=manual(profile,section,native)
    d=cfg['style'];db={q['h']:q for q in native['members']}
    need(set(db)==set(d['membership']) and all(q['Layer']==d['layer'] for q in db.values()),'断面对象范围已变，先核母样')
    refs=db[d['overall']]['g'];xs=refs[0][0];top=refs[0][1]
    need(abs(native['section']['CustomScale']-float(d['projection']))<1.e-7,'比例变化需重绑')
    yvals=[db[k]['g'][0][1]-v for k,v in zip(d['tips'],d['default_levels'],strict=True)]
    need(max(yvals)-min(yvals)<.00001,'标高母样基线不一致')
    y0=yvals[0]
    lineH=db[d['dims'][0]]['g'][0][1];div=section['division']
    reftext=db[d['labels'][0]]['children'][0]['b']
    textH=(reftext[1]+reftext[3])*.5
    def pt(s,h):return [xs+float(s),y0+float(h)]
    def oldmark(h):return db[h]['g'][0]
    def ytrace(v):return float(np.interp(v,*zip(*existing['trace'])))
    def design(v):return float(np.interp(v,*zip(*surface)))
    def grads(v):
        i=max(0,min(len(surface)-2,int(np.searchsorted([s[0] for s in surface],v))-1))
        k=np.subtract(surface[i+1],surface[i]);return k/np.linalg.norm(k)
    items=[];details=[]
    def add(key,kind,seed,points,label=None):
        items.append(dict(id=key,kind=kind,seed=seed,pts=points,label=label))
    def drawpart(tag,seed,vals):
        add(tag,'profile',seed,[pt(*q)for q in vals])
    drawpart('existing',d['terrain'],existing['trace'])
    breakpoint=div[d['stone_zone']+1]
    primary=[s for s in surface if s[0]<breakpoint]+[[breakpoint,design(breakpoint)]]
    trailing=[[breakpoint,design(breakpoint)]]+[s for s in surface if s[0]>breakpoint]
    drawpart('design',d['design'],primary)
    if len(trailing)>1:drawpart('green',d['green'],trailing)
    add('overall','distance',d['overall'],[[xs,top],[xs+section['total'],top]])
    for i,(a,b,h,label) in enumerate(zip(div[:-1],div[1:],d['dims'],d['labels'],strict=True)):
        word=db[label]['props']['Text'];n=db[h]['measurement'][0]
        need(b-a>db[label]['b'][2]-db[label]['b'][0]+.035,'材料字位不足 '+word)
        add('length-%d'%i,'distance',h,[[xs+a,lineH],[xs+b,lineH]])
        add('material-%d'%i,'label',label,[[xs+(a+b)/2,textH]],word)
        details.append(dict(label=word,start=a,end=b,original_mm=n,current_mm=(b-a)*1000))
    for i,s in enumerate(div):
        yy=ytrace(s)
        if surface[0][0]-.0001<=s<=surface[-1][0]+.0001:yy=max(yy,design(s))
        # End at the first line encountered from above, keeping the graphic clear.
        add('station-%d'%i,'stroke',d['divider'],[pt(s,yy),[xs+s,lineH-.075]])
    for i,v in enumerate(levels):
        tip=v['station'];z=v['value'];seed=db[d['tips'][i]]
        # Preserve the arrow station. Move only the native text grip if the
        # real (new) ground or a plant would intersect its ink.
        bounds=seed['children'][0]['b'];width=bounds[2]-bounds[0]
        dy=bounds[1]-seed['g'][0][1];height=bounds[3]-bounds[1]
        left=tip+(bounds[0]-seed['g'][0][0])
        right=left+width
        heights=[ytrace(k) for k in [left,right]+[q[0] for q in existing['trace'] if left<=q[0]<=right]]
        lift=0.
        if min(heights)<z+dy+height+.12 and max(heights)>z+dy-.12:
            lift=max(heights)+.16-z-dy
        v['text_lift_m']=lift
        add('spot-%d'%i,'elevation',d['tips'][i],[pt(tip,z)],f"{z:.2f}")
        items[-1]['size']=lift
    k=d['tree_zone'];a,b=div[k:k+2]
    first=db[d['dims'][k]]['g']
    tree=db[d['tree']]['geometry']['ins']
    root=(tree[0]-first[0][0])/(first[1][0]-first[0][0])
    need(0<root<1,'树干不在对应草地')
    tree_s=a+root*(b-a)
    add('tree','symbol',d['tree'],[pt(tree_s,design(tree_s)+tree[1]-db[d['tree']]['b'][1])])
    k=d['stone_zone'];a,b=div[k:k+2];widths=[db[h]['b'][2]-db[h]['b'][0] for h in d['plant']]
    need(sum(widths)+.1<b-a,'植草图例位置不足')
    for i,h in enumerate(d['plant']):
        node=db[h];w=widths[i];ins=node['geometry']['ins']
        x=a+.035 if i==0 else b-w-.035
        add('stone-plant-%d'%i,'symbol',h,[pt(x+ins[0]-node['b'][0],design(x)+ins[1]-node['b'][1])])
    grass=db[d['grass']]['geometry']['verts']
    shape=np.array([q[:2]for q in grass]);shape=shape-shape[1]
    stroke=db[d['tick']]['geometry']['p'];sl=math.dist(*stroke)
    for k in d['green_zones']:
        a,b=div[k:k+2]
        for role,step in [('grass',d['grass_spacing_m']),('soil',d['soil_spacing_m'])]:
            need(step>0,'invalid pitch')
            count=max(1,int((b-a)/step))
            for i in range(count):
                x=a+(b-a)*(i+.5)/count;y=design(x);u=grads(x);v=np.array([-u[1],u[0]])
                if role=='grass':
                    if abs(x-tree_s)<.28:continue
                    add('tuft-%s-%s'%(k,i),'profile',d['grass'],[pt(*(np.array([x,y])+p*u+h*v))for p,h in shape])
                else:
                    pt0=np.array([x,y]);pt1=pt0-(u+v)*sl/math.sqrt(2)
                    add('earth-%s-%s'%(k,i),'stroke',d['tick'],[pt(x,y),pt(*pt1)])
    leader=db[d['leader']]['g'][2];pin=(leader[0]-xs)
    need(0<pin<div[1],'原地面引线指向越界')
    add('survey-note','leader',d['leader'],[pt(pin,ytrace(pin))],d['annotation'])
    for role,geom in extra.items():
        if role=='wall':
            drawpart('wall',d['design'],geom)
            add('wall-toe','elevation',d['tips'][0],[pt(*geom[0])],f'{geom[0][1]:.2f}')
        if role=='toe':add('slope-toe','elevation',d['tips'][0],[pt(*geom)],f'{geom[1]:.2f}')
        if role=='water':
            drawpart('water',d['design'],geom)
            x,z=geom[0];b=geom[-1][0]
            add('water-note','label',d['labels'][0],[pt((x+b)/2,z+.42)],f'水位 {z:.2f}')
            items[-1]['size']=3.5001/native['section']['CustomScale']
    if extra:
        from shapely.geometry import box, LineString, Polygon
        scale=native['section']['CustomScale']
        # Work in section metres. Use the projected native ink extents as
        # the first estimate. The post-save check uses exploded child ink.
        obs=[LineString(existing['trace']),LineString(surface)]
        if 'wall' in extra:obs.append(Polygon(extra['wall']))
        if 'water' in extra:obs.append(LineString(extra['water']))
        for item in items:
            if item['kind']=='symbol':
                a=db[item['seed']];dx,dy=a['geometry']['ins'][:2]
                x,y=item['pts'][0];x-=xs+dx;y-=y0+dy
                l,f,r,t=a['b'];obs.append(box(l+x,f+y,r+x,t+y))
            if item['kind']=='elevation':
                x,y=item['pts'][0];x-=xs;y-=y0
                obs.append(box(x-.45,y-.01,x+.46,y+.20))
        def clear(rect):return all(rect.distance(m)>.08 for m in obs)
        # Leave the water text centred on the confirmed span. The two toes
        # are positioned with the native elevation grip after the water note.
        for a in items:
            if a['id']!='water-note':continue
            (x0,z),(x1,_)=extra['water'];mid=(x0+x1)/2
            h=a['size'];half=h*(1.55+.31*len(a['label'].split()[-1]))
            trials=[(mid+dx,z+sgn*h*dist) for dist in (1.2,1.65,2.2,2.85) for sgn in (1,-1) for dx in (0,-h*.56,h*.56) if x0<mid+dx<x1]
            for x,y in trials:
                rect=box(x-half,y-h*.61,x+half,y+h*.61)
                if clear(rect):
                    obs.append(rect);a['pts']=[pt(x,y)];break
            else:raise ValueError('水位注记没有相邻净位，复核水位区间和构件')
        for a in items:
            if a['kind']!='elevation':continue
            seed=db[a['seed']];x,y=a['pts'][0];x-=xs;y-=y0
            xref,yref=seed['g'][0][:2]
            l,f,r,t=seed['children'][0]['b']
            rect0=[l-xref+x-.048,f-yref+y,r-xref+x+.048,t-yref+y]
            start=a.get('size',0.)
            for i in range(61):
                lift=start+i*.5/scale
                rect=box(rect0[0],rect0[1]+lift,rect0[2],rect0[3]+lift)
                if rect.bounds[3]+.1<lineH-y0 and clear(rect):
                    obs.append(rect);a['size']=lift
                    if a['id'].startswith('spot-'):levels[int(a['id'][5:])]['text_lift_m']=lift
                    break
            else:raise ValueError('标高文字缺净位，原尖点保留待核 '+a['id'])
    need(len({m['id'] for m in items})==len(items),'duplicate role')
    return items,dict(section=section,existing=existing,levels=levels,extra=extra,formation=surface,
                      details=details,base=[xs,y0],tree_station=tree_s,counts=dict(Counter(x['kind'] for x in items)))
