"""Joint local candidates for an existing angle + radius chain. No writes."""
import math, json, hashlib, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/'grid_runtime/deps'))
from shapely.geometry import Point,LineString,Polygon
from shapely.ops import unary_union
def z(p):return complex(*p[:2])
def xy(p):return [p.real,p.imag,0.]
def unit(p):
    if abs(p)<1e-10:raise ValueError("无读向")
    return p/abs(p)
def line(*points):return LineString([(p.real,p.imag) for p in points])
def box(p,u,w,h):
    return Polygon([((q:=p+u*(s*w+1j*t*h)/2).real,q.imag) for s,t in [(-1,-1),(1,-1),(1,1),(-1,1)]])
def read(path):return json.loads(Path(path).read_bytes())
def hashfile(p):
    with open(p,'rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()
def point_on(arc,f):
    a,c,b=map(z,(arc['a'],arc['c'],arc['z']))
    angle=math.atan2(((b-c)/(a-c)).imag,((b-c)/(a-c)).real)
    return c+(a-c)*complex(math.cos(f*angle),math.sin(f*angle))
def arc_points(arc,off):
    c=z(arc['c']);u=unit(z(arc['mid'])-c);r=arc['r']
    if r+off<=0:raise ValueError('弧带过圆心')
    return c+u*(r+off)
def arc_wire(a,d):
    c=z(a['c']);n=max(4,int(a["deg"]*1.5))
    return line(*(c+unit(point_on(a,i/n)-c)*(a['r']+d) for i in range(n+1)))
def bind(rows):
    bykey={};dims=[r for r in rows if r['kind']=='dim'];rr=[r for r in rows if r['kind']=='TDbRadiusDim']
    for a in (r for r in rows if r['kind']=='arc'):
        c=z(a['c']);p,q=map(z,(a['a'],a['z']))
        if not 0<a['deg']<180 or max(abs(abs(v-c)-a['r'])for v in (p,q))>1e-5:raise ValueError('有限弧数据异常')
        if abs(point_on(a,.5)-z(a['mid']))>1e-5:raise ValueError('非同版弧中')
        dims0=[r for r in dims if abs(z(r['c'])-c)<1e-5 and abs(a['deg']-r['value'])<1e-5 and
             min(max(abs(z(r['a'])-x),abs(z(r['z'])-y))for x,y in ((p,q),(q,p)))<1e-5]
        def belongs(r):
            origin,_,tip,_=map(z,r['g'])
            return (abs(origin-c)<1e-5 and abs(abs(tip-c)-a['r'])<1e-5 and
                    abs(tip-z(a['mid']))<=abs(p-z(a['mid']))+1e-5 and
                    r['text']=='R'+str(round(a['r']*1000)))
        radius=[r for r in rr if belongs(r)]
        if len(dims0)==len(radius)==1:bykey[a['h']+':'+str(a['i'])]=(a,dims0[0],radius[0])
    for i,group in [(1,dims),(2,rr)]:
        found=[v[i]['h'] for v in bykey.values()]
        if len(set(found))!=len(found) or sorted(found)!=sorted(r['h']for r in group):
            raise ValueError('角、R 与有限源段需唯一绑定')
    return bykey

def retain_bodies(job):
    """Repair ink on a retained lane. No change to its offsets, tips or measured geometry."""
    path=Path(job['native_file']);source=read(path)
    if hashfile(path)!=job['native_sha256'] or source['sha256']!=job['sha256'] or source['status']!='READ':
        raise ValueError('原生读回与当前基版不符')
    views=[w for w in source['view'] if w['h']==job['view']]
    if len(views)!=1 or abs(views[0]['TwistAngle'])>1e-8:raise ValueError('本入口需零扭角正式正投影视口')
    scale=views[0]['CustomScale']
    rows={o['h']:o for o in source['annotations']}
    out=[]
    handles=job['retained_bands']
    preferred={}
    view=views[0]
    if source.get('model') and view.get('Width') and view.get('Height'):
        from road_chain_layout import native_guide_joints,arc_text_runs
        from grid_projection import relative
        project=relative(view)
        visible=set()
        for r in rows.values():
            if (not r.get('angle') or not r.get('Visible') or r.get('IsOff') or r.get('IsFrozen')
                    or not r.get('IsPlottable') or r.get('Layer') in view['frozen'] or len(r.get('tt',()))!=1):
                continue
            x,y,X,Y=r['tt'][0]['b']
            dx,dy=project(((x+X)*.5,(y+Y)*.5))
            if abs(dx)<=view['Width']/2 and abs(dy)<=view['Height']/2:visible.add(r['h'].upper())
        pairs=native_guide_joints(source,visible,scale)
        preferred={x['handle']:x['preferred'] for _,group in arc_text_runs(source,pairs,0.) for x in group}
    if not handles or len(handles)!=len(set(handles)):raise ValueError('需唯一的原角尺清单')
    for h in handles:
        row=rows[h];g=row['angle'];tx,=row['tt']
        a,b,c,arc=map(z,[g['first'],g['last'],g['center'],g['arc']])
        v=unit(unit(a-c)+unit(b-c));m=c+v*abs(arc-c)
        tangent=1j*v
        if tangent.real<0:tangent=-tangent
        if h.upper() in preferred:
            theta=preferred[h.upper()]
            if (tangent/complex(math.cos(theta),math.sin(theta))).real<0:tangent=-tangent
        slot=1j*tangent
        if slot.real*job['side']<0:slot=-slot
        delta=job['gap_mm']/scale
        if not 0<g['Measurement']<math.pi or abs(tx['height']*scale-job['height_mm'])>.01 or delta<=0:
            raise ValueError('需有限角尺及目标比例母样')
        if (m-(c+v*abs(a-c))).real*job['side']<=0:raise ValueError('保留带与指定侧不一致')
        expected=f"{math.degrees(g['Measurement']):.2f}°"
        if tx['s']!=expected:raise ValueError('先核实量值和两位小数')
        t=m+slot*delta
        out.append(dict(h=h,word=expected,center=g['center'],a=g['first'],z=g['last'],arc_point=g['arc'],
                        current=g['text'],mid=xy(m),text=xy(t),offset_mm=(abs(arc-c)-abs(a-c))*scale,
                        signed_normal_m=round(((t-m)/v).real,9),along_mm=round(((t-m)/v).imag*scale,9),
                        native=dict(Dimtih=False,Dimtoh=False,Dimtmove=2,UsingDefaultTextPosition=False,
                                    Dimadec=2,Dimazin=0,TextRotation=math.atan2(tangent.imag,tangent.real)%math.tau)))
    return dict(status='CANDIDATES_RECHECK_NATIVE',drawing=job['sha256'],proposals=out,write=False)


def target_readings(links, targets):
    """Keep the angle and radius candidate search on the same reading convention."""
    from road_chain_layout import arc_readings
    result={}
    def apply(group):
        angles=[]
        for name in group:
            a=links[name][0]
            tangent=z(a['z'])-z(a['a'])
            angles.append(math.atan2(tangent.imag,tangent.real))
        for name,r in zip(group,arc_readings(angles)):
            result[name]=complex(math.cos(r),math.sin(r))
    def tangent(a, end):
        c=z(a['c'])
        v=unit(z(a['mid'])-c)*1j
        return unit(z(a[end])-c)*1j*math.copysign(1,((z(a['z'])-z(a['a']))/v).real)
    group=[]
    for name in sorted(targets,key=lambda k:(links[k][0]['h'],links[k][0]['i'])):
        a=links[name][0]
        if group:
            prev=links[group[-1]][0]
            if (a['h']!=prev['h'] or prev['i']+1!=a['i'] or
                    abs(z(prev['z'])-z(a['a']))>1e-5 or
                    abs(tangent(prev,'z')-tangent(a,'a'))>1e-5):
                apply(group)
                group=[]
        group.append(name)
    apply(group)
    return result


def plan(data):
    if data.get('plaza_returns'):
        # Use the same source/coverage decision in the candidate and write paths.
        from plan_layout import options
        if hashfile(data['drawing'])!=data['version']:raise ValueError('复核底稿已变化')
        proposed,scope=options(data,read(data['survey']))
        return dict(status='CANDIDATES_RECHECK_NATIVE',drawing=data['version'],proposals=proposed,
                    review=scope,write=False)
    if "retained_bands" in data:return retain_bodies(data)
    folder=Path(data['readback'])
    if hashfile(folder/'input.bak')!=data['sha256']:raise ValueError('输入DWG不符')
    record=folder/data['inventory']
    if hashfile(record)!=data['inventory_sha256']:raise ValueError('原生量测文件已变化')
    rows=read(record)['rec'];links=bind(rows)
    coords=[r for r in rows if r['kind']=='TDbSymbCoord']
    from radius_text_spacing import project_reference,target
    ref=project_reference(folder)
    required_gap=target(ref)['target_gap_mm'] if ref else None
    scale=data['paper_per_unit']
    if not any(v['kind']=='view' and v['h']==data['view'] and abs(v['scale']-scale)<1e-6 for v in rows):
        raise ValueError('必须匹配真实图窗')
    if not math.isfinite(scale) or scale<=0 or data['side'] not in (-1,1):raise ValueError('缺明确图窗比例和分侧')
    if data.get('twist')!=0:raise ValueError('需提供已校正到纸面坐标的正投影数据')
    if len(links)!=data['pair_count'] or len(coords)!=data['coordinate_count'] or len({r['h'] for r in coords})!=len(coords):
        raise ValueError('实物分母不符')
    if len(data['offsets_mm'])>40 or not all(math.isfinite(x)and x>0 for x in data['offsets_mm']):
        raise ValueError('检查可用带距')
    targets=data['adjust'];keep=data['fixed_side']
    if len(set(targets))!=len(targets) or not targets or not set(targets).isdisjoint(keep):raise ValueError('职责冲突')
    H=data['height_mm'];u=1/scale
    def width(text):return sum(1.05 if x in '.°' else 1.52 if x=='1' else 2.08 for x in text)+.3
    readings=target_readings(links,targets)
    def mark(name,a,offset,slot,short):
        c=z(a['c']);v=unit(z(a['mid'])-c);m=arc_points(a,offset)
        tangent=readings[name]
        gap=(data['short_gap_mm']if short else data['gap_mm'])*u
        t=m+tangent*1j*slot*gap
        if ((t-c)/v).real<=0:raise ValueError('超圆心')
        text=box(t,tangent,width(f"{a['deg']:.2f}°")*u, H*u)
        legs=[];tips=[]
        for p in [z(a['a']),z(a['z'])]:
            e=unit(p-c)*math.copysign(1,offset);q=p+e*abs(offset)
            legs.append(line(p+e*u*data['extension_start_mm'],q+e*u*data['extension_beyond_mm']))
            tips.append(Point(q.real,q.imag).buffer(data['tick_radius_mm']*u))
        return dict(mid=m,t=t,off=offset,slot=slot,short=short,ink=text,
                    wire=unary_union([arc_wire(a,offset),*legs,*tips]),legs=legs)
    fixed=[];fixed_lines=[];intervals=[];roles=[]
    for name,(a,d,r) in links.items():
        centre=z(a['c']);rad=abs(z(d['pos'])-centre);off=rad-a['r'];tan=unit(z(a['mid'])-centre)*1j
        if tan.real<0:tan=-tan
        along=(z(d['t'])-arc_points(a,off))/tan
        roles.append(dict(key=name,angle=d['h'],radius=r['h'],old_offset_mm=round(off*scale,3),
                          old_span_mm=round(rad*math.radians(a['deg'])*scale,3),
                          old_tangent_shift_mm=round(along.real*scale,3),degrees=round(a['deg'],2)))
        if name in targets:continue
        if name in keep and (z(d['pos'])-centre).real*(off/rad)*keep[name]<=0:raise ValueError('固定道路侧别不符')
        fixed.append(box(z(d['t']),tan,width(f"{a['deg']:.2f}°")*u,H*u))
        fixed_lines.append(arc_wire(a,off))
        p,q,w,t=map(z,r['g'])
        fixed.append(box(t,unit(q-w),width(r['text'])*u,H*u))
        fixed_lines.append(line(q,w))
    for coord in coords:
        p,k,end=map(z,coord["g"]);fixed.append(box((k+end)/2,unit(end-k),abs(k-end),8.75*u))
    for v in data.get('fixed_text',[]):fixed.append(box(z(v['centre']),unit(z(v['direction'])),v['width_mm']*u,v['height_mm']*u))
    fixed=unary_union(fixed);fixed_lines=unary_union(fixed_lines)
    source=unary_union([arc_wire(r,0) for r in rows if r['kind']=='arc']+[line(z(r['a']),z(r['z']))for r in rows if r['kind']=='line'])
    options={}
    for name in targets:
        a,d,r=links[name];options[name]=[];centre=z(a['c']);v=unit(z(a['mid'])-centre)
        sign=math.copysign(1,v.real*data['side'])
        for dist in data['offsets_mm']:
            off=sign*u*dist
            if a['r']+off<2*u:continue
            short=(a['r']+off)*math.radians(a['deg'])*scale<width(f"{a['deg']:.2f}°")+.8
            for slot in [1,-1]:
                m=mark(name,a,off,slot,short)
                if (m['ink'].distance(m['wire'])<.27*u or m['ink'].distance(source)<.35*u
                        or m['ink'].distance(fixed)<.85*u or m['wire'].distance(fixed)<.35*u
                        or m['ink'].distance(fixed_lines)<.32*u):continue
                m['cost']=abs(dist-data['nominal_mm'])+.4*(slot<0)
                options[name].append(m)
    combos=[(0.,{})]
    for name in targets:
        nxt=[]
        for cost,sel in combos:
            for m in options[name]:
                if any(m['ink'].distance(b['ink'])<u or m['wire'].distance(b['ink'])<.37*u or m['ink'].distance(b['wire'])<.37*u for b in sel.values()):continue
                add=0
                for prev,b in sel.items():
                    first,last=links[prev][0],links[name][0]
                    if abs(z(first["z"])-z(last["a"]))<1e-5:
                        q=z(first['z']);a1=q+unit(q-z(first['c']))*b['off'];a2=q+unit(q-z(last['c']))*m['off']
                        # A true cusp or a break in tangent direction is a legitimate break.
                        if abs(unit(a1-q)-unit(a2-q))<.04:add+=min(20,scale*abs(a1-a2)*4)
                    add+=sum(1.5 for x in m['legs'] for y in b['legs'] if x.crosses(y))
                nxt.append((cost+m['cost']+add,{**sel,name:m}))
        combos=sorted(nxt,key=lambda x:x[0])[:70]
        if not combos:break
    result=dict(review=['原生同窗重开与实际字墨','复核路缘、宽尺、坐标两腿及界线','移动箭点仅限已核同一有限弧'],status='NEEDS_LOCAL_REVIEW',drawing=data['sha256'],all_pairs=roles,kept_coords=[r['h']for r in coords],
                angle_counts={k:len(v)for k,v in options.items()},proposals=[],write=False)
    if not combos:return result
    sel=combos[0][1]
    anglewords=unary_union([s['ink'] for s in sel.values()])
    allwords=unary_union([fixed,anglewords])
    result['project_gap_mm']=required_gap
    allwires=unary_union([fixed_lines]+[s['wire']for s in sel.values()])
    choices_by_key={}
    arms=[]
    for name in targets:
        a,d,r=links[name];b=sel[name];centre=z(a['c']);original=z(r['g'][2]);choices=[]
        for fraction in ([None,.28,.72,.12,.88] if data.get("sample_same_arc") else [None]):
            arrow=original if fraction is None else point_on(a,fraction)
            direction=unit(arrow-centre)*math.copysign(1,b['off'])
            unitread=direction if direction.real>=0 else -direction
            w=width(r['text'])*u
            alternatives={-1:0,1:0}
            for step in range(39):
                length=abs(b["off"])+u*(1.7+step*.62)+w
                end=arrow+direction*length
                if length>abs(arrow-centre)-u and b['off']<0:break
                rod=line(arrow,end)
                if rod.distance(fixed)<.25*u:break
                for normal in (1,-1):
                    if alternatives[normal]>=4:continue
                    t=end-direction*w/2+normal*unitread*1j*data['radius_gap_mm']*u
                    word=box(t,unitread,w,H*u)
                    if required_gap and word.distance(anglewords)<required_gap*u:continue
                    if word.distance(allwords)<.65*u or word.distance(allwires)<.45*u or word.distance(source)<.35*u:continue
                    choices.append((length*scale+(normal<0)*.3+(fraction is not None)*7,word,rod,end,t,arrow))
                    alternatives[normal]+=1
                if min(alternatives.values())>=4:break
        choices_by_key[name]=sorted(choices,key=lambda x:x[0])
    result['radius_counts']={k:len(s)for k,s in choices_by_key.items()}
    pools=[(0.,{})]
    for name in sorted(targets,key=lambda k:len(choices_by_key[k])):
        nxt=[]
        for score,old in pools:
            for cand in choices_by_key[name]:
                cost,word,rod,end,t,arrow=cand
                if any(word.distance(o[1])<.7*u or word.distance(o[2])<.4*u or rod.distance(o[1])<.4*u or rod.crosses(o[2])for o in old.values()):continue
                nxt.append((score+cost,{**old,name:cand}))
        if nxt:pools=sorted(nxt,key=lambda x:x[0])[:26]
    assigned=pools[0][1]
    for name in targets:
        a,d,r=links[name];b=sel[name];centre=z(a['c'])
        radius=None
        if name in assigned:
            _,word,rod,end,t,arrow=assigned[name]
            radius=dict(h=r['h'],center=r['g'][0],arrow=xy(arrow),original_arrow=r['g'][2],
                        same_arrow=abs(arrow-z(r['g'][2]))<1e-6,free=xy(end),text=xy(t),word=r['text'])
        result['proposals'].append(dict(key=name,h=d['h'],deg=round(a['deg'],2),offset_mm=round(abs(b['off'])*scale,3),
                arc_point=xy(b['mid']),text=xy(b['t']),side=b['slot'],short=b['short'],
                native=dict(Dimtih=False,Dimtoh=False,Dimtmove=2,UsingDefaultTextPosition=False,Dimadec=2,Dimazin=0,
                            TextRotation=math.atan2(readings[name].imag,readings[name].real)%math.tau),
                a=a['a'],z=a['z'],center=a['c'],radius=radius))
    if len(assigned)==len(targets):result['status']='CANDIDATES_RECHECK_NATIVE'
    return result
