"""Bind plaza returns to finite physical road edges before laying out dimensions."""
import math
from pathlib import Path
import sys
import numpy as np
from layout_policy import need, calc_angle, unit
from dimension_coverage import shared_edge_omissions

TOL=1.e-5  # model metres, computed circle/endpoint tolerance, not a drawing simplification

def pieces(line):
    sys.path.insert(0,str(Path(__file__).parent/'grid_runtime'))
    from grid_plan import Part
    vv=line['v']+([line['v'][0]] if line['Closed'] else [])
    return [Part(line['h'],i,np.array(a['p'][:2]),np.array(b['p'][:2]),a['b'])
            for i,(a,b) in enumerate(zip(vv,vv[1:])) if math.dist(a['p'],b['p'])>1.e-8]

def radians(x):
    return math.atan2(x[1],x[0])

def interval(lower,upper,same_circle=True):
    """Continuous angular interval of upper, in lower's own directed parameter.
    Mirror direction and wrapping at 0 do not imply coverage."""
    if not lower.angle or not upper.angle:return None
    if math.dist(lower.c,upper.c)>TOL or (same_circle and abs(lower.r-upper.r)>TOL):return None
    t=radians(lower.a-lower.c)
    start=math.remainder(radians(upper.a-upper.c)-t,math.tau)
    sweep=lower.sweep
    slop=TOL/lower.length
    spans=[]
    for turns in [-1,0,1]:
        u=start+math.tau*turns
        a,b=sorted((u/sweep,(u+upper.sweep)/sweep))
        if a>=1 or b<=0:continue
        spans.append((0. if a<slop else a,1. if b>1-slop else b))
    return max(spans,key=lambda row:row[1]-row[0],default=None)

def contains(arc,point):
    path=math.remainder(radians(point-arc.c)-radians(arc.a-arc.c),math.tau)
    return (abs(np.linalg.norm(point-arc.c)-arc.r)<=TOL and
            any(-TOL/arc.length<=(path+t)/arc.sweep<=1+TOL/arc.length for t in [-math.tau,0.,math.tau]))

def bind(arc,items):
    angles=[];radii=[]
    for h,o in items.items():
        if o.get('angle'):
            a=o['angle'];p=np.array([a['first'][:2],a['last'][:2]]);expected=np.array([arc.a,arc.b])
            if (math.dist(a['center'][:2],arc.c)<TOL and abs(a['Measurement']-abs(arc.sweep))<1.e-6 and
                min(np.linalg.norm(p-expected),np.linalg.norm(p[::-1]-expected))<TOL):angles.append(h)
        elif o.get('tradius'):
            pts=np.asarray(o['g'])[:,:2]
            if math.dist(pts[0],arc.c)<TOL and contains(arc,pts[2]):radii.append(h)
    return angles,radii

def feature(e):
    return dict(source=e.src,segment=e.i,circle_xy_radius=[*map(float,e.c),float(e.r)])

def qualify(spec,native,projected,view,code,inventory):
    need(inventory['sha256']==native['sha256'] and not inventory['errors'],'need current draw order')
    model={o['h']:o for o in native['model']};actual={o['h']:o for o in inventory['rows']}
    order={h:i for i,h in enumerate(inventory['order'])}
    layer=spec['dimension_layer']
    def live(r):
        return r['Visible'] and r['IsPlottable'] and not (r['IsOff'] or r['IsFrozen']) and r['layer'] not in view['frozen']
    def registered(role):
        e=model[spec[role]]
        need(e['Layer']==spec[role+'_layer'] and live(actual[e['h']]),'inactive boundary '+e['h'])
        return pieces(e)
    axis=registered('axis');plaza=registered('plaza');curb=registered('edge')
    need(model[spec['plaza']]['Closed'] and len({spec[k]for k in ['plaza','edge','axis']})==3,'ambiguous boundary roles')
    for k in (spec['axis'],spec['edge'],spec['plaza']):
        need(actual[k]['layer']==model[k]['Layer'],'mismatched physical layer')
    items={q['h']:q for q in native['annotations'] if q['Layer']==layer and q['Visible'] and q['IsPlottable'] and not (q['IsOff'] or q['IsFrozen']) and q['h'] in actual and live(actual[q['h']])}
    need(spec['width'] in items,'missing visible width')
    width=items[spec['width']]
    need(width.get('tlinear') and len(width['g'])==5,'missing measured width')
    ends=np.asarray(width['g'])[2:4,:2];half=float(np.linalg.norm(ends[1]-ends[0]))/2
    need(half>0 and abs(half*2-spec['width_m'])<TOL,'unverified width')
    datum=ends.mean(axis=0)
    need(any(e.angle and contains(e,datum) and abs(np.dot(unit(datum-e.c),unit(ends[0]-datum)))>.99999 for e in axis),'width station off source')
    need(all(any((f.angle and contains(f,p)) or (not f.angle and abs(math.dist(f.a,p)+math.dist(p,f.b)-f.length)<1e-8) for f in curb)for p in ends),'width not on surveyed edges')
    source=[];tasks=[];records=[];ops=[];mapping={}
    need(spec.get('sheet')==code and view['h'] in {v['h']for v in inventory['viewLayers']},'unregistered view')
    if not spec.get('returns_only'):raise ValueError('plaza joint responsibility not confirmed')
    roles=('included_angle_deg','radius')
    keep=set(spec.get('independent',[]))
    for e in plaza:
        if not e.angle:continue
        f=feature(e);f['shared_edge_coverage']=[];source.append(f)
        if e.i in keep:continue
        for u in curb:
            span=interval(e,u)
            if span is None or order[u.src]<=order[e.src]:continue
            routes=[t for t in axis if t.angle and abs(abs(t.r-u.r)-half)<TOL and interval(e,t,False)==(0.,1.)]
            if len(routes)!=1:continue
            road=routes[0];aa,rr=bind(road,items)
            if len(aa)!=1 or len(rr)!=1:continue
            # At least one real station at the end of the registered road section,
            # or the entire edge already measured. Same radius alone is insufficient.
            if min(abs(np.linalg.norm(x-y)-half) for x in (e.a,e.b)for y in (road.a,road.b))>TOL:continue
            if not all(projected(x)for x in (e.a,e.b,road.a,road.b)):continue
            source.append(feature(u))
            for role in roles:
                tasks.extend([(code,o.src,str(o.i),role)for o in (u,e)])
                f['shared_edge_coverage'].append(dict(view=code,role=role,independent_control=False,
                      boundary_evidence=[e.src,u.src],visible_order_evidence=[order[e.src],order[u.src]],
                      source_precision=TOL,upper_controls=[dict(source=u.src,segment=u.i,projected_range=span)]))
            mapping[e.i]=(road,aa[0],rr[0])
    result=shared_edge_omissions(tasks,source)
    for e in plaza:
        if not all((code,e.src,str(e.i),r) in result for r in roles):continue
        road,ang,rad=mapping[e.i]
        aa,rr=bind(e,items)
        need(len(aa)==len(rr)<=1,'ambiguous plaza dimension pair')
        ids=aa+rr
        for a,r in [(ang,rad)]+list(zip(aa,rr)):
            need(items[a]['tt'] and items[r]['tt'],'missing glyphs')
            dim=items[a]['angle']
            expected=round(math.dist(dim['first'],dim['center'])*1000)
            need(items[r]['tt'][0]['s'].strip()=='R'+str(expected),'mismatched radius text')
            need(items[a]['tt'][0]['s'].strip()==f"{math.degrees(dim['Measurement']):.2f}°",'mismatched angular text')
        records.append(dict(source=e.src,segment=e.i,edge=spec['edge'],edge_segments=[int(q[2]) for q in result[code,e.src,str(e.i),roles[0]]],
             length_m=float(e.length),radius_m=float(e.r),sweep_deg=math.degrees(abs(e.sweep)),
             main=road.src,road_segment=road.i,controls=[ang,rad,spec['width']],redundant=ids))
        for key in ids:
            m=items[key];ops.append(dict(kind='shared_arc',h=key,layer=layer,before=m['g'],axis=road.src,segment=road.i,
                handles=[ang,rad,spec['width']],value=float(abs(e.sweep) if m['angle'] else e.r)))
    need(not set(q['h'] for q in ops).intersection(h for q in records for h in q['controls']),'would remove primary controls')
    return ops,records

def layout_groups(spec,native,view,records):
    """Choose a signed common offset only for the affected external contour.
    A real terminal road arc joins its neighbour instead of disappearing."""
    items={r['h']:r for r in native['annotations'] if r['Visible'] and not r['IsOff'] and not r['IsFrozen']
           and r['Layer']==spec['dimension_layer'] and r['Layer'] not in view['frozen']}
    model={o['h']:o for o in native['model']}
    angles=[];flips=[];stations=[]
    z=view['CustomScale']
    limits=spec.get('band_range_mm')
    def role(e):
        a,r=bind(e,items)
        need(len(a)==len(r)==1,'independent contour needs a unique angle and radius')
        return a[0],r[0]
    def run(keys,ref,**kwargs):
        need(limits and len(limits)==2,'need a calibrated range of offsets')
        return dict(run=keys,reference=ref,minimum_mm=limits[0],maximum_mm=limits[1],**kwargs)
    if spec.get('align_terminal'):
        path=pieces(model[spec['axis']])
        need(spec['align_terminal'] in ('start','end') and not model[spec['axis']]['Closed'] and len(path)>=2,'select an open terminal')
        start=spec['align_terminal']=='start'
        tip,neighbour=(path[0],path[1]) if start else (path[-1],path[-2])
        need(tip.angle and neighbour.angle and tip.tan(0 if not start else 1)@neighbour.tan(1 if not start else 0)>1.-1.e-9,'not a tangent terminal')
        h,rh=role(tip);ref,_=role(neighbour)
        centre,radius,_,old,gap=calc_angle(items[h])
        refcentre,_,_,offset,_=calc_angle(items[ref])
        vertex=tip.b if start else tip.a
        d=unit(vertex-centre);normal=unit(vertex-refcentre)
        if float((d*old)@(normal*offset))<0:
            angles.append(run([h],ref,opposite_body=True,same_normal=True))
            g=np.array(items[rh]['g'])[:,:2]
            if float((g[1]-g[2])@(d*old))>0:flips.append(dict(h=rh,angle=h))
    if records and spec.get('outer_reference'):
        # Cut the closed loop on a proved common segment. Order remaining
        # consecutive perimeter pieces by source topology, never by label.
        excluded={q['segment']for q in records}|set(spec.get('independent',[]))
        contour=pieces(model[spec['plaza']])
        i=next(i for i,e in enumerate(contour)if e.i in excluded)
        batch=[]
        for e in contour[i+1:]+contour[:i+1]:
            if e.i in excluded or not e.angle:
                if batch:angles.append(run(batch,spec['outer_reference'],outward=batch))
                batch=[]
                continue
            h,rh=role(e);batch.append(h)
            if not spec.get('center_radius'):continue
            # Only move a rod formerly crowded against one end of this arc.
            a,b,c=np.array(items[rh]['g'])[:3,:2]
            tip=unit(c-a);mid=unit(unit(e.a-e.c)+unit(e.b-e.c))
            theta=math.atan2(tip[0]*mid[1]-tip[1]*mid[0],tip@mid)
            if abs(theta)>.05*abs(e.sweep):
                stations.append(dict(h=rh,arc=h,step_mm=float(theta*e.r*z)))
    return angles,flips,stations

def fit_ends(request,data,items,view,sheet,prior):
    """Use real ink gaps from the project's print rule; do not move a satisfactory angle."""
    import layout_policy as lp
    from road_ink_screen import _text_paths,paths_mm,_gap
    from dimension_line_support import _segments
    from shapely.geometry import box, LineString
    import fitz
    level=request['minimum_mm']
    proj,inv=lp.transform(view,sheet['window']);z=view['CustomScale']
    with fitz.open(prior) as doc:paths=paths_mm(doc[0],_segments)
    centers=np.array([(u.min(axis=(0,1))+u.max(axis=(0,1)))*.5 for i,u,w in paths])
    frame_center=(np.array(view['paper'][:2])-[sheet['window'][0],sheet['window'][3]])*[1,-1]
    half=np.array([view['Width'],view['Height']])*.5-2.
    frame=box(*(frame_center-half),*(frame_center+half))
    edits=[];evidence=[]
    for pair in request['pairs']:
        r,arc=[items[k]for k in pair]
        need(all(obj['Visible'] and obj['Layer']not in view['frozen'] and obj['IsPlottable'] and not(obj['IsFrozen']or obj['IsOff']) for obj in (r,arc)),'inactive radius')
        orig,mark=[_text_paths(m['tt'][0],proj,z,paths,centers)for m in (r,arc)]
        need(orig and mark,'unreadable native print')
        gap=float(_gap(orig[0],mark[0])-orig[1]-mark[1])
        if gap>=level:continue
        g=proj(r['g']);aim=unit(g[1]-g[2]);length=float(np.linalg.norm(g[1]-g[2]))
        text=orig[0].reshape(-1,2)
        W=float(np.ptp(text@aim));H=r['tt'][0]['Height']*z
        inner=lp.label_box(arc['tt'][0],proj,z,view['TwistAngle'])
        nearby=[]
        for h,o in items.items():
            if h in pair or o['Layer'] in view['frozen'] or not o['Visible']:continue
            for t in o['tt']:
                shape=lp.label_box(t,proj,z,view['TwistAngle'])
                if shape.distance(inner)<length+30:nearby.append(shape)
            if o.get('ncoord'):nearby.append(LineString(proj(o['g'])))
        # First seat the text flush at the free end. Sample on the same finite
        # arc only if the paper window or another printed letter prevents it.
        options=[]
        for step in [0.]+[i*s*.5 for i in range(1,41) for s in (-1,1)]:
            try:probe,op=lp.radius_station(r,arc,step,z)
            except ValueError:continue
            _,end,arrow,_=proj(probe['g']);u=unit(end-arrow)
            sign=1 if u[0]>=0 else -1
            normal=np.array([u[1],-u[0]])*sign
            for distance in dict.fromkeys([length,*[length+i for i in range(-10,9)]]):
                if distance<W+H:continue
                foot=arrow+u*distance
                glyph=lp.frame_box(foot-u*.5*W+normal*.68*H,u,W,H)
                line=LineString([arrow,foot])
                if not frame.covers(glyph) or not frame.covers(line):continue
                if glyph.distance(inner)<level+.55:continue
                if any(glyph.distance(t)<1.5 or line.distance(t)<.4 for t in nearby):continue
                extra=abs(length-distance)
                cost=abs(step)*1.6+extra
                options.append((cost,dict(op,kind='radius_end',tail=inv(foot).tolist(),normal=sign),step,distance))
                if cost==0:break
            if options and options[0][0]==0:break
        need(options,'no clear end on finite arc '+pair[0])
        _,operation,step,dist=min(options,key=lambda x:x[0])
        edits.append(operation);evidence.append(dict(h=r['h'],prior_mm=gap,station_delta_mm=step,length_mm=dist))
    return edits,evidence

def printed_spacing(native,proof,case,report):
    """Measure actual nearest radius and degree glyphs, never include leaders."""
    import fitz
    from dimension_line_support import _segments
    from road_ink_screen import _text_paths,paths_mm,_gap
    from layout_policy import transform
    k=case['sheet']
    sheet,view=next((s,v)for s,v in zip(native['plots'],native['view'],strict=True)if s['code']==k)
    proj,_=transform(view,sheet['window'])
    proj.twist=view['TwistAngle']
    rows=report['ink_review'][k]['radius_end_offsets']
    selected={m['handle'] for m in rows}
    p=next(p for p in proof['pages'] if p['code']==k)
    with fitz.open(p['file'])as f:paths=paths_mm(f[0],_segments)
    centers=np.array([(u.min(axis=(0,1))+u.max(axis=(0,1)))*.5 for i,u,w in paths])
    angles={};radii={}
    for m in native['annotations']:
        if not (m['Visible'] and not m['IsFrozen'] and not m['IsOff'] and m['IsPlottable']) or m['Layer'] in view['frozen']:continue
        if not(m['angle'] or m['h'] in selected) or len(m['tt'])!=1:continue
        text=m['tt'][0]
        ink=_text_paths(text,proj,view['CustomScale'],paths,centers)
        if ink is not None:(angles if m['angle'] else radii)[m['h']]=(ink,text['s'])
    need(selected and selected==radii.keys() and angles,'missing radius/angle ink in print')
    out=[]
    for h,(r,label) in radii.items():
        value,other,txt=min((float(_gap(r[0],a[0])-r[1]-a[1]),key,t)for key,(a,t)in angles.items())
        out.append(dict(sheet=k,h=h,text=label,other=other,angle=txt,mm=round(value,4),ok=bool(value>=case['minimum_mm'])))
    return out
