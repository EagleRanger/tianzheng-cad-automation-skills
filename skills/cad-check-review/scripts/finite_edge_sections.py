import numpy as np, math
from fit_source_edges import geometry as nativegeo
def evalpt(a,b,t):
    g=nativegeo(a[:2],b[:2],a[2])
    if not g:
        u=b[:2]-a[:2]
        return a[:2]+t*u,u/np.linalg.norm(u)
    c,r,t0,sw=g
    v=t0+sw*t
    return c+r*np.array([math.cos(v),math.sin(v)]),np.sign(sw)*np.array([-math.sin(v),math.cos(v)])
def split(o):
    ar=np.array([[*v['p'],v['bulge']]for v in o['vertices']])
    if o.get('Closed') and np.linalg.norm(ar[0,:2]-ar[-1,:2])>1e-8:ar=np.vstack([ar,ar[0]])
    for i,(a,b) in enumerate(zip(ar,ar[1:])):
        if math.dist(a[:2],b[:2])<1.e-8:continue
        g=nativegeo(a[:2],b[:2],a[2])
        L=abs(g[1]*g[3]) if g else math.dist(a[:2],b[:2])
        yield i,a,b,g,L
def finite_roots(p,u,v,edge,tol=1.e-6):
    """Unit normal p + t*v, finite span a -> b. Tolerance is a length in drawing units."""
    a,b,g=edge
    d=b[:2]-a[:2]; chord=math.hypot(*d)
    if chord<=tol:return []
    if not g or (abs(g[3])<math.pi and .5*chord*abs(math.tan(g[3]/4))<tol*.1):
        den=d@u
        if abs(den)<1e-12*chord:return []
        t=(p-a[:2])@u/den
        if not -tol<=t*chord<=chord+tol:return []
        return [float((a[:2]+min(1.,max(0.,t))*d-p)@v)]
    c,r,s,sw=g
    # Solve the circle equation around the real start point. Avoid r*r minus r*r.
    offset=p-a[:2]
    k=offset@(offset+2*(a[:2]-c));h=(c-p)@v
    det=h*h-k
    if det<0:
        if abs(abs((c-p)@u)-r)>tol:return []
        det=0.
    q=h+math.copysign(math.sqrt(det),h)
    vals=(h,) if det==0 or q==0 else (q,k/q)
    out=[]
    for t in vals:
        X=p+t*v
        if abs(sw)<=math.pi and not -tol*chord <= (X-a[:2])@d <= chord*(chord+tol):continue
        direction=math.copysign(1.,sw)
        angle=(math.atan2(X[1]-c[1],X[0]-c[0])-s)*direction % math.tau
        if angle<=abs(sw) or min(math.dist(X,a[:2]),math.dist(X,b[:2]))<=tol:out.append(float(t))
    return out

def extract_profiles(axes,boundaries,redlines,pitch=.33,limit=6.):
    samples=[];owners=[];records={}
    for h,o in boundaries.items():
        for i,a,b,g,l in split(o):
            records[h,i]=a,b,g
            for f in np.linspace(0,1,max(2,math.ceil(l)+1)):samples.append(evalpt(a,b,f)[0]);owners.append((h,i))
    import shapely as sh
    idx=sh.STRtree(sh.points(np.asarray(samples)));data=[];gaps=[]
    red=[(h,i,(a,b,g))for h,o in redlines.items()for i,a,b,g,l in split(o)]
    for h,o in axes.items():
        prev=None;sta=0
        for i,a,b,g,l in split(o):
            if prev is not None:
                shift=math.degrees(math.acos(float(np.clip(prev@evalpt(a,b,0)[1],-1,1))))
                if shift>.01:gaps.append(dict(axis=h,segment=i,at=a[:2].tolist(),deg=round(shift,5)))
            prev=evalpt(a,b,1)[1]
            n=max(3,math.ceil(l/pitch))
            for fraction in (np.arange(n)+.5)/n:
                p,u=evalpt(a,b,fraction);v=np.array([-u[1],u[0]])
                near=sorted(set(owners[t]for t in idx.query(sh.Point(p),predicate='dwithin',distance=limit+.51)))
                hits=sorted([(q,k)for k in near for q in finite_roots(p,u,v,records[k])if .01<=abs(q)<limit])
                L=next(((q,k)for q,k in hits if q>0),None);R=next(((-q,k)for q,k in reversed(hits)if q<0),None)
                border=sorted([(abs(q),q,k,j)for k,j,e in red for q in finite_roots(p,u,v,e) if abs(q)<limit])
                data.append(dict(axis=h,segment=i,sta=round(sta+fraction*l,4),xy=p.tolist(),normal=v.tolist(),left=L,right=R,red=border[0]if border else None))
            sta+=l
    return data,gaps

def rebuild(plan,sources,paths,roots):
    # A changed drawing invalidates the measured sections, never the control roles.
    import shapely as sh
    import linked_sheet_audit as audit
    from linked_annotation_audit import DIM
    cfg=plan['road_binding']
    red={k:sources[k]for k in cfg['redlines']}
    sides={k:o for k,o in sources.items()if o['type']=='PL' and o['Visible'] and o['Layer']in cfg['edge_layers']}
    if not sides or not red:raise ValueError('缺实边或范围线')
    axes={k:sources[k]for k in paths};lines={k:audit.model_shape(o)for k,o in axes.items()}
    if set(axes)!=set(cfg['widths_m']):raise ValueError('当前轴线与已核角色不一致')
    sections=[];turns=[]
    bounds={k:audit.model_shape(o).envelope for k,o in {**sides,**red}.items()}
    for k,line in lines.items():
        side={b:x for b,x in sides.items() if sh.box(*line.bounds).distance(bounds[b])<7}
        fence={h:o for h,o in red.items() if sh.box(*line.bounds).distance(bounds[h])<7}
        if not side or not fence:raise ValueError('核道路与范围归属 '+k)
        rows,changes=extract_profiles({k:axes[k]},side,fence)
        sections+=rows;turns+=changes
    widths=[]
    for h,o in roots.items():
        if o['rx']!=DIM or len(o['grips'])!=5:continue
        seg=sh.LineString([g[:2]for g in o['grips'][2:4]])
        if seg.length<.01:continue
        for k,line in lines.items():
            target=cfg['widths_m'][k]
            if target and abs(target-seg.length)<.004 and seg.centroid.distance(line)<.002 and seg.distance(line)<.0005:
                widths.append(dict(handle=h,axis=k))
    return dict(drawing_sha256=plan['dwg_sha256'],stations=sections,turns=turns,width_controls=widths)
