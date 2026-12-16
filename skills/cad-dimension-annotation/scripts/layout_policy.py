from pathlib import Path
import sys,json,math,hashlib
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent/'grid_runtime/deps'))
import shapely as sh
from shapely.geometry import Point, Polygon, LineString, box
from shapely.ops import unary_union

def need(b,t):
    if not b:raise ValueError(t)
def js(p):return json.loads(Path(p).read_bytes())
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def unit(v):
    a=np.asarray(v,float)
    need(np.linalg.norm(a)>1e-7,'zero direction')
    return a/np.linalg.norm(a)
def dotangle(a,b):
    return math.degrees(math.acos(float(np.clip(unit(a)@unit(b),-1.,1.))))
def lead_angle(g):
    a,k,e=np.asarray(g)[:,:2];return dotangle(a-k,e-k)
def frame_box(mid,d,w,h):
    u=unit(d)*w*.5;v=np.array([-d[1],d[0]])*h*.5
    return Polygon([mid-u-v,mid+u-v,mid+u+v,mid-u+v])
def transform(view,bounds):
    t=view['TwistAngle'];c,s=math.cos(t),math.sin(t)
    scale=view['CustomScale'];mat=np.array([[c,-s],[-s,-c]])*scale
    start=np.subtract(view['paper'][:2],[bounds[0],bounds[3]])*[1,-1]-np.array(view['view'])*[1,-1]*scale
    target=np.array(view['target'][:2])
    def forward(x):return (np.asarray(x)[...,:2]-target)@mat+start
    def inverse(x):return (np.asarray(x)[...,:2]-start)@np.linalg.inv(mat)+target
    return forward,inverse
def label_box(row,project,scale,twist):
    s=row['b'];x,y,u,v=s;ht=row.get('height',row.get('Height'))
    rot=row['Rotation'];a,b=abs(math.cos(rot)),abs(math.sin(rot))
    w=(u-x)*a+(v-y)*b-2*ht*a*b
    t=rot+twist
    return frame_box(project([(x+u)*.5,(y+v)*.5]),np.array([math.cos(t),-math.sin(t)]),w*scale,ht*scale)
def calc_angle(m):
    a=m['angle'];p,q,c,d,l=[np.asarray(a[k])[:2]for k in ('first','last','center','arc','text')]
    r=math.dist(p,c)
    return c,r,unit(unit(p-c)+unit(q-c)),math.dist(c,d)-r,math.dist(c,l)-math.dist(c,d)
def local_band(items,options,view,proj):
    """Choose the text side before increasing a continuous run. Keep adjacent accepted runs fixed."""
    from road_ink_screen import text_standoff
    z=view['CustomScale'];result=[];notes=[]
    for group in options:
        ids=group['run'];flip=set(group.get('outward',[]))
        need((flip|set(group.get('inward',[])))<=set(ids),'side change outside selected run')
        ref=items[group['reference']]
        distance=abs(calc_angle(ref)[3])*z
        need(group['minimum_mm']<=distance<=group['maximum_mm'],'unconfirmed band')
        last=None
        for key in ids:
            m=items[key];a=m['angle'];c,r,d,old,gap=calc_angle(m)
            need(m['Visible'] and m['Layer']not in view['frozen'],'hidden dimension')
            if last is not None:need(math.dist(last,a['first'])<1e-5,'discontinuous selected run')
            last=a['last']
            proposed=math.copysign(min(distance/z,abs(old)),old)
            if group.get("opposite_body"):
                need(len(ids)==1,'move only the conflicting branch')
                proposed=-math.copysign(distance/z,old)
            newgap=math.copysign(text_standoff(m['tt'][0]['height']),proposed)if key in flip else gap
            if group.get('same_normal'):
                # Retain any approved short-dimension standoff, reflect the whole mark.
                need(group.get('opposite_body') and not flip and not group.get('inward'),'single reflected mark')
                newgap=-gap
            if key in group.get('inward',[]):
                need(key not in flip,'contradictory label sides')
                newgap=-math.copysign(text_standoff(m['tt'][0]['height']),proposed)
            if key in flip:
                # outward is relative to the measured road. A marked "above" must also be above in this view.
                point=proj(c+d*(r+proposed+newgap));foot=proj(c+d*(r+proposed))
                if group.get('above',False):need(point[1]<foot[1],'above not feasible on original side')
            need(abs(proposed)>0 and abs(proposed)*z>=group['minimum_mm']-.001,'insufficient band')
            limit=float(group.get('extension_limit_mm',0))
            need(not limit or (len(ids)==1 and .8<=limit<abs(proposed)*z),'cap only the affected dimension')
            result.append(dict(kind='angle',extensionLimit=limit/z,h=key,layer=m['Layer'],before=m['g'],value=a['Measurement'],offset=proposed,normal=newgap))
            notes.append(dict(h=key,from_mm=abs(old)*z,to_mm=abs(proposed)*z,side_changed=newgap*gap<0,body_switched=old*proposed<0))
    return result,notes
def station(u,origin):
    return float(u.project(Point(origin)))
def mid_reach(a,b,seed,flow,reach):
    """Iterate common normal cuts and take the two local bank tangents in the downstream direction."""
    def nearby(curve,p):
        t=station(curve,p)
        pt=np.asarray(curve.interpolate(t).coords[0])
        # Smooth both banks over the group length instead of copying a noisy single segment angle.
        u=np.array([curve.interpolate(q).coords[0] for q in np.linspace(max(0.,t-reach),min(curve.length,t+reach),27)])
        axis=np.linalg.svd(u-u.mean(axis=0),full_matrices=False)[2][0]
        return pt,axis if axis@flow>0 else -axis
    x=np.asarray(seed,float);z=unit(flow)
    for _ in range(7):
        sa,v=nearby(a,x);sb,w=nearby(b,x)
        need(v@w>.5,'unconfirmed opposite banks')
        z=unit(v+w)
        need(z@unit(flow)>.6,'downstream conflict')
        perp=np.array([-z[1],z[0]])
        points=[]
        for bank in [a,b]:
            section=LineString([x-1000*perp,x+1000*perp]).intersection(bank)
            ps=[t for t in sh.get_parts(section) if t.geom_type=='Point']
            need(ps,'no finite bank intersection')
            points.append(np.array(min(ps,key=lambda p:p.distance(Point(x))).coords[0]))
        y=(points[0]+points[1])*.5
        if math.dist(x,y)<.0001:break
        x=y
    need((points[0]-y)@(points[1]-y)<0 and math.dist(*points)>.5,'coincident banks')
    return y,z,points
def river_notes(entries,controls,forbidden):
    changes=[];rows=[]
    for job in controls:
        a,b=[LineString(t)for t in job['banks']]
        flow=np.array(job['flow']);hint=np.array(job['seed'])
        found=[]
        for offset in [0,2,-2,4,-4,6,-6,8,-8,10,-10,12,-12,16,-16,20,-20,24,-24]:
            try:p,d,cut=mid_reach(a,b,hint+unit(flow)*offset,flow,job['span_m'])
            except ValueError:continue
            m=entries[job['key']];z=m['fingerprint'][6]
            # Place the centre of the combined name and arrow on the channel midline.
            shaft=math.dist(m['head'],m['tail'])*z
            gap=math.dist(m['at'],m['tail'])*z
            start=p-d*(gap+shaft-2.05*m['height'])*.5/z;tail=start+d*gap/z;end=tail+d*shaft/z
            footprint=LineString([start-d*2.25*m['height']/z,end]).buffer(m['height']*.62/z,cap_style=2)
            if not job.get('fits',lambda v:True)(footprint):continue
            allowed=forbidden.get(job['key'],[])
            if any(o.intersects(footprint)for o in allowed):continue
            need(abs(math.dist(p,cut[0])-math.dist(p,cut[1]))<.00001,'off-centre')
            new=dict(m,at=start.tolist(),head=end.tolist(),tail=tail.tolist(),azimuth=math.atan2(d[1],d[0]),action='local')
            found.append((abs(offset),new,dict(key=job['key'],mid=p.tolist(),banks=[q.tolist()for q in cut],left_m=math.dist(p,cut[0]),right_m=math.dist(p,cut[1]),angle=math.degrees(new['azimuth']),shift_m=math.dist(start,m['at']))))
            break
        need(found,'no centred clear river slot '+job['key'])
        _,item,receipt=found[0]
        changes.append(dict(kind='river',h=job['key'],symbol=item));rows.append(receipt)
    return changes,rows
def route_coords(items,viewports,plots,options,angles,river_shapes=(),edges=(),unknown=()):
    """Lay out the same model leaders across peer windows. Angles point from knee to anchor and to text."""
    import math
    from shapely.ops import unary_union
    v=viewports[0];z=v['CustomScale'];project,inverse=transform(v,plots[0]['window'])
    frames=[]
    for vv,ss in zip(viewports,plots):
        need(abs(vv['CustomScale']-z)<1.e-8 and abs(vv['TwistAngle']-v['TwistAngle'])<1e-8,'incompatible peer windows')
        center=np.array(vv['paper'][:2]);x0,y0,x1,y1=ss['window']
        xy=(center-[x0,y1])*[1,-1]
        reach=np.array([vv['Width'],vv['Height']])/2-1.2
        tohost=transform(vv,ss['window'])[1]
        frames.append(box(*project(tohost(xy-reach)),*project(tohost(xy+reach))))
    selected={h['h'] for h in options}
    texts=[];rods=[];fixed=[];fixed_text=[];guides=[];corners=[]
    redo={mark['h']:mark for mark in angles}
    for h,r in items.items():
        if h in selected or not r['Visible'] or r['Layer']in v['frozen']:continue
        if r.get('ncoord'):
            fixed.append(LineString(project(r['g'])))
        if r.get('tradius'):
            rods.append(LineString(project(r['g'][1:3])))
        if r['angle']:
            a=r['angle'];c,r0,u,old,gap=calc_angle(r)
            current=redo.get(h,{}).get('offset',old)
            pts=np.asarray([a['first'][:2],a['last'][:2]])-c
            t=np.arctan2(pts[:,1],pts[:,0])
            b=t[0]+np.linspace(0,1,45)*math.remainder(t[1]-t[0],math.tau)
            line=LineString(project(c+(r0+current)*np.c_[np.cos(b),np.sin(b)]))
            guides.append(line)
            corners+=[Point(line.coords[i]).buffer(.65) for i in [0,-1]]
        if r.get('tlinear'):
            p=project(r['g'])
            u=unit(p[3]-p[2]);texts.append(frame_box(p[4],u,6.4,3.5))
        for t in r['tt']:
            b=label_box(t,project,z,v['TwistAngle'])
            if h in redo:
                rot=t['Rotation']+v['TwistAngle']
                b=frame_box(project(c+u*(r0+current+redo[h]['normal'])),np.array([math.cos(rot),-math.sin(rot)]),max(8.,len(t['s'])*2),3.5)
            (fixed_text if r.get('ncoord') else texts).append(b)
    for line in unknown:
        a,k,e=project(line)
        fixed.append(LineString([a,k,e]))
        fixed_text.append(box(min(k[0],e[0]),k[1]-4.9,max(k[0],e[0]),k[1]+4.9))
    outlines=sh.STRtree([LineString(project(q)) for q in edges])
    texts+=list(river_shapes)
    # Fast spatial queries operate on true finite leaders and arc segments.
    def tree(geos):return sh.STRtree(geos)
    labels=tree(texts);radius=tree(rods);bands=tree(guides);ticks=tree(corners)
    def hits(index,s,d=.4):return len(index.query(s,predicate='dwithin',distance=d))
    sets={}
    for job in options:
        h=job['h'];o=items[h]
        need(o.get('ncoord') and o['Visible'] and len(o['g'])==3,'coordinate only')
        a,k,t=project(o['g']);size=max(np.linalg.norm(t-k),30.5)
        seed=np.asarray(job.get('near',k));side=job.get('side',1 if t[0]>k[0]else -1)
        need(side in [-1,1],'invalid shelf')
        options1=[]
        for side1 in [side] if job.get('pinned_side') else [side,-side]:
            for dx in (0.,-1.,1.,-2.,2.,-4.,4.,-6.,6.,-9.,9.,-12.,12.,-16.,16.,-21.,21.,-26.,26.):
                for dy in (0.,-2.,2.,-4.,4.,-7.,7.,-10.,10.,-14.,14.,-18.,18.,-24.,24.,-32.,32.,-40.,40.,-50.,50.):
                    knee=seed+[dx,dy]
                    if side1*(knee[0]-a[0])<-.00001 or abs(knee[1]-a[1])<4.:continue
                    end=knee+[side1*size,0.];bend=dotangle(a-knee,end-knee)
                    if bend>151.:continue
                    rect=box(min(knee[0],end[0])-.25,knee[1]-4.95,max(knee[0],end[0])+.25,knee[1]+4.95)
                    if not job.get("allow_fragment",False) and any(f.intersects(rect) and not f.contains(rect) for f in frames):continue
                    stem=LineString([a,knee]);line=LineString([a,knee,end])
                    if not any(f.contains(rect)and f.covers(Point(a))for f in frames):continue
                    if any(f.contains(Point(a))and not f.contains(rect)for f in frames):continue
                    if hits(outlines,rect,1.2) or hits(labels,rect,1.1) or hits(radius,rect,.65) or hits(bands,rect,.85):continue
                    if any(rect.distance(ob)<3. for ob in fixed_text)or any(rect.distance(s)<2.6 for s in fixed):continue
                    if any(stem.intersects(s) for s in fixed)or any(stem.distance(q)<2. for q in fixed_text):continue
                    letters=hits(labels,stem,.25);dim=hits(bands,stem,.15);rad=hits(radius,stem,.16)
                    if letters and rad or (rad and job.get("clear_rods")):continue
                    cost=math.hypot(dx,dy)*1.3+abs(bend-113.)*.13+.048*stem.length
                    cost+=letters*18.+rad*27.+hits(ticks,stem,.11)*15.+dim*1.2+(side1!=side)*28.
                    cost+=hits(labels,rect,4.)*3.5+hits(radius,rect,3.)*2.
                    options1.append((cost,knee,end,rect,line,bend,dict(radius=rad,dimension=dim,text=letters)))
        need(options1,'no usable slot '+h)
        sets[h]=sorted(options1,key=lambda z:z[0])
    # Resolve neighbours together; the knee, both rows and entire shelf are one unit.
    def incompatible(a,b):
        return a[3].distance(b[3])<4 or a[3].distance(b[4])<1. or a[4].distance(b[3])<1. or a[4].distance(b[4])<.55
    picks={}
    ordered=sorted(sets,key=lambda h:len(sets[h]))
    def solve(todo):
        if not todo:return True
        h=min(todo,key=lambda k:len(todo[k]))
        for q in todo[h]:
            candidates={}
            for k in todo:
                if k==h:continue
                others=[p for p in todo[k] if not incompatible(p,q)]
                if not others:break
                candidates[k]=others
            else:
                picks[h]=q
                if solve(candidates):return True
                del picks[h]
        return False
    need(solve({h:sets[h] for h in ordered}),'no joint layout')
    updates=[];audit=[]
    for h,(score,k,e,rect,stem,bend,inter)in picks.items():
        o=items[h];updates.append(dict(kind='coordinate',h=h,layer=o['Layer'],before=o['g'],knee=inverse(k).tolist(),tail=inverse(e).tolist()))
        audit.append(dict(h=h,knee=k.tolist(),end=e.tolist(),angle=bend,prior=lead_angle(o['g']),crossing=inter,score=score))
    return updates,audit

def spare_leaders(pdf,items,view,bounds):
    """Recover visible adjoining leaders omitted by a model-only scan, in model units."""
    import fitz
    project,inverse=transform(view,bounds)
    emitted=[project(r['g']) for r in items.values() if r.get('ncoord')]
    paths=[];other=[]
    with fitz.open(pdf) as doc:
        need(len(doc)==1,'one sheet per plot')
        for d in doc[0].get_drawings():
            if not d.get('color') or max(d['color'])>.17:continue
            for p in d['items']:
                if p[0]=='l' and math.dist(p[1],p[2])>5*72/25.4:
                    paths.append(np.asarray(p[1:])*25.4/72)
    for s,t in paths:
        if abs(s[1]-t[1])>.08 or not 19.<abs(s[0]-t[0])<46.:continue
        for k,e in [(s,t),(t,s)]:
            adjacent=[q[1-i] for q in paths for i in (0,1) if math.dist(k,q[i])<.09 and abs(q[1-i][1]-k[1])>5]
            if not adjacent:continue
            if any(math.dist(k,g[1])<.45 for g in emitted):continue
            for u in adjacent:
                if any(math.dist(u,g[0])<.45 for g in emitted):continue
                other.append(inverse([u,k,e]).tolist())
    return other

def physical_edges(model,layers):
    lines=[]
    for r in model:
        if r['Layer'] not in layers:continue
        pts=list(r['v'])
        if r['Closed'] and math.dist(pts[-1]['p'],pts[0]['p'])>1.e-7:pts.append(pts[0])
        line=[]
        for p,q in zip(pts,pts[1:]):
            v=np.array(p['p'][:2]);w=np.array(q['p'][:2]);b=p['b']
            if math.dist(v,w)<1e-7:continue
            if not line:line.append(v)
            if abs(b)>1e-9:
                d=w-v;c=(v+w)*.5+np.array([-d[1],d[0]])*(1-b*b)/(4*b)
                sweep=4*math.atan(b);t=math.atan2(*(v-c)[::-1]);r0=math.dist(v,c)
                tt=np.linspace(t,t+sweep,max(3,int(abs(sweep)*math.sqrt(r0/.01))+2))
                line.extend(c+r0*np.c_[np.cos(tt),np.sin(tt)][1:-1])
            line.append(w)
        if line:lines.append(np.array(line))
    return lines

def river_obstacles(items,job,view):
    z=view['CustomScale']
    occupied=[]
    for h,r in items.items():
        if r['Layer']in view['frozen'] or not r['Visible'] or r['IsOff'] or r['IsFrozen']:continue
        if r.get('ncoord') and h in {row['h']for row in job['coordinate_layout']}:continue
        if r.get('tradius'):occupied.append(LineString(np.array(r['g'][1:3])[:,:2]).buffer(.75/z))
        if r.get('ncoord'):occupied.append(LineString(np.array(r['g'])[:,:2]).buffer(.65/z))
        for t in r['tt']:
            occupied.append(box(*t['b']).buffer(2./z))
    return occupied
def radius_station(item,arc,delta_mm,z):
    """Slide the whole radius callout along its own finite arc without changing the measurement."""
    from copy import deepcopy
    m=deepcopy(item);c,r,_,_,_=calc_angle(arc)
    g=np.array(m['g']);axis=g[0,:2];radius=math.dist(axis,g[2,:2])
    need(m.get('tradius') and abs(r-radius)<1e-5 and math.dist(c,axis)<1e-5,'unrelated radius')
    theta=delta_mm/(z*radius)
    rot=np.array([[math.cos(theta),math.sin(theta)],[-math.sin(theta),math.cos(theta)]])
    def turn(p):return axis+(p-axis)@rot
    g[:,:2]=turn(g[:,:2])
    p,q=[np.asarray(arc['angle'][k][:2])-c for k in ('first','last')]
    for anchor in (item['g'][2],g[2]):
        a=anchor[:2]-c
        need(abs(dotangle(p,a)+dotangle(q,a)-dotangle(p,q))<1e-5,'outside measured arc')
    m['g']=g.tolist()
    for t in m['tt']:
        b=np.array(t['b']).reshape(2,2);mid=turn(b.mean(axis=0))
        t['b']=np.r_[mid-(b[1]-b[0])*.5,mid+(b[1]-b[0])*.5].tolist();t['Rotation']+=theta
    return m,dict(kind='radius',h=m['h'],before=item['g'],layer=m['Layer'],rotation=theta,value=radius,mid=g[2].tolist())

def linear_from_paper(request,data,links,views,plots,layers,other):
    """A paper dimension is only a locator. Build a single measured model dimension from its axis."""
    sys.path.insert(0,str(Path(__file__).resolve().parent/'grid_runtime'))
    import grid_plan as gp
    from types import SimpleNamespace
    from continuous_height_bands import band_options
    from road_ink_screen import text_standoff,short_dimension
    rows={r['h']:r for r in data['model']}
    e=rows[request['axis']];i=request['segment']
    need(e['Layer']==request['axis_layer'] and 0<=i<len(e['v'])-1 and abs(e['v'][i]['b'])<1e-10,'straight road axis required')
    a,b=[np.array(p['p'][:2]) for p in e['v'][i:i+2]]
    length=float(np.linalg.norm(b-a));u=unit(b-a);normal=np.array([-u[1],u[0]])
    mid=(a+b)*.5
    vp=views[0];z=vp['CustomScale'];proj,inv=transform(vp,plots[0]['window'])
    toLayout=lambda q:proj(q)*[1,-1]+[plots[0]['window'][0],plots[0]['window'][3]]
    def same(s,t):return min(np.linalg.norm(s-t),np.linalg.norm(s[::-1]-t))<.0001
    grouped=[r for r in links['straights'] if not r['model'] and r['layout']==plots[0]['layout']
             and same(np.array(r['obj']['g'])[:2,:2],toLayout([a,b]))]
    need(len(grouped)==1,'paper witness mismatch or ambiguity')
    p=grouped[0];ob=p['obj']
    need(not p['DimensionText'] and abs(ob['measure']-length*1000)<1.e-4,'override or stale measurement')
    donor=next(k for k in data['annotations'] if k['h']==request['donor'])
    need(donor.get('linear') and donor['Visible'] and donor['IsPlottable'] and donor['Layer']==request['dimension_layer'],'unverified donor')
    need(not any(r.get('linear') and same(np.asarray(r['g'])[:2,:2],np.array([a,b])) for r in data['annotations']),'duplicate model dimension')
    height=float(donor['tt'][0]['height']*z)
    need(height>=3.4999 and abs(height-p['Dimtxt']*p['Dimscale'])<.001,'incompatible scale')
    need(all(v['On'] and v['Locked'] and not v['PerspectiveOn'] and not v['NonRectClipOn'] and
             donor['Layer'] not in v['frozen'] and abs(v['CustomScale']-z)<1e-8 and
             abs(v['TwistAngle']-vp['TwistAngle'])<1e-8 for v in views),'incompatible peer view')
    # Use the same analytical finite edge intersections and paper band as continuous generation.
    parts=[]
    for bd in rows.values():
        if bd['Layer'] not in layers:continue
        vs=bd['v']+([bd['v'][0]] if bd['Closed'] else [])
        for j,(s,t)in enumerate(zip(vs,vs[1:])):
            if math.dist(s['p'],t['p'])>1.e-6:
                parts.append(gp.Part(bd['h'],j,np.array(s['p'][:2]),np.array(t['p'][:2]),s['b']))
    pair=gp.Plan.section_sides(SimpleNamespace(edges=parts),mid,normal)
    width=next(k for k in data['annotations']if k['h']==request['width'])
    need(width.get('tlinear') and None not in pair,'real two-sided cross section required')
    cross=np.array(width['g'])[2:4,:2];st=(cross-a)@u;ts=(cross-a)@normal
    need(min(st)>=-.0001 and max(st)<=length+.0001 and min(ts)<0<max(ts)
         and abs(st[1]-st[0])<.001 and abs(np.linalg.norm(cross[0]-cross[1])-sum(pair))<.002,'association with measured width failed')
    direction=unit(proj(b)-proj(a));reading=direction if direction[0]>=0 else -direction
    angle=(-math.atan2(reading[1],reading[0])-vp['TwistAngle'])%math.tau
    obstacles=list(other)
    for r in data['annotations']:
        if not r['Visible'] or r['Layer'] in vp['frozen'] or not r['IsPlottable'] or r['IsOff'] or r['IsFrozen']:continue
        for t in r['tt']:obstacles.append(label_box(t,proj,z,vp['TwistAngle']))
        if r.get('tlinear'):
            w=proj(r['g']);obstacles.append(frame_box(w[4],unit(w[3]-w[2]),height*2.6,height))
        if r.get('tradius'):obstacles.append(LineString(proj(r['g'][1:3])))
        if r.get('ncoord'):obstacles.append(LineString(proj(r['g'])))
    outlines=[LineString(proj(shape)) for shape in physical_edges(data['model'],layers)]
    ink=sh.STRtree(obstacles)
    def gap(shape):return float(shape.distance(obstacles[ink.nearest(shape)]))
    short=short_dimension(length*z,str(round(length*1000)),height)
    trials=[]
    for sign,edge in zip([1,-1],pair):
        n=normal*sign
        # Start at the first normal band on both sides. No tangent translation for a short span.
        if abs(pair[0]-pair[1])<.001:edge=np.linalg.norm(cross[1]-cross[0])*.5
        off=band_options(height,edge*z,measured_center_offset=2.55)[0][1]
        center=mid+n*off/z
        pos=center+n*text_standoff(height,short)/z
        guide=LineString(proj([a+n*off/z,b+n*off/z]))
        side=float((proj(center)-proj(mid))[0])
        body=frame_box(proj(pos),reading,max(height*2.7,ob['ink'][0]['box'][3]-ob['ink'][0]['box'][1] if abs(reading[1])>.8 else height*3),height)
        label_gap=gap(body)
        within=True
        for view,sheet in zip(views,plots):
            toview=transform(view,sheet['window'])[0]
            center_paper=(np.array(view['paper'][:2])-[sheet['window'][0],sheet['window'][3]])*[1,-1]
            half=np.array([view['Width'],view['Height']])*.5-1.5
            frame=box(*(center_paper-half),*(center_paper+half))
            if not frame.contains(frame_box(toview(pos),reading,height*2.75,height)) or not frame.contains(LineString(toview([a,b]))):within=False
        # A witness may cut the receiving road at a junction. Compare actual
        # encroachment at the two ends separately from text/leader collisions.
        boundary_gap=min(body.distance(s) for s in outlines)
        intrusion=0.
        for s in outlines:
            if body.intersects(s):
                pts=sh.get_coordinates(body.intersection(s))
                intrusion=max(intrusion,max(height*1.35-abs((pts-proj(pos))@reading),default=0.))
        trial=dict(source_intrusion_mm=float(intrusion),edge_clear_mm=boundary_gap,side='left' if side<0 else 'right',offset_mm=off,ink_gap_mm=label_gap,guide_gap_mm=gap(guide),inside=within)
        trial['usable']=bool(within and label_gap>.52 and trial['guide_gap_mm']>.25)
        trials.append((trial,center,pos))
    valid=[r for r in trials if r[0]['usable'] and (not request.get('side') or request['side']==r[0]['side'])]
    need(valid,'no free normal placement '+str([r[0]for r in trials]))
    selected,c,t=max(valid,key=lambda r:(-r[0]['source_intrusion_mm'],min(4.,r[0]['edge_clear_mm']),r[0]['ink_gap_mm']))
    old=np.array(ob['g'])[:,:2];guide0=old[2:4].mean(axis=0)
    note=dict(short=short,stand_off_mm=text_standoff(height,short),prior=ob['h'],axis=e['h'],from_mm=float(np.linalg.norm(old[0]-old[2])),prior_along_mm=abs(float((old[4]-guide0)@unit(old[1]-old[0]))),
              actual_mm=length*1000,choices=[r[0]for r in trials],chosen=selected['side'])
    delta=dict(kind='paper_linear',h=ob['h'],ownerVp=vp['h'],axis=e['h'],segment=i,donor=donor['h'],layer=donor['Layer'],a=a.tolist(),b=b.tolist(),guide=c.tolist(),text=t.tolist(),rotation=angle,scale=1/z,height=height,value=length*1000)
    if short and selected['source_intrusion_mm']>0:
        # Short straight at a T junction. Fit symmetrically between the nearest
        # ink and each end. No font height reduction, tangent shift or mask.
        delta['maxInk']=round(2*(height*1.35-selected['source_intrusion_mm']-.28),3)
        need(delta['maxInk']>0,'insufficient space at junction')
        note['clear_span_mm']=delta['maxInk']
    return delta,note
