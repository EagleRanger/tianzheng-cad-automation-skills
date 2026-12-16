"""Read-only model annotation checks in registered plotted windows, in paper mm."""
from collections import Counter, defaultdict
import math
from pathlib import Path
import numpy as np
import paving_links as paving
import shapely as sh
from fit_source_edges import dense, geometry

DIM='TDbDimension2'
R='TDbRadiusDim'
COORD='TDbSymbCoord'
CONT={'AcDb3PointAngularDimension','AcDbAlignedDimension'}
ROLES=CONT|{DIM,R,COORD,'TDbSymbElevation','TDbSymbMultiLeader','TDbText','AcDbRadialDimension'}
FAMILIES={'dimensions','section','vertical','overview','plant'}

def require(test,message):
    if not test:raise ValueError(message)

def bound_files(plan):
    cfg=plan.get('annotation_check')
    if not cfg:return []
    require(cfg['drawing_sha256']==plan['dwg_sha256'],'标注读回关联的底板不同版')
    survey=Path(plan['survey'])
    result=[]
    if not paving.filedata(survey).get('sha256'):
        require(paving.digest(survey.with_name('input.bak'))==plan['dwg_sha256'],'普查启动底板不符')
        result.append(survey.with_name('input.bak'))
    keys=('proof',) if 'proof' in cfg else ('pdf','assembly')
    for key in ('anchors','children','source_segments',*keys):
        f=Path(cfg[key])
        require(paving.digest(f)==cfg[key+'_sha256'],'读回或实印文件变化 '+key)
        result.append(f)
        if key in ('anchors','children','proof'):
            bak=f.with_name('input.bak')
            require(paving.digest(bak)==plan['dwg_sha256'],'隔离启动版本不符 '+key)
            result.append(bak)
            host=f.with_name('host.json')
            if host.exists():
                event=paving.filedata(host)
                require(event.get('source_sha256',plan['dwg_sha256'])==plan['dwg_sha256'],'宿主输入版本不符 '+key)
                result.append(host)
    if 'proof' in cfg:
        receipt=paving.filedata(cfg['proof'])
        require(receipt['status'].startswith('PLOTTED') and receipt['sha256']==plan['dwg_sha256'],'实印不同版')
        pages=receipt['pages'];codes={x['code'] for x in pages}
        require(pages and len(codes)==len(pages) and codes==cfg['page_hashes'].keys(),'空白、重复或错配页')
        for x in pages:
            f=Path(x['file'])
            require(f.stat().st_size==x['bytes'] and paving.digest(f)==cfg['page_hashes'][x['code']],'单页实印变化 '+x['code'])
            result.append(f)
    return result

def read_roots(cfg,survey):
    def rows(key):
        src=paving.filedata(cfg[key])
        require(src['rows'] and not src['failed'],'空读回或读取失败 '+key)
        out={}
        for o in src['rows']:
            h=o['h']
            require(h not in out and o['grips'] and o['parts'] and not o['issues'],'缺夹点、子件或重复 '+h)
            out[h]=o
        return out
    roots=rows('anchors');children=rows('children')
    expected={h for h,o in roots.items() if o['rx'] in CONT|{DIM,'AcDbRadialDimension'}}
    require(expected==children.keys(),'原生尺寸和子件句柄范围不一致 '+str(sorted(expected^children.keys())[:8]))
    for h,o in children.items():
        require(all(o[k]==roots[h][k] for k in ('model','rx','Layer','grips','Visible','IsOff','IsFrozen','IsPlottable')),'子件夹点或可见性不符 '+h)
        if o['rx']==DIM:
            txt=o['nativeText']
            require(txt and len(o['grips'])==5 and txt['grips']==o['grips'] and txt['segment_count']==len(txt['texts'])==1
                    and txt['texts'][0]['text'] and len(o['parts'])==1 and o['parts'][0]['type']=='dimension','天正尺寸未展开 '+h)
        roots[h]=o
    model={h:o for h,o in roots.items() if o['model']}
    actual={x['h']:x for x in survey['rows'] if x['type'] in ROLES}
    require(model and model.keys()==actual.keys(),'模型标注范围不符 '+str(sorted(model.keys()^actual.keys())[:10]))
    for h,o in model.items():
        if o['rx'] in CONT or role(o)=='tangent_angle':
            require(len(o['grips'])==5 and np.isfinite(o['grips']).all(),'尺寸夹点异常 '+h)
        if o['rx']==R:require(len(o['grips'])==4,'半径夹点异常 '+h)
        require((o['rx'],o['Layer'],o['Visible'])==(actual[h]['type'],actual[h]['Layer'],actual[h]['Visible']),'实体角色或显隐不符 '+h)
        if o['rx'] in CONT|{R,COORD}:
            require(any(x['type'] in ('poly','line','arc') for x in o['parts']),'缺尺寸或引线子件 '+h)
        if o['rx']!=DIM:
            require(any(x['type'] in ('text','mtext') and x.get('bbox') and x.get('text') for x in o['parts']),'根未展开或缺正文 '+h)
        if o['rx']==COORD:
            p=o['grips'][0]
            require(len(o['grips'])==3 and math.dist(p[:2],[float(o['props']['YValue']),float(o['props']['XValue'])])<1e-5,'坐标值与夹点不符 '+h)
    return model

def visible(o):
    return o['Visible'] and o['IsPlottable'] and not o['IsOff'] and not o['IsFrozen']

def text_box(part):
    a,b=np.array(part['bbox'])[:,:2]
    t=part['Rotation'];u=np.array([math.cos(t),math.sin(t)]);v=np.array([-u[1],u[0]])
    height=part.get('Height',part.get('height'))
    width=((b-a)-abs(v)*height)@abs(u)
    require(height>0 and width>0,'无法还原字形 '+str(part['text'])[:35])
    return (a+b)/2,u,float(width),height

def obb(c,u,w,h):
    v=np.array([-u[1],u[0]])
    return sh.Polygon(c+np.array([[-1,-1],[1,-1],[1,1],[-1,1]])@np.vstack([u*w/2,v*h/2]))

def role(o):
    if o['rx']!=DIM:return o['rx']
    part=o['parts'][0];txt=o['nativeText']['texts'][0]['text'].lower()
    if part.get('kind')=='AcDb3PointAngularDimension' or txt.endswith(('%%d','°')):return 'tangent_angle'
    if '断面' in o['Layer']:return 'section_length'
    if any(math.dist(o['grips'][i][:2],o['grips'][i+2][:2])>.001 for i in (0,1)):return 'offset_linear'
    return 'linear'

def line_parts(o):
    for part in o['parts']:
        kind=part['type']
        if kind=='line':yield np.array([part['first'][:2],part['last'][:2]])
        elif kind=='arc':
            a,b=part['StartAngle'],part['EndAngle']
            span=(b-a)%math.tau;r=part['Radius']
            ang=np.linspace(a,a+span,max(3,math.ceil(span*math.sqrt(r/.002))+1))
            pts=np.column_stack([np.cos(ang),np.sin(ang)])*r+part['center'][:2]
            require(math.dist(pts[0],part['first'][:2])<.001 and math.dist(pts[-1],part['last'][:2])<.001,'弧投影方向不明 '+o['h'])
            yield pts
        elif kind=='poly':
            vertices=[[*v['p'][:2],v['b']]for v in part['vertices']]
            if closing_edge(vertices,part['Closed']):vertices+=vertices[:1]
            if len(vertices)>1:yield dense(vertices,10,.0003)
        elif kind=='dimension':
            g=o['grips']
            if role(o)=='tangent_angle':
                if not part.get('center'):continue
                c=np.array(part['center'][:2]);a,b=[np.array(part[k][:2])-c for k in ('first','last')]
                radius=math.dist(c,part['guide'][:2])
                start=math.atan2(a[1],a[0]);sweep=math.remainder(math.atan2(b[1],b[0])-start,math.tau)
                theta=np.linspace(start,start+sweep,max(4,math.ceil(abs(sweep)*math.sqrt(radius/.002))+1))
                yield c+radius*np.column_stack([np.cos(theta),np.sin(theta)])
                continue
            yield np.asarray([g[0][:2],g[1][:2]])
            for i in range(2):
                if math.dist(g[i],g[i+2])>.001:yield np.asarray([g[i][:2],g[i+2][:2]])

def projection(camera,window):
    s=camera['CustomScale'];t=camera['TwistAngle']
    mat=np.array([[math.cos(t),math.sin(t)],[-math.sin(t),math.cos(t)]])
    shift=np.array(camera['paper'][:2])-[window[0],window[3]]
    def xy(pt):
        return ((np.asarray(pt)[...,:2]-camera['target'][:2])@mat-camera['center'])*s+shift
    return xy,mat

class PrintInk:
    """Get vector strokes once per sheet. Local path IDs remain traceable to the PDF."""
    def __init__(self,page):
        scale=np.array([25.4/72,-25.4/72])
        self.paths={};self.segments={};self.single=[]
        self.raw=page.get_cdrawings()
        for i,obj in enumerate(self.raw):
            if obj['type']!='s' or not obj.get('color') or max(obj['color'])>.25:continue
            if (obj.get('width') or 0)<.15:continue
            if len(obj['items'])==1:
                it=obj['items'][0]
                if it[0]=='l':self.single.append((i,np.asarray(it[1:])*scale,obj['width']*scale[0]))
                continue
            points=[p for it in obj['items'] if it[0] in ('l','c') for p in it[1:]]
            if len(points)<2:continue
            arr=np.asarray(points)*scale
            if np.ptp(arr,axis=0).max()>18:continue
            self.paths[i]=arr
            # Keep disconnected pen strokes separate. Cubic control points are
            # not on the glyph; sample each Bezier instead of joining its hull.
            strokes=[]
            for it in obj['items']:
                if it[0]=='l':strokes.append(np.asarray(it[1:])*scale)
                if it[0]=='c':
                    t=np.linspace(0,1,9)[:,None]
                    a,b,c,d=np.asarray(it[1:])*scale
                    strokes.append((1-t)**3*a+3*(1-t)**2*t*b+3*(1-t)*t**2*c+t**3*d)
            self.segments[i]=strokes
        self.ids=list(self.paths)
        self.centers=np.asarray([a.mean(0) for a in self.paths.values()]).reshape(-1,2)
    def own_diagonal(self,grips,items):
        # A coordinate shelf is a support, its first finite leg is not.
        # Compare printed strokes, including the two single paths of an SHX X.
        if len(grips)!=3:return
        start,knee,_=grips
        for idx,pts,pen in self.single:
            if min(max(math.dist(start,a),math.dist(knee,b)) for a,b in (pts,pts[::-1]))>.16:continue
            leg=sh.LineString(pts)
            for txt,box,ids,_ in items:
                if not ids or box.distance(leg)>.45:continue
                strokes=[(j,sh.LineString(seg)) for j in ids for seg in self.segments[j]]
                if txt.strip().upper().startswith('X'):
                    # Single-stroke SHX letters are excluded from digit runs.
                    single=[(j,sh.LineString(arr)) for j,arr,w in self.single if idx<j<min(ids)
                            and min(ids)-j<=8 and box.buffer(.25).covers(sh.LineString(arr))]
                    strokes.extend(single)
                hits=sorted({j for j,line in strokes if line.crosses(leg)})
                if hits:yield dict(text=txt,leg_path=idx,glyph_paths=hits,pen_mm=round(pen,4))

    def local(self,c,u,w,h):
        nearby=np.flatnonzero((abs(self.centers-c)<w+h).all(axis=1))
        base=np.column_stack([u,[-u[1],u[0]]])
        found={}
        for j in nearby:
            i=self.ids[j];pts=(self.paths[i]-c)@base
            if (abs(pts[:,0]).max()<=w/2+.4 and abs(pts[:,1]).max()<=h*.68+.15
                    and np.ptp(pts[:,1])>=.18*h):found[i]=pts
        return found

def angle_run(o,ink,c,u,H,txt):
    """Certify a single local SHX run, including the decimal and closed degree circle."""
    if not txt.endswith('°') or not txt[:-1].replace('.','',1).isdigit():return []
    base=np.column_stack([u,[-u[1],u[0]]])
    def local(i):
        if i not in ink.paths or ink.raw[i].get('layer')!=o['Layer']:return None
        return (ink.paths[i]-c)@base/H
    matches=[]
    for first in ink.local(c,u,(len(txt)*.7+.6)*H,H):
        ids=list(range(first,first+len(txt)))
        xs=[];cloud=[]
        for i,ch in zip(ids,txt):
            pts=local(i)
            if pts is None or ink.raw[i]['seqno']!=ink.raw[first]['seqno']+i-first:break
            dx,dy=np.ptp(pts,axis=0)
            mid=(pts.min(0)+pts.max(0))/2
            if abs(mid[1])>.65:break
            if ch.isdigit():
                if not .73<dy<1.27 or dx>.95 or abs(mid[1])>.25:break
            elif ch=='.':
                if max(dx,dy)>.30 or abs(mid[1])<.20:break
            elif ch=='°':
                if not (.04<dx<.40 and .07<dy<.42 and abs(mid[1])>.18):break
                if np.linalg.norm(pts[0]-pts[-1])>.035:break
            xs.append(mid[0]);cloud.append(pts)
        else:
            advance=np.diff(xs)
            if not (np.all(advance>.06) or np.all(advance<-.06)) or max(abs(advance))>1.05:continue
            points=np.concatenate(cloud)
            if np.max(abs((points.min(0)+points.max(0))/2))>.22:continue
            # A suffix of a longer label cannot be a second native dimension.
            prev=local(first-1)
            if prev is not None and ink.raw[first-1]['seqno']==ink.raw[first]['seqno']-1:
                px,py=np.ptp(prev,axis=0)
                pc=(prev.min(0)+prev.max(0))/2
                if (.06<(xs[0]-pc[0])*np.sign(advance[0])<.95 and
                    ((.73<py<1.27 and px<.95 and abs(pc[1])<.23) or
                     (max(px,py)<.30 and .2<abs(pc[1])<.65 and pc[1]*advance[0]<0))):continue
            matches.append(ids)
    return matches[0] if len(matches)==1 else []

def angle_extensions(o,xy,ids,ink):
    """Bind finite printed witness strokes to the two native radial grips."""
    if not ids:return []
    g=xy(o['grips'])
    edges=[]
    for i in range(max(0,ids[0]-12),ids[0]):
        path=ink.raw[i]
        if path.get('layer')!=o['Layer'] or path['type']!='s' or len(path['items'])!=1:continue
        it=path['items'][0]
        if it[0]!='l' or not path.get('width') or max(path.get('color') or (1,))>.25:continue
        stroke=np.asarray(it[1:])*[25.4/72,-25.4/72]
        line=sh.LineString(stroke)
        if line.length<.3:continue
        for end,source in zip(g[:2],g[2:4]):
            delta=end-source
            length=np.linalg.norm(delta)
            if length<.01:continue
            t=delta/length
            if line.distance(sh.Point(end))>.16:continue
            if max(abs((stroke-end)@np.array([-t[1],t[0]])))>.16:continue
            edges.append((i,line,path['width']*25.4/144))
            break
    return edges

def check_angle_ink(ink,labels,objects,xy,issue):
    edges={}
    # Adjacent roots can print coincident witness strokes. Bind each to
    # the next complete native run, without stealing the prior root's line.
    last={}
    for h,rx,txt,box,ids in sorted(labels,key=lambda row:min(row[4],default=math.inf)):
        if rx!='tangent_angle' or not ids:continue
        layer=objects[h]['Layer']
        for idx,line,pen in angle_extensions(objects[h],xy,ids,ink):
            if idx>last.get(layer,-1):edges[idx]=(h,line,pen)
        last[layer]=max(ids)
    for h,rx,txt,box,ids in labels:
        if rx!='tangent_angle' or not ids:continue
        hits=[]
        for idx,(owner,line,pen) in edges.items():
            if box.distance(line)>.4:continue
            for i in ids:
                glyph=sh.MultiLineString(ink.segments[i])
                width=ink.raw[i]['width']*25.4/144
                distance=glyph.distance(line)
                if distance<pen+width-1.e-4:
                    hits.append(dict(bound_to=owner,glyph_seq=ink.raw[i]['seqno'],line_seq=ink.raw[idx]['seqno'],
                                     center_gap_mm=round(distance,4),ink_gap_mm=round(distance-pen-width,4)))
        if hits:
            issue('angular_extension_ink',[h,*sorted({x['bound_to'] for x in hits}-{h})],
                  text=txt,contacts=hits,paper_mm=list(box.centroid.coords[0]))

def width_text(o,xy,scale,ink):
    g=o['grips'];a,b,c=map(xy,g[2:5]);vec=b-a
    u=vec/np.linalg.norm(vec)
    if u[0]<-1e-7 or abs(u[0])<1e-7 and u[1]<0:u=-u
    part=o['parts'][0];txt=o['nativeText']['texts'][0]['text']
    H=part['Dimtxt']*part['Dimscale']*scale
    require(H>0 and np.isfinite(u).all(),'宽尺几何不明 '+o['h'])
    if role(o)=='tangent_angle':
        txt=txt.replace('%%d','°')
        if part.get('center'):
            normal=c-xy(part['center']);u=np.array([-normal[1],normal[0]])/np.linalg.norm(normal)
        digits=angle_run(o,ink,c,u,H,txt)
        if digits:
            cloud=np.concatenate([ink.paths[i]for i in digits])
            return txt,sh.MultiPoint(cloud).convex_hull.buffer(.15),digits,H
        return txt,obb(c,u,len(txt)*.63*H,H),[],H
    if role(o)=='section_length':
        # Some T20 exports give whole metres while plotted glyphs show mm.
        # Bind the visible group independently, without treating Dimtxt as ink height.
        paths=ink.local(c,u,17,6)
        groups=[]
        for i,p in paths.items():
            if np.ptp(p[:,1])<1.5:continue
            if not groups or groups[-1][-1]+1!=i:groups.append([])
            groups[-1].append(i)
        def centered(group):
            points=np.concatenate([paths[j] for j in group])
            center=(points.min(0)+points.max(0))/2
            return abs(center[0])<1.5 and abs(center[1])<1.
        groups=[g for g in groups if centered(g)]
        if len(groups)==1:
            ids=groups[0]
            cloud=np.concatenate([ink.paths[j]for j in ids])
            return txt,sh.MultiPoint(cloud).convex_hull.buffer(.12),ids,float(np.ptp(np.concatenate([paths[j]for j in ids])[:,1]))
        return txt,obb(c,u,max(2,len(txt))*3,3),[],None
    paths=ink.local(c,u,max(4,len(txt))*H,H)
    ids={i for i,p in paths.items() if .74*H<np.ptp(p[:,1])<1.28*H}
    runs=[list(range(i,i+len(txt))) for i in sorted(ids) if all(k in ids for k in range(i,i+len(txt)))]
    if len(runs)==1:
        cloud=np.concatenate([ink.paths[i]for i in runs[0]])
        return txt,sh.MultiPoint(cloud).convex_hull.buffer(.12),runs[0],H
    return txt,obb(c,u,max(2,len(txt)*.66)*H,H),[],H

def source_check(segments,survey,objects,windows):
    """Never count historical matches as proof. Derive finite source segments again."""
    axes={x['h']:x for x in survey['rows'] if x['type']=='PL'}
    require(segments,'缺少源段范围')
    forward=[];reverse=defaultdict(list);seen=set();invalid=[]
    measures=[o for o in objects.values() if visible(o) and (o['rx'] in CONT|{R} or role(o)=='tangent_angle')]
    for row in segments:
        h,i=row['axis'],row['segment'];key=f'{h}:{i}'
        require(key not in seen and i>=0,'源段编号重复或错误 '+key)
        seen.add(key)
        vertices=axes[h]['vertices']
        require(i<segment_count(axes[h]),'源段超界 '+key)
        p=vertices[i]['p'][:2];q=vertices[(i+1)%len(vertices)]['p'][:2]
        require(max(math.dist(p,row['start']),math.dist(q,row['end']))<.0001,'源段与实测实体不符 '+key)
        if math.dist(p,q)<1e-10:
            invalid.append(key);continue
        arc=geometry(p,q,vertices[i]['bulge'])
        require(row['kind']==('arc' if arc else 'line'),'源段类型变化 '+key)
        if arc:require(math.dist(arc[0],row['center'])<.001 and abs(arc[1]-row['radius'])<.001,'源弧变化 '+key)
        hits=[];radii=[]
        for o in measures:
            g=o['grips'];m=o['measured'];k=o['h']
            if role(o)=='tangent_angle':
                child=o['parts'][0]
                m=dict(kind='angular',first=g[2],last=g[3],center=child.get('center'))
            if o['rx']==R:
                if not arc:continue
                center,r,a,sweep=arc;tip=g[2][:2]
                if math.dist(center,g[0][:2])>.001 or abs(math.dist(center,tip)-r)>.001:continue
                theta=math.atan2(tip[1]-center[1],tip[0]-center[0])
                if (theta-a)*math.copysign(1,sweep)%math.tau>abs(sweep) and min(math.dist(tip,p),math.dist(tip,q))>.0001:continue
                radii.append(k)
            else:
                if not m or (m['kind']=='angular')!=bool(arc):continue
                if not any(max(math.dist(m['first'][:2],x),math.dist(m['last'][:2],y))<.0001 for x,y in ((p,q),(q,p))):continue
                if arc and (not m['center'] or math.dist(m['center'][:2],arc[0])>.001):continue
                hits.append(k)
            reverse[k].append(key)
        forward.append(dict(segment=key,node=row['node'],role_hint=row['role'],measure=hits,radius=radii,
                            full_windows={k:windows.get(k,[]) for k in hits+radii}))
    span={row['axis'] for row in segments}
    missing=[f'{h}:{i}' for h in sorted(span) for i in range(segment_count(axes[h])) if f'{h}:{i}' not in seen]
    return dict(invalid_segments=invalid,missing_segments_in_scope=missing,scope='给定源范围，按当前实体重算；用途、分侧与应标范围未签结',forward=forward,
                reverse=[dict(handle=o['h'],segments=reverse[o['h']],windows=windows.get(o['h'],[])) for o in measures])

# Only road geometry with a semantic layer and an actual dark stroke in this plot.
ROAD_LAYERS={'01-园建':'edge','01-路沿石-压边':'curb','01-道路中线':'axis','01-道路中线-1.2m':'axis'}

def printed_curve(path):
    scale=np.array([25.4/72,-25.4/72])
    parts=[]
    for it in path['items']:
        if it[0]=='l':
            parts.append(np.asarray(it[1:])*scale)
        elif it[0]=='c':
            a,b,c,d=np.asarray(it[1:])*scale
            # Subdivide until the control polygon's chord error is small in paper mm.
            n=max(12,math.ceil(math.sqrt(150*max(np.linalg.norm(a-2*b+c),np.linalg.norm(b-2*c+d)))))
            t=np.linspace(0,1,n+1)[:,None]
            parts.append((1-t)**3*a+3*(1-t)**2*t*b+3*(1-t)*t**2*c+t**3*d)
    return sh.MultiLineString(parts) if parts else sh.GeometryCollection()

def closing_edge(points,closed):
    # A stored copy of vertex zero already terminates the last finite edge.
    return bool(closed and len(points)>1 and math.dist(points[0][:2],points[-1][:2])>=1e-10)

def segment_count(row):
    v=row['vertices']
    return max(0,len(v)-1)+int(closing_edge([v[0]['p'],v[-1]['p']],row['Closed']) if v else False)

def road_geometry(survey,scan,layers,issues=None):
    active={x['Name']for x in scan['layers'] if x['IsPlottable'] and not x['IsOff'] and not x['IsFrozen']}
    for row in survey['rows']:
        layer=row['Layer']
        if not row['Visible'] or layer not in active or layer not in layers:continue
        if row['type']=='PL':
            v=[[*p['p'][:2],p['bulge']] for p in row['vertices']]
            if closing_edge(v,row['Closed']):v.append(v[0])
            bad=[i for i,(a,b) in enumerate(zip(v,v[1:])) if math.dist(a[:2],b[:2])<1e-10]
            if len(v)<2 or bad:
                if issues is None:raise ValueError(f"无效有限段 {row['h']} {bad}")
                issues.append(dict(handle=row['h'],layer=layer,segments=bad,rule='zero_length' if bad else 'missing_vertices'))
                # Split only at actual zero spans. Keep the next vertex's own outgoing bulge.
                first=0
                for last in bad+[len(v)-1]:
                    if last>first:yield row['h'],layer,dense(v[first:last+1],3,.0004),True
                    first=last+1
                continue
            yield row['h'],layer,dense(v,3,.0004),True
        elif row['type'] in ('AcDb2dPolyline','AcDbLine') and row.get('bbox'):
            a,b=np.asarray(row['bbox'])[:,:2]
            yield row['h'],layer,np.array([[x,y]for x in (a[0],b[0])for y in (a[1],b[1])]),False

def own_section(obj,xy,native,scale):
    if role(obj)!='linear':return set()
    a,b=xy(obj['grips'][2:4]);w=math.dist(a,b)
    if w<=0:return set()
    measured=obj['parts'][0]['Measurement']
    if abs(w/scale*1000-measured)>1:return set()
    # Both measured ends must land on physical edges. Only the participating
    # edges, their curb offsets and the centreline at this station are exempt.
    ends=[sh.Point(a),sh.Point(b)]
    edges=[{h for h,kind,line,exact in native if exact and kind=='edge' and line.distance(pt)<.06}for pt in ends]
    if not all(edges):return set()
    allowed=edges[0]|edges[1]
    for h,kind,line,exact in native:
        if not exact:continue
        if kind=='curb' and min(line.distance(pt) for pt in ends)<.20*scale:allowed.add(h)
        if kind=='axis':
            mid=sh.Point((a+b)/2)
            if line.distance(mid)>.08:continue
            s=line.project(mid)
            tangent=np.asarray(line.interpolate(min(s+.12,line.length)).coords[0])-np.asarray(line.interpolate(max(0,s-.12)).coords[0])
            if abs(tangent@(b-a))<=.15*w*np.linalg.norm(tangent):allowed.add(h)
    return allowed

def road_contacts(ink,objects,labels,roads,roles,xy,scale,clip,frozen,issue):
    local=[];active=set()
    for h,layer,points,exact in roads:
        if layer in frozen:continue
        mapped=xy(points)
        line=sh.LineString(mapped) if exact else sh.MultiPoint(mapped).convex_hull
        if not clip.intersects(line):continue
        local.append((h,layer,line,exact));active.add(layer)
    paths=[]
    for idx,item in enumerate(ink.raw):
        layer=item.get('layer')
        if layer not in active or item['type']!='s' or not item.get('color') or max(item['color'])>.25:continue
        if (item.get('stroke_opacity') or 0)<.5 or not item.get('width'):continue
        curve=printed_curve(item)
        if curve.is_empty or not curve.intersects(clip):continue
        paths.append((item['seqno'],layer,curve.intersection(clip),item['width']*25.4/144))
    detail=dict(visible_layers=sorted(active),printed_paths=len(paths),checked=0,allowed=[],unbound=[])
    if not paths:
        if labels:issue('road_print_missing',[],layers=sorted(active))
        return detail
    tree=sh.STRtree([v[2]for v in paths])
    maximum=max(v[3] for v in paths)
    native=[(h,roles[layer],g,exact) for h,layer,g,exact in local]
    for h,rx,txt,box,ids in labels:
        o=objects[h]
        if rx not in CONT|{R,'linear','offset_linear','tangent_angle',COORD,'AcDbRadialDimension'}:continue
        ids=sorted(i for i in ids if ink.raw[i].get('layer')==o['Layer'])
        # Keep short decimal / degree strokes in the same SHX text run.
        # Reject foreign glyphs from overlapping same-layer envelopes. Do not
        # turn every intervening PDF path into the current object's text.
        for other,_,_,near,peer in labels:
            if h!=other and ids and not set(ids).isdisjoint(peer) and box.intersects(near):
                ids,_=split_shared_paths(ids,peer)
        if not ids:
            detail['unbound'].append(h)
            continue
        group=set(ids)
        for i in (i for a,b in zip(ids,ids[1:]) if b-a<=3 for i in range(a+1,b)):
            if i in ink.segments and ink.raw[i].get('layer')==o['Layer'] and box.buffer(.25).covers(sh.MultiPoint(ink.paths[i])):
                group.add(i)
        glyphs=[(ink.raw[i]['seqno'],sh.MultiLineString(ink.segments[i]),ink.raw[i]['width']*25.4/144) for i in sorted(group)]
        detail['checked']+=1
        allowed=own_section(o,xy,native,scale)
        grouped=defaultdict(list)
        for j in tree.query(box,predicate='dwithin',distance=maximum+.5):
            seq,layer,line,pen=paths[j]
            for gid,glyph,width in glyphs:
                if glyph.distance(line)>pen+width:continue
                overlap=glyph.buffer(width).intersection(line.buffer(pen))
                if overlap.area<.0001:continue
                pt=overlap.representative_point()
                precise=[(g.distance(pt),k)for k,l,g,exact in local if l==layer and exact and g.distance(pt)<pen+.20]
                candidates=[k for k,l,g,exact in local if l==layer and not exact and g.distance(pt)<pen+.20]
                bound=[k for dist,k in precise if dist<=min(precise)[0]+.06]
                if bound and set(bound)<=allowed:
                    detail['allowed'].append([h,roles[layer],seq,bound]);continue
                grouped[layer].append((gid,seq,overlap,line.intersects(glyph),bound,candidates))
        for layer,hits in grouped.items():
            shape=sh.union_all([v[2]for v in hits])
            handles=sorted({q for v in hits for q in v[4]})
            crossing=any(v[3] for v in hits)
            issue('engineering_ink' if crossing else 'engineering_pen_contact',[h,*handles],text=txt,role=rx,layer=layer,engineering_role=roles[layer],
                  bbox_candidates=sorted({q for v in hits for q in v[5]}),glyph_seq=sorted({v[0]for v in hits}),
                  edge_seq=sorted({v[1]for v in hits}),center_crossing=crossing,
                  overlap_mm2=round(shape.area,5),paper_mm=list(shape.representative_point().coords[0]))
    if detail['unbound']:issue('road_glyph_unbound',sorted(set(detail['unbound'])))
    detail['allowed']=list({(h,k,seq,tuple(bound)):(h,k,seq,bound) for h,k,seq,bound in detail['allowed']}.values())
    return detail

def check(plan,data):
    import fitz
    cfg=plan['annotation_check'];survey=paving.filedata(plan['survey']);scan=paving.filedata(plan['scan'])
    objects=read_roots(cfg,survey)
    roles=cfg.get('road_layers',ROAD_LAYERS)
    require(roles and set(roles.values())<={'edge','axis','curb'},'工程线角色范围错误')
    geometry_issues=[]
    roads=list(road_geometry(survey,scan,roles,geometry_issues))
    if any(v['family']=='dimensions' for v in data['pages'].values()):require(roads,'未匹配工程线，核对 road_layers')
    host_issues=[]
    for folder in sorted({Path(cfg[k]).parent for k in ('anchors','children','proof') if k in cfg}):
        host=folder/'host.json'
        event=paving.filedata(host) if host.exists() else {}
        if event.get('exit_code')!=0 or event.get('timed_out') or event.get('private_cad_observed_foreground') or not event.get('exited'):
            host_issues.append(dict(receipt=str(host),exit_code=event.get('exit_code'),exited=event.get('exited')))
    pages=data['pages'];singles={}
    if 'proof' in cfg:
        import re
        singles={x['code']:x for x in paving.filedata(cfg['proof'])['pages']}
        sheets={x['code']:x for x in plan['sheets']}
        for code,row in singles.items():
            require(row['layout']==sheets[code]['layout'] and [float(n) for n in re.findall(r'-?\d+(?:\.\d+)?',row['window'])]==sheets[code]['window'],'单页图号与窗口不符 '+code)
    else:
        assembly=paving.filedata(cfg['assembly'])
        require(assembly['book']==cfg['pdf_sha256'] and assembly['pages'].keys()==pages.keys(),'实印与装订清单不符')
    cameras={x['h']:x['camera'] for x in scan['rows'] if x.get('camera')}
    plots={v['code']:v['window']for v in scan['plots']}
    findings=[];stats={};complete=defaultdict(list);partial=defaultdict(list);scale_groups=defaultdict(list)
    proofs={};section_text=[];exceptions=[];shown=defaultdict(set)
    with fitz.open(cfg.get('pdf')) as book:
        if not singles:require(len(book)==len(pages)>0,'实印页数异常')
        for code,page in pages.items():

            family=page['family']
            if family not in FAMILIES:continue
            window=plots[code]
            if singles:
                if code not in singles:
                    if family=='section':
                        for viewport in page['viewports']:
                            vp=viewport['handle'];cam=cameras[vp];scale=cam['CustomScale']
                            model_frame=sh.Polygon(viewport['outline'])
                            for h,o in objects.items():
                                if o['rx']!='TDbText' or not visible(o) or o['Layer'] in cam['frozen']:continue
                                for part in o['parts']:
                                    if part['type'] not in ('text','mtext'):continue
                                    c,u,w,H=text_box(part)
                                    if not model_frame.covers(obb(c,u,w,H)):continue
                                    factor=float(o['props']['Scale'])
                                    section_text.append(dict(code=code,handle=h,layer=o['Layer'],text=part['text'],
                                        viewport=vp,viewport_scale=scale,object_scale=factor,height_mm=round(H*scale,4),
                                        base_mm=round(H/factor,4),ratio=round(scale*factor,4),paths=[],proof='native_only'))
                    continue
                single=fitz.open(singles[code]['file'])
                require(len(single)==1,'单页实印页数异常 '+code)
                pdf=single[0];binding={'class':'same_dwg'}
            else:
                binding=assembly['pages'][code]
                require(binding['verified'] and binding['page']==page['page'] and binding['title']==page['title'],'实印页绑定错位 '+code)
                pdf=book[page['page']-1]
            require(pdf.rotation==0 and abs(pdf.rect.width*25.4/72-(window[2]-window[0]))<.5 and
                    abs(pdf.rect.height*25.4/72-(window[3]-window[1]))<.5,'实印纸幅与布局不符 '+code)
            ink=PrintInk(pdf)
            if singles:single.close()
            for viewport in page['viewports']:
                vp=viewport['handle'];cam=cameras[vp];scale=cam['CustomScale']
                xy,mat=projection(cam,window);frozen=set(cam['frozen'])
                center=np.array(cam['paper'][:2])-[window[0],window[3]]
                delta=np.array([cam['Width'],cam['Height']])/2
                clip=sh.box(*(center-delta),*(center+delta)).intersection(sh.box(0,window[1]-window[3],window[2]-window[0],0))
                labels=[];lines=[];counts=Counter()
                def issue(rule,hs,**info):
                    findings.append(dict(code=code,page=page['page'],viewport=vp,rule=rule,handles=hs,**info))
                for h,o in objects.items():
                    if not visible(o) or o['Layer'] in frozen:continue
                    rx=o['rx']
                    if not o['bbox']:raise ValueError('缺标注范围 '+h)
                    low,high=np.array(o['bbox'])[:,:2]
                    corners=np.array([[x,y]for x in (low[0],high[0]) for y in (low[1],high[1])])
                    if not clip.intersects(sh.MultiPoint(xy(corners)).envelope):continue
                    items=[];parts=[]
                    for pts in line_parts(o):
                        shape=sh.LineString(xy(pts))
                        if not shape.is_empty and shape.length>1e-7:parts.append(shape)
                    if rx==DIM:
                        items.append(width_text(o,xy,scale,ink))
                    for x in o['parts']:
                        if x['type'] not in ('text','mtext'):continue
                        c,u,w,H=text_box(x);c=xy(c);u=u@mat
                        box=obb(c,u,w*scale,H*scale)
                        items.append((x['text'],box,list(ink.local(c,u,w*scale,H*scale)) if clip.covers(box) else [],H*scale))
                    if not items:continue
                    if rx==COORD:
                        for hit in ink.own_diagonal(xy(o['grips']),items):
                            issue('coordinate_leg_own_text',[h],**hit)
                    full=all(clip.covers(b)for _,b,_,_ in items) and all(clip.covers(l)for l in parts)
                    if not any(clip.intersects(b)for _,b,_,_ in items) and not any(clip.intersects(l) for l in parts):continue
                    shown[h].add(family)
                    if full:
                        if all(v[2] for v in items):complete[h].append(code)
                        else:partial[h].append(code)
                        factor=float(o['props'].get('Scale',0))*scale
                        if factor>0 and rx in (R,DIM,COORD) and role(o)!='section_length':
                            scale_groups[family,role(o),o['Layer'],round(factor,5),round(items[0][3],4)].append([code,h])
                    else:partial[h].append(code)
                    for line in parts:
                        if clip.intersects(line):lines.append((h,rx,line.intersection(clip)))
                    for txt,box,ids,H in items:
                        if not clip.covers(box):continue
                        labels.append((h,role(o),txt,box,ids))
                        if family=='section' and rx=='TDbText':
                            factor=float(o['props']['Scale'])
                            base=H/(scale*factor)
                            section_text.append(dict(code=code,handle=h,layer=o['Layer'],text=txt,
                                viewport=vp,viewport_scale=scale,object_scale=factor,height_mm=round(H,4),
                                base_mm=round(base,4),ratio=round(scale*factor,4),paths=ids))

                        counts[rx]+=1
                        if not ids:issue('ink_unresolved',[h],text=txt,role=role(o))
                        if role(o)=='tangent_angle' and not o['parts'][0].get('center'):
                            issue('missing_angular_geometry',[h],text=txt)
                        if rx==DIM:
                            a,b,c=map(xy,[o['grips'][0],o['grips'][1],o['grips'][4]])
                            if role(o)=='section_length' and ids and len(ids)!=sum(x.isdigit() for x in txt):
                                issue('section_digit_count_review',[h],native=txt,paths=ids,measured=o['parts'][0]['Measurement'],ink_height_mm=round(H,3))
                            u=(b-a)/np.linalg.norm(b-a)
                            if u[0]<-1e-7 or abs(u[0])<1e-7 and u[1]<0:u=-u
                            normal=np.array([-u[1],u[0]])
                            gap=float(np.min((np.concatenate([ink.paths[j]for j in ids])-a)@normal)) if ids else None
                            proofs.setdefault(h,[]).append(dict(code=code,role=role(o),text=txt,paths=ids,seq=[ink.raw[i]['seqno']for i in ids],height=round(H,4) if H else None,gap_mm=gap if role(o)=='linear' else None))
                            if family=='dimensions' and role(o)=='linear' and gap is not None and gap<=.12:issue('width_text_on_or_below_line',[h],text=txt,gap_mm=round(gap,3))
                stats[vp]=dict(code=code,family=family,origin=binding['class'],labels=len(labels),lines=len(lines),roles=counts)
                if family=='section' and not counts.get('TDbText'):issue('section_caption_scope_empty',[])
                if family=='dimensions' and not any(x[1] in CONT|{DIM,R} for x in labels):issue('empty_dimension_scope',[])
                check_angle_ink(ink,labels,objects,xy,issue)
                compare(labels,lines,ink,issue,exceptions,code)
                if family=='dimensions':
                    stats[vp]['road_check']=road_contacts(ink,objects,labels,roads,roles,xy,scale,clip,frozen,issue)
    require(stats and sum(x['labels'] for x in stats.values()) and any(x['family']=='dimensions' for x in stats.values()),'异常空标注检查范围')
    out_of_scope=[]
    for h,o in objects.items():
        if not visible(o):continue
        if not shown[h]:out_of_scope.append(h);continue
        for family in sorted(shown[h]):
            if any(pages[c]['family']==family for c in complete[h]):continue
            codes=[c for c in partial[h] if pages[c]['family']==family]
            # An adjacent window outside a differential print batch is not
            # evidence of a missing label. Check its native footprint separately.
            alternatives=[]
            if singles:
                for alt,rec in pages.items():
                    if alt in singles or rec['family']!=family:continue
                    for v in rec['viewports']:
                        if o['Layer'] in cameras[v['handle']]['frozen']:continue
                        frame=sh.Polygon(v['outline'])
                        if all(frame.covers(sh.LineString(pts)) for pts in line_parts(o)) and all(
                                frame.covers(obb(*text_box(x))) for x in o['parts'] if x['type'] in ('text','mtext')):
                            if o['rx']!=DIM or frame.covers(sh.Point(o['grips'][4][:2])):alternatives.append(alt)
            rule='adjacent_print_unverified' if alternatives else 'no_complete_window'
            findings.append(dict(code=codes[0],rule=rule,handles=[h],windows=codes,other_windows=alternatives,family=family))
    control_results=[]
    for ref in plan.get('approved_changes',{}).get('elevations',[]):
        expected=ref['point'][:2]
        at=[h for h,o in objects.items() if o['rx']=='TDbSymbElevation' and visible(o)
            and math.dist(o['grips'][0][:2],expected)<1.e-4]
        matching=[h for h in at if objects[h]['props'].get('Text')==ref['text']
            and any(p.get('text')==ref['text'] for p in objects[h]['parts'])]
        eligible=[code for code,page in pages.items() if page['family']=='vertical' and
            any(sh.Polygon(v['outline']).covers(sh.Point(expected)) for v in page['viewports'])]
        printed=[c for h in matching for c in complete[h] if c in eligible]
        control_results.append(dict(key=ref['key'],tip=expected,text=ref['text'],at=at,matching=matching,eligible=eligible,complete=printed))
        if ref['sheet'] not in pages and not eligible:
            # A branch may inherit the full approval register. Preserve off-sheet checks for assembly.
            control_results[-1].update(sheet=ref['sheet'],status='outside_pages_unverified')
            if not plan.get('_subset_of_scope'):
                geometry_issues.append(dict(rule='unbound_elevation_sheet',sheet=ref['sheet'],key=ref['key']))
            continue
        if len(at)!=1 or len(matching)!=1 or not printed:
            code=ref['sheet'] if ref['sheet'] in pages else eligible[0]
            findings.append(dict(code=code,handles=at,rule='approved_elevation_not_verified',key=ref['key']))
    scales=[dict(family=f,role=rx,layer=l,scale_ratio=k,height_mm=H,windows=rows)
            for (f,rx,l,k,H),rows in scale_groups.items() if abs(k-1)>.01]
    # Only native text in this printed section is eligible as a peer.
    for row in section_text:
        peers=[v for v in section_text if v['code']==row['code'] and v['layer']==row['layer'] and v['handle']!=row['handle']]
        if not peers:
            findings.append(dict(rule='missing_section_text_peer',code=row['code'],handles=[row['handle']]))
            continue
        row['peer_base_mm']=float(np.median([v['base_mm'] for v in peers]))
        row['peer_handles']=[v['handle'] for v in peers]
        row['expected_scale']=1/row['viewport_scale']
        if row['height_mm']<row['peer_base_mm']*.99:
            findings.append(dict(code=row['code'],handles=[row['handle']],rule='section_text_below_base',
                                 text=row['text'],viewport=row['viewport'],proof=row.get('proof','plotted'),height_mm=row['height_mm'],base_mm=row['peer_base_mm']))
    unique={}
    for row in findings:
        key=(row['code'],row.get('viewport'),row['rule'],tuple(row['handles']),row.get('layer'),str(row.get('text')),row.get('key'))
        if key not in unique or (row.get('stroke_distance_mm') is not None and row['stroke_distance_mm']<unique[key]['stroke_distance_mm']):unique[key]=row
    findings=list(unique.values())
    scope=source_check(paving.filedata(cfg['source_segments']),survey,objects,complete)
    for item in findings:
        item.setdefault('page',pages[item['code']]['page'])
    require(len(scope['forward'])>0 and len(scope['reverse'])>0,'正反查范围为空')
    return dict(road_geometry_issues=geometry_issues,approved_elevations=control_results,complete_windows=dict(complete),host_issues=host_issues,status='REVIEW_REQUIRED',drawing=plan['dwg_sha256'],pdf=cfg.get('pdf_sha256',cfg.get('proof_sha256')),unprinted=[c for c,p in pages.items() if singles and c not in singles and p['family'] in FAMILIES],scope='模型标注与实印向量候选，非目审签结；图册复用页须核版',
                windows=stats,unprojected=out_of_scope,findings=findings,counts=Counter(x['rule'] for x in findings),
                section_text=section_text,role_scale_review=scales,dimensions=proofs,allowed_radius_lines=exceptions,source=scope)

def split_shared_paths(ids,paths):
    # A stroke in two oriented envelopes belongs to at most one plotted text run.
    left=set(ids)-set(paths);right=set(paths)-set(ids)
    a,b=left.copy(),right.copy()
    for i in set(ids)&set(paths):
        dl=min((abs(i-j) for j in a),default=math.inf)
        dr=min((abs(i-j) for j in b),default=math.inf)
        if dl<=3 and dr>3:left.add(i)
        if dr<=3 and dl>3:right.add(i)
    return sorted(left),sorted(right)

def compare(labels,lines,ink,issue,exceptions,code):
    boxes=sh.STRtree([x[3]for x in labels])
    segments=sh.STRtree([x[2]for x in lines])
    def glyph(ids):
        return sh.MultiLineString([part for i in ids for part in ink.segments[i]])
    for i,(h,rx,txt,box,ids) in enumerate(labels):
        for j in boxes.query(box,predicate='dwithin',distance=.25):
            if j<=i:continue
            k,kr,other,b,paths=labels[j]
            if h==k:continue
            # Shared paths cannot serve as evidence for both labels.
            a_ids,b_ids=split_shared_paths(ids,paths)
            gap=round(glyph(a_ids).distance(glyph(b_ids)),3) if a_ids and b_ids else None
            issue('text_pair',[h,k],text=[txt,other],area_mm2=round(box.intersection(b).area,4),
                  clearance_mm=round(box.distance(b),4),stroke_distance_mm=gap,paths=[a_ids,b_ids],
                  paper_mm=list(box.centroid.coords[0]))
        for j in segments.query(box,predicate='dwithin',distance=.13):
            k,kr,line=lines[j]
            if k==h:continue
            if kr==R and rx in CONT|{'tangent_angle','offset_linear'}:
                exceptions.append([code,k,h]);continue
            distance=round(glyph(ids).distance(line),3) if ids else None
            issue('line_text',[h,k],text=txt,stroke_distance_mm=distance,paths=ids,
                  paper_mm=list(box.centroid.coords[0]))


def bind(base,dwg,scan,survey,anchors,children,source_segments,proof,out):
    """Build a new job, retaining the original register but never stale planting evidence."""
    import json
    plan=paving.filedata(base)
    for name,path in [('dwg',dwg),('scan',scan),('survey',survey)]:
        plan[name]=str(path.resolve())
        plan[name+'_sha256']=paving.digest(path)
    revision=plan['dwg_sha256']
    require(paving.filedata(scan)['sha256']==revision,'扫描底板不同版')
    if 'planting' in plan and paving.filedata(plan['planting']['path'])['sha']!=revision:
        plan.pop('planting')
    plan['survey_dwg_sha256']=revision
    cfg={'drawing_sha256':revision}
    for name,path in [('anchors',anchors),('children',children),('source_segments',source_segments),('proof',proof)]:
        cfg[name]=str(path.resolve())
        cfg[name+'_sha256']=paving.digest(path)
    cfg['page_hashes']={x['code']:paving.digest(x['file'])for x in paving.filedata(proof)['pages']}
    plan['annotation_check']=cfg
    bound_files(plan)
    read_roots(cfg,paving.filedata(survey))
    with out.open('x',encoding='utf8') as stream:json.dump(plan,stream,ensure_ascii=False,indent=2)
    return dict(input=str(out),revision=revision,printed=len(cfg['page_hashes']),planting_bound='planting' in plan)

def main():
    import argparse,json
    parser=argparse.ArgumentParser(description=__doc__)
    cli=parser.add_subparsers(dest='action',required=True)
    p=cli.add_parser('bind')
    for arg in ('base','dwg','scan','survey','anchors','children','source-segments','proof','out'):
        p.add_argument('--'+arg,type=Path,required=True)
    p=cli.add_parser('issues')
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--handle',action='append',default=[])
    p.add_argument('--code')
    params=vars(parser.parse_args())
    if params.pop('action')=='bind':result=bind(**params)
    else:
        data=paving.filedata(params['report'])['annotations']
        require(params['code'] or params['handle'],'需指定图号或句柄')
        handles={s.upper()for s in params['handle']}
        hits=[x for x in data['findings'] if (not params['code'] or x['code']==params['code']) and handles.issubset(x['handles'])]
        result=dict(revision=data['drawing'],status='REVIEW_REQUIRED' if hits else 'NO_MATCH_NOT_ACCEPTANCE',findings=hits)
    print(json.dumps(result,ensure_ascii=False))
if __name__=='__main__':main()
