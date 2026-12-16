"""One visible material edge per directed run. No design width or inferred geometry."""
import json,hashlib,math,argparse
from pathlib import Path
import cv2
import numpy as np
import fit_source_edges as geom

def normals(guide):
    g=np.asarray(guide,float)
    if g.ndim!=2 or g.shape[1]!=2 or len(g)<3 or not np.isfinite(g).all():raise ValueError("invalid guide")
    s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(g,axis=0),axis=1))]
    if min(np.diff(s))<1e-6 or s[-1]<6:raise ValueError("guide must be directed and nondegenerate")
    t=np.linspace(0,s[-1],1+int(math.ceil(s[-1])))
    def at(a):return np.column_stack([np.interp(a,s,x)for x in g.T])
    tang=at(t+9)-at(t-9)
    if min(np.linalg.norm(tang,axis=1))<1.:raise ValueError("split guide at reversal")
    n=np.c_[-tang[:,1],tang[:,0]]/np.linalg.norm(tang,axis=1)[:,None]
    return at(t),n,np.interp(t,s,np.arange(len(g)))

def chunks(mask):
    return list(zip(np.flatnonzero(np.diff(np.r_[0,mask,0])==1),np.flatnonzero(np.diff(np.r_[0,mask,0])==-1)))

def observe(image,orig,vec,search_px):
    """Score the first persistent material transition, including shaded pavement."""
    r=np.arange(-2,search_px+3.1,.25)
    loc=orig[:,None,:]+r[None,:,None]*vec[:,None,:]
    col=cv2.remap(image,loc.astype(np.float32),None,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE).astype(float)
    b,g,a=col.transpose(2,0,1)
    # Light neutral pavement has low chroma. Vegetation is less blue than the road.
    likelihood=np.minimum.reduce([(b-138)/41,(41-a+b)/18,(33-g+b)/15,(a-g+15)/15,(49-b+a)/22])
    prob=np.clip(.5+.5*likelihood,0,1)
    ids=np.arange(12,len(r)-12)
    def slab(q,left,right):
        avg=np.cumsum(q,axis=1)
        return (avg[:,ids+right]-avg[:,ids+left])/(right-left)
    inside=slab(prob,-11,-2);outside=slab(prob,1,10)
    jump=prob[:,ids-2]-prob[:,ids+2]
    grad=(b[:,ids-2]-b[:,ids+2])*.01
    valid=(inside>.59)&(outside<.36)&(jump>.03)
    valid&=(loc[:,ids,:]>2).all(axis=2)&(loc[:,ids,:]<np.array(image.shape[1::-1])-3).all(axis=2)
    red=slab((a>g+70).astype(float),-4,7)>.12
    # Where the road ends against a red stroke, accept only its road-facing frontier,
    # never a line inside continuous road. Test the far side and disclose proximity.
    tail=b[:,np.minimum(ids+18,b.shape[1]-1)]
    valid &= (~red)|((tail<156)&(inside>.88)&(slab(b,-10,-2)>161))
    score=np.where(valid,.6*(inside-outside)+.22*jump+.18*np.clip(grad,-1,1)-.005*r[ids],-10)
    peak=np.argmax(score,axis=1)
    rows=np.arange(len(orig))
    good=score[rows,peak]>.35
    best=ids[peak]
    # Preserve the original contrast sample, with red-adjacent points flagged.
    cut=r[best]
    reliable=good.copy()
    x=cut[good]
    if not len(x):return orig.copy(),good,cut,good.copy()
    median=np.median(x)
    typical=max(5.5,4*np.median(abs(x-median)))
    reliable&=np.abs(cut-median)<=typical+1.0
    for i,v in enumerate(cut):
        if not good[i]:continue
        sl=slice(max(0,i-7),i+8)
        nb=cut[sl][good[sl]]
        if len(nb)<min(4,len(cut[sl])) or abs(v-np.median(nb))>2.3:reliable[i]=False
    # A canopy / the flare into a side road appears as a short, steep
    # excursion on a survey normal. Keep the observation out of the fit.
    for i in np.flatnonzero(reliable):
        sl=slice(max(0,i-14),i+15)
        nb=cut[sl][good[sl]]
        if len(nb)>8 and abs(cut[i]-np.median(nb))>1.65:reliable[i]=False
    # Remove single-pixel flecks, never fill an absent edge using its opposite.
    for a0,b0 in chunks(reliable):
        if b0-a0<3:reliable[a0:b0]=False
    return orig+cut[:,None]*vec,reliable,cut,red[rows,peak]
def pick(image,guide,sign=0,search=24):
    base,n,t=normals(guide)
    sides={}
    for k in ((sign,) if sign else (-1,1)):
        pts,ok,d,red=observe(image,base,n*k,search)
        jump=np.sum(np.maximum(abs(np.diff(d[ok]))-.75,0))
        merit=ok.sum()-3*jump
        sides[k]=(merit,pts,ok,d,red)
    if not sign:
        sign=max(sides,key=lambda k:sides[k][0])
        if sides[-1][0]>=sides[sign][0]-.01*len(t):sign=-1
    _,pts,ok,d,red=sides[sign]
    return sign,pts,ok,d,t,red
def spans(ok,max_gap=9,min_n=8):
    active=np.flatnonzero(ok)
    return [s for s in np.split(active,np.where(np.diff(active)>max_gap+1)[0]+1) if len(s)>=min_n]
def solve_run(raw,alert,res):
    """Tangent chain, with every endpoint fixed. Adjust curvature, never the evidence."""
    p=np.array(raw,float);start=p[0].copy();p-=start
    # A short smoothing window only assigns arc length, never measures error.
    w=min(4,(len(p)-1)//4)
    sm=np.array([np.mean(p[max(0,i-w):i+w+1],axis=0) for i in range(len(p))])
    sm[:w]=p[:w];sm[-w:]=p[-w:]
    def length(q):return np.hypot(q[:,0],q[:,1])
    arc=np.r_[0.,np.cumsum(length(np.diff(sm,axis=0)))]
    if arc[-1]<res*3:raise ValueError("unstable short source")
    chord=np.r_[0.,np.cumsum(length(np.diff(p,axis=0)))]
    arc=(arc*.9+chord*(arc[-1]/chord[-1])*.1)
    src=p[:,0]+1j*p[:,1];end=src[-1]
    def approx(t,knot,beta):
        L=np.diff(knot);turn=beta[1:]-beta[:-1]
        dz=L*np.sinc(turn/(2*np.pi))*np.exp(1j*(beta[:-1]+turn*.5))
        z=np.r_[0.,np.cumsum(dz)]
        i=np.clip(np.searchsorted(knot,t)-1,0,len(knot)-2)
        dl=t-knot[i];a=dl*turn[i]/L[i];rot=end/z[-1]
        mid=z[i]+dl*np.sinc(a/(2*np.pi))*np.exp(1j*(beta[i]+a*.5))
        return mid*rot,z*rot,turn,beta[i]+a+np.angle(rot)
    # Constant-curvature runs first. The output does not gain vertices at every sample.
    ids=[0,len(p)-1]
    def candidate(ids):
        count=len(ids)-1
        knot=arc[ids];v=np.diff(src[ids]);tang=np.unwrap(np.angle(v))
        beta=np.r_[tang[0],(tang[1:]+tang[:-1])/2,tang[-1]]
        t=arc.copy()
        for _ in range(11):
            est,z,turn,th=approx(t,knot,beta)
            # Re-project in local tangent direction, then fit perpendicular errors.
            t=np.clip(t+((src-est)*np.exp(-1j*th)).real,0,arc[-1])
            est,z,turn,th=approx(t,knot,beta)
            normal=np.exp(-1j*th)
            d=((est-src)*normal).imag
            jac=np.column_stack([((approx(t,knot,beta+h)[0]-est)*normal).imag/1e-6 for h in np.eye(len(beta))*1e-6])
            weights=np.minimum(1.,(alert*.65)/np.maximum(abs(d),1e-9))
            M=jac.T*weights
            # Penalise curvature jumps. This term vanishes on a single true arc.
            F=np.diff(np.eye(len(beta)),axis=0)/np.diff(knot)[:,None]
            reg=np.diff(F,axis=0)
            smooth=.65*(reg.T@reg)
            step=np.linalg.solve(M@jac+smooth+np.eye(len(beta))*.012,-M@d-smooth@beta)
            beta+=step*min(1.,.5/max(.001,np.max(abs(step))))
            if max(abs(step))<1e-6:break
        # Move free supports on the edge, not in unconstrained XY.
        for cycle in range(5 if len(ids)>2 else 0):
            est,z,turn,th=approx(t,knot,beta)
            t=np.clip(t+((src-est)*np.exp(-1j*th)).real,0,arc[-1])
            est,z,turn,th=approx(t,knot,beta)
            normal=np.exp(-1j*th)
            d=((est-src)*normal).imag
            bumps=np.eye(len(beta))*1.e-5
            jac=np.column_stack([((approx(t,knot,beta+h)[0]-est)*normal).imag/1e-5 for h in bumps]+
                                [((approx(t,knot+h,beta)[0]-est)*normal).imag/1e-5 for h in bumps[1:-1]])
            weights=1.+np.minimum(abs(d)/(.5*alert),3)**2
            M=jac.T*weights
            F=np.diff(np.eye(len(beta)),axis=0)/np.diff(knot)[:,None]
            reg=np.diff(F,axis=0)
            smooth=np.zeros((jac.shape[1],)*2);smooth[:len(beta),:len(beta)]=.7*(reg.T@reg)
            step=np.linalg.solve(M@jac+smooth+np.eye(jac.shape[1])*.004,-M@d-smooth@np.r_[beta,knot[1:-1]])
            factor=min(1.,.25/max(.001,np.max(abs(step[:len(beta)]))),.18/np.max(abs(step[len(beta):])/np.minimum(np.diff(knot)[:-1],np.diff(knot)[1:])+1e-10))
            knot[1:-1]+=step[len(beta):]*factor
            beta+=step[:len(beta)]*factor
        est,z,turn,th=approx(t,knot,beta)
        d=abs(((est-src)*np.exp(-1j*th)).imag)
        # Consolidate imperceptible bow into true lines using a shared heading.
        # Project neighbours too: forcing a single bulge to zero would break G1.
        if count>1 and max(d)<alert:
            flat=(np.abs(np.diff(z)*np.tan(turn/4))*.5)<res*.5
            if np.any(flat):
                groups=np.r_[0,(~flat).cumsum()]
                proj=np.eye(int(groups[-1])+1)[groups]
                trial=proj@((proj.T@beta)/proj.sum(axis=0))
                for _ in range(4):
                    est0,z0,turn0,th0=approx(t,knot,trial)
                    n0=np.exp(-1j*th0)
                    J=np.column_stack([((approx(t,knot,trial+eps)[0]-est0)*n0).imag/1e-6 for eps in proj.T*1e-6])
                    dx=np.linalg.lstsq(J,((src-est0)*n0).imag,rcond=1e-6)[0]
                    trial+=proj@dx
                est0,z0,turn0,th0=approx(t,knot,trial)
                if max(abs(est0-src))<=min(alert*.8,max(abs(est-src))+.25*res):
                    est,z,turn,th=est0,z0,turn0,th0
        pts=[[float(x.real),float(x.imag),float(math.tan(a/4))]for x,a in zip(z,np.r_[turn,0.])]
        if count==1 and max(abs(np.imag(src*np.exp(-1j*np.angle(end)))))<res*.75:
            pts[0][2]=0
        peaks=np.abs(est-src) if count!=1 or pts[0][2] else abs(np.imag(src*np.exp(-1j*np.angle(end))))
        valid=np.max(abs(turn))<np.pi and min(np.diff(t))>-res
        return float(max(peaks)) if valid else math.inf,pts,peaks
    best=None
    for count in range(1,min(28,max(3,len(p)//6))+1):
        knot=arc[ids]
        peak,pts,d=candidate(ids)
        if np.isfinite(peak) and (best is None or peak<best[0]):
            best=(peak,pts,ids.copy())
        if peak<=alert*.77:break
        # Split at the largest persistent local miss, not a single blot.
        heat=np.convolve(d,np.ones(7)/7,'same')
        left=np.min(abs(arc[:,None]-knot),axis=1)
        heat*=np.minimum(1,left/4.0)
        heat[left<max(1.75,res*10)]=0.
        m=int(heat.argmax())
        if not heat[m] or m in ids:break
        ids.append(m);ids.sort()
    if best is None:raise ValueError('no simple chain')
    peak,pts,ids=best
    # Try removing each non-control joint, keeping the stricter residual budget.
    while len(ids)>2:
        tests=[]
        for ii in range(1,len(ids)-1):
            trial=ids[:ii]+ids[ii+1:]
            er,shape,dst=candidate(trial)
            if er<=min(max(peak+.025*alert,.7*alert),.79*alert):
                tests.append((er,ii,shape,trial))
        if not tests:break
        peak,_,pts,ids=min(tests)
    return [[x+start[0],y+start[1],z]for x,y,z in geom.merge_cocircular(pts)]

def check_simple(xy):
    # Spatial buckets keep this linear on a normal road. Check non-neighbour
    # segments on the same tessellation used for the reverse test.
    y=xy-xy[0]
    width=max(.001,np.linalg.norm(np.diff(y,axis=0),axis=1).max()*2)
    bins={}
    def cross(u,v):return u[0]*v[1]-u[1]*v[0]
    for i,(a,b) in enumerate(zip(y,y[1:])):
        lo=np.minimum(a,b);hi=np.maximum(a,b)
        x0,y0=np.floor(lo/width).astype(int)
        x1,y1=np.floor(hi/width).astype(int)
        for ix in range(x0,x1+1):
            for iy in range(y0,y1+1):
                hits=bins.setdefault((ix,iy),[])
                for j in hits:
                    if j+1==i:continue
                    c,d=y[j],y[j+1]
                    if (hi<np.minimum(c,d)).any() or (lo>np.maximum(c,d)).any():continue
                    if cross(b-a,c-a)*cross(b-a,d-a)<=0 and cross(d-c,a-c)*cross(d-c,b-c)<=0:
                        raise ValueError('self intersection')
                hits.append(i)

def project(points,curve):
    """Distances and stations on a finite sampled curve in bounded memory."""
    a=curve[:-1];b=curve[1:]-a
    l=np.hypot(b[:,0],b[:,1])
    if min(l)<1e-10:raise ValueError("zero length reference")
    best=[];at=[]
    # Keep independent check stations, including both ends of every run.
    for j in range(0,len(points),64):
        x=points[j:j+64,0,None]-a[:,0];y=points[j:j+64,1,None]-a[:,1]
        t=np.clip((x*b[:,0]+y*b[:,1])/(l*l),0.,1.)
        d=(x-t*b[:,0])**2+(y-t*b[:,1])**2
        i=d.argmin(1);rows=np.arange(len(i))
        best.extend(np.sqrt(d[rows,i]));at.extend(i+t[rows,i])
    return np.asarray(best),np.asarray(at)

def verify(v,raw,samples,tol):
    # Each measured location is tested against its own side, including
    # alternate stations withheld from fitting. No drawn chord across a gap
    # is allowed to stand in for an observation.
    curve=geom.dense(v,step=.035,sag=.0008)
    check_simple(curve)
    errors,order=project(raw,curve)
    if np.min(np.diff(order))<-.02:raise ValueError('source order reversed or ambiguous')
    reverse=[]
    for part in np.split(np.arange(len(samples)),np.flatnonzero(np.diff(samples)>1)+1):
        if len(part)<2:continue
        cut=curve[math.ceil(order[part[0]]):math.floor(order[part[-1]])+1]
        if len(cut):reverse.append(geom.distances_to_polyline(cut,raw[part]))
    if not reverse:raise ValueError('no adjacent visible points')
    joints=[abs(geom.wrap(geom.end_angles(v[i-1:i+1])[1]-geom.end_angles(v[i:i+2])[0])) for i in range(1,len(v)-1)]
    if max(joints,default=0)>1e-6:raise ValueError('non-tangent join')
    withheld=errors[1:-1:2]
    return dict(visible=len(samples),held_count=len(withheld),held_max_m=float(max(withheld)),
                peak_sample=int(samples[np.argmax(errors)]),peak_m=float(max(errors)),p90_m=float(np.percentile(errors,90)),
                reverse_sampled_m=float(max(reverse)),max_joint_rad=max(joints,default=0),
                within_screen=bool(max(errors)+.0008<=tol and max(reverse)+.0183<=tol))

def trace(image,matrix,origin,run,tol):
    name=run['id'];side=run.get('side','auto')
    if side not in ('auto','left','right'):raise ValueError('use left/right in the direction of the pixel guide')
    search=int(run.get('search_px',24));max_gap=int(run.get('bridge_px',0))
    if not 6<=search<=100 or not 0<=max_gap<=9:raise ValueError('invalid search or short gap limit')
    g=run['guide']
    if np.any(np.asarray(g)<0) or np.any(np.asarray(g)>=np.array(image.shape[1::-1])):raise ValueError("guide outside image")
    sign,pts,ok,cut,t,red=pick(image,g,{'auto':0,'left':-1,'right':1}[side],search)
    # Breaks are in original fractional guide stations. A true interface always wins.
    mask=np.zeros(len(t),bool);barriers=[]
    for a,b in run.get('exclude',[]):
        if not 0<=a<=b<=len(g)-1:raise ValueError('invalid protected range')
        mask|=(t>=a)&(t<=b)
        barriers.extend([int(np.searchsorted(t,a)),int(np.searchsorted(t,b,'right'))])
    ok=ok&~mask
    found=[];used=np.zeros(len(t),bool)
    scale=float(np.linalg.norm(matrix,axis=0).mean())
    for block in np.split(np.arange(len(t)),sorted(set(barriers))):
        if len(block)<8:continue
        for sub in spans(ok[block],max_gap):
            ids=block[sub]
            raw=pts[ids]@matrix.T+origin
            tr=np.r_[np.arange(0,len(raw)-1,2),len(raw)-1]
            item=dict(samples=ids.tolist(),source_px=pts[ids].tolist(),
                      red_near=ids[red[ids]].tolist(),inferred_intervals=[[int(a),int(b)]for a,b in zip(ids,ids[1:]) if b>a+1])
            try:
                v=solve_run(raw[tr],tol,scale)
                check=verify(v,raw,ids,tol)
                item.update(vertices=v,screen=check)
                if check['within_screen']:used[ids]=True
            except (ValueError,np.linalg.LinAlgError,FloatingPointError) as exc:
                item['reason']=str(exc)
            found.append(item)
    return dict(id=name,side='left' if sign==-1 else 'right',total=len(t),measured=int(ok.sum()),
                covered=int(used.sum()),guide_stations=t.tolist(),parts=found,
                not_verified=[[int(a),int(b-1)] for a,b in chunks(~used)])

def main():
    parser=argparse.ArgumentParser(description='浅色彩平只描一侧可见实边。以图像前进方向定左右，输出米制直线和真弧。')
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True,help='新目录')
    a=parser.parse_args()
    conf=a.input.read_bytes();spec=json.loads(conf)
    if spec['profile']!='light-stone-on-colour-v1':raise ValueError('unsupported material profile')
    img=spec['image'];data=(a.input.parent/img['path']).read_bytes()
    if hashlib.sha256(data).hexdigest()!=img['sha256']:raise ValueError('source image mismatch')
    image=cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_COLOR)
    if image is None or list(image.shape[1::-1])!=img['size_px']:raise ValueError('wrong image size')
    M=np.asarray(spec['matrix'],float);origin=np.asarray(spec['origin'],float)
    tol=float(spec['screen_m'])
    if not (.03<tol and math.isfinite(tol)) or M.shape!=(2,2) or origin.shape!=(2,) or not np.isfinite(M).all() or not np.isfinite(origin).all() or np.linalg.cond(M)>10:raise ValueError('invalid calibration or tolerance')
    names=[r['id'] for r in spec['runs']]
    if not names or len(set(names))!=len(names) or not all(names):raise ValueError('unique run ids required')
    import ezdxf
    a.out.mkdir(exist_ok=False,parents=True)
    result=[trace(image,M,origin,r,tol)for r in spec['runs']]
    doc=ezdxf.new('R2010',setup=True);doc.units=6
    doc.layers.add('TRACE_EDGE',color=3);doc.layers.add('TRACE_CHECK',color=30)
    ms=doc.modelspace();entities=[];pts=[]
    for run in result:
        for part in run['parts']:
            if not part.get('screen',{}).get('within_screen'):continue
            layer='TRACE_CHECK' if part['red_near'] or part['inferred_intervals'] else 'TRACE_EDGE'
            ent=ms.add_lwpolyline(part['vertices'],format='xyb',dxfattribs={'layer':layer})
            part['handle']=ent.dxf.handle;entities.append(part);pts.extend(part['vertices'])
    summary=dict(version_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),status='EDGE_CANDIDATES_ONLY',source=img['sha256'],input_sha256=hashlib.sha256(conf).hexdigest(),
                 screen_m=tol,polylines=len(entities),segments=sum(len(p['vertices'])-1 for p in entities),
                 missing_runs=[r['id']for r in result if not r['covered']])
    if pts:
        box=np.array(pts)[:,:2]
        doc.set_modelspace_vport(height=float(np.max(np.ptp(box,axis=0))*1.12),center=tuple((box.min(0)+box.max(0))/2))
        path=a.out/'edge.dxf';doc.saveas(path)
        chk=ezdxf.readfile(path)
        if chk.audit().errors or len(chk.modelspace())!=len(entities):raise RuntimeError('invalid DXF')
        for p in entities:
            ent=chk.entitydb[p['handle']]
            if ent.closed or not np.allclose(ent.get_points('xyb'),p['vertices'],atol=1.e-8,rtol=0):raise RuntimeError('reopened geometry mismatch')
        summary['reopened_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    report=dict(summary=summary,runs=result)
    (a.out/'edge.json').write_text(json.dumps(report,ensure_ascii=False,allow_nan=False),encoding='utf8')
    print(json.dumps(summary,ensure_ascii=False))
    return 2 if summary['missing_runs'] or any('handle' not in part for r in result for part in r['parts']) else 0

if __name__=='__main__':
    raise SystemExit(main())
