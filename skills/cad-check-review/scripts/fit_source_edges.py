"""Fit approved source edges into ONE native LINE/ARC polyline per semantic run.

Reuses the existing biarc kernel. No raster color segmentation, road skeleton,
boolean junction trimming, CAD IO, or silent fallback to a kinked polyline.
The reported optimum is over the explicit candidate-anchor graph only.
"""
import ast,json,math
from pathlib import Path
import numpy as np

KERNEL=Path(__file__).resolve().parents[1]/"library/scripts/fit_optimal_biarc_alignment.py"
# Native arc and endpoint checks do not require the optional biarc solver.
from functools import lru_cache

@lru_cache(maxsize=1)
def _biarc_solver():
    path=Path(__file__).with_name(KERNEL.name)
    if not path.is_file():path=KERNEL
    tree=ast.parse(path.read_text(encoding='utf8'))
    ns={'math':math}
    exec(compile(ast.Module(body=[n for n in tree.body if isinstance(n,ast.FunctionDef)],type_ignores=[]),str(path),'exec'),ns)
    return ns['biarc']

def biarc(*args,**kwargs):
    return _biarc_solver()(*args,**kwargs)

def wrap(x):return (x+math.pi)%(2*math.pi)-math.pi

def geometry(a,b,bulge):
    a,b=np.asarray(a,float),np.asarray(b,float)
    chord=b-a;length=float(np.linalg.norm(chord))
    if length<1e-10:raise ValueError('zero length')
    if abs(bulge)<1e-10:return None
    center=(a+b)/2+np.array([-chord[1],chord[0]])*(1-bulge*bulge)/(4*bulge)
    return center,float(np.linalg.norm(a-center)),math.atan2(a[1]-center[1],a[0]-center[0]),4*math.atan(bulge)

def dense(vertices,step=.05,sag=.002):
    points=[]
    for a,b in zip(vertices,vertices[1:]):
        p=np.array(a[:2]);q=np.array(b[:2]);g=geometry(p,q,a[2])
        if g:
            c,r,t,sweep=g
            n=max(2,math.ceil(abs(sweep)*r/step),math.ceil(abs(sweep)/max(1e-8,2*math.acos(max(-1,1-min(sag/r,1))))))
            ts=np.linspace(t,t+sweep,n+1)
            part=c+np.stack([np.cos(ts),np.sin(ts)],axis=1)*r
        else:
            n=max(1,math.ceil(np.linalg.norm(q-p)/step))
            part=np.linspace(p,q,n+1)
        points.extend(part[:-1])
    points.append(vertices[-1][:2]);return np.asarray(points)

def distances_to_polyline(points,line):
    """Exact point-to-finite-segment distance; keep memory bounded on long runs."""
    points=np.asarray(points,float)
    line=np.asarray(line,float)
    a=line[:-1];v=line[1:]-a;den=np.sum(v*v,axis=1)
    if np.any(den<1e-18):raise ValueError('duplicate source point')
    if len(points)*len(v)>4096:
        try:
            import shapely
            if hasattr(shapely,"points"):
                return float(np.max(shapely.distance(shapely.points(points),shapely.LineString(line))))
        except ImportError:
            pass
    maxima=0.
    chunk=max(1,min(256,65536//max(len(v),1)))
    for i in range(0,len(points),chunk):
        x=points[i:i+chunk,0,None]-a[:,0];y=points[i:i+chunk,1,None]-a[:,1]
        t=np.clip((x*v[:,0]+y*v[:,1])/den,0.,1.)
        d=(x-t*v[:,0])**2+(y-t*v[:,1])**2
        maxima=max(maxima,float(np.max(np.min(d,axis=1))))
    return math.sqrt(maxima)

def deviation(vertices,source,step=.05,sag=.002):
    c=dense(vertices,step,sag)
    src=dense([(float(x),float(y),0.) for x,y in source],step,sag)
    # Sampling-cover margin: both paths step <= .05; arc-to-chord sag <= .002.
    observed=max(distances_to_polyline(c,source),distances_to_polyline(src,c))
    return observed,observed+step/2+sag

def end_angles(v):
    a,b=v[0],v[1];p,q=v[-2],v[-1]
    return (math.atan2(b[1]-a[1],b[0]-a[0])-2*math.atan(a[2]),
            math.atan2(q[1]-p[1],q[0]-p[0])+2*math.atan(p[2]))

def fit_circle(points):
    a,b=points[0],points[-1];d=b-a;length=np.linalg.norm(d)
    if length<1e-9:return None
    mid=(a+b)/2;n=np.array([-d[1],d[0]])/length;z=points-mid
    lhs=2*(z@n);rhs=np.sum(z*z,axis=1)-(length/2)**2
    if float(lhs@lhs)<1e-12:return None
    center=mid+n*float(lhs@rhs/(lhs@lhs))
    angle=np.unwrap(np.arctan2(points[:,1]-center[1],points[:,0]-center[0]))
    sweep=float(angle[-1]-angle[0])
    if abs(sweep)<1e-6 or abs(sweep)>math.pi*1.75:return None
    if np.any(np.diff(angle)*sweep < -1e-3):return None
    return [(float(a[0]),float(a[1]),math.tan(sweep/4)),(float(b[0]),float(b[1]),0.)]

def merge_cocircular(v):
    v=list(v);i=0
    while i<len(v)-2:
        a,b,c=v[i:i+3];ga=geometry(a[:2],b[:2],a[2]);gb=geometry(b[:2],c[:2],b[2])
        if ga and gb and np.linalg.norm(ga[0]-gb[0])<1e-6 and abs(ga[1]-gb[1])<1e-6 and ga[3]*gb[3]>0 and abs(ga[3]+gb[3])<math.pi*1.75:
            v[i]=(a[0],a[1],math.tan((ga[3]+gb[3])/4));v.pop(i+1)
        elif not ga and not gb and abs(wrap(end_angles([a,b])[1]-end_angles([b,c])[0]))<1e-8:
            v.pop(i+1)
        else:i+=1
    return v

def tangent_arc(a,b,tangent,at_end=False):
    """A chord and an oriented boundary tangent determine a single signed circular arc."""
    chord=b-a
    if np.linalg.norm(chord)<1e-9:return None
    heading=math.atan2(chord[1],chord[0])
    tangent_angle=math.atan2(tangent[1],tangent[0])
    half_sweep=wrap(tangent_angle-heading if at_end else heading-tangent_angle)
    if abs(half_sweep)>=math.pi*.875:return None
    bulge=math.tan(half_sweep/2)
    return [(float(a[0]),float(a[1]),bulge),(float(b[0]),float(b[1]),0.)]


def fit_run(points,tolerance=.30,anchor_count=22,endpoint_tangents=None,tangent_window_m=None,
            curve_intent='auto',source_resolution_m=0.,endpoint_angle_tolerance_degrees=0.):
    points=np.asarray(points,float)
    if points.ndim!=2 or points.shape[1]!=2 or not np.isfinite(points).all() or not math.isfinite(tolerance) or len(points)<3 or tolerance<=.027:raise ValueError('source points or tolerance insufficient')
    origin=points[0].copy();p=points-origin
    lengths=np.linalg.norm(np.diff(p,axis=0),axis=1)
    if not np.isfinite(source_resolution_m) or source_resolution_m<0 or not 0<=endpoint_angle_tolerance_degrees<90:raise ValueError('invalid source resolution or angular tolerance')
    if np.any(lengths<1e-9):raise ValueError('duplicate source points')
    if curve_intent not in ('auto','straight','curved'):raise ValueError('unknown curve_intent')
    # Line and circle are BOTH one primitive. Do not flatten a visible arc merely
    # because the chord happened to be checked first and fitted inside tolerance.
    whole=[[(float(p[0,0]),float(p[0,1]),0.),(float(p[-1,0]),float(p[-1,1]),0.)],fit_circle(p)]
    # Three-point arc proposals are cheap, but all original samples still decide
    # acceptance. Dense pixel weighting must not force a long arc into fragments.
    for fraction in (.25,.5,.75):
        k=max(1,min(len(p)-2,int(round((len(p)-1)*fraction))))
        candidate=fit_circle(p[[0,k,len(p)-1]])
        if candidate is not None and not any(v is not None and abs(v[0][2]-candidate[0][2])<1e-9 for v in whole):whole.append(candidate)
    if endpoint_tangents is not None:
        tang=np.asarray(endpoint_tangents,float)
        if tang.shape!=(2,2) or not np.isfinite(tang).all() or np.any(np.linalg.norm(tang,axis=1)<1e-12):
            raise ValueError("invalid oriented endpoint tangents")
        endpoint_tangents=tang/np.linalg.norm(tang,axis=1)[:,None]
        for k in (0,1):
            whole.append(tangent_arc(p[0],p[-1],endpoint_tangents[k],bool(k)))
    feasible=[]
    for v in whole:
        if v is None:continue
        is_arc=abs(v[0][2])>1e-10
        if curve_intent=='straight' and is_arc:continue
        if curve_intent=='curved' and not is_arc:continue
        if endpoint_tangents is not None:
            angles=end_angles(v)
            threshold=max(1e-7,math.radians(endpoint_angle_tolerance_degrees))
            if any(abs(wrap(t-math.atan2(y,x)))>threshold for t,(x,y) in zip(angles,endpoint_tangents)):continue
        err,bound=deviation(v,p)
        if bound<=tolerance:
            sag=0.
            if is_arc:
                g=geometry(v[0][:2],v[-1][:2],v[0][2]);sag=g[1]*(1-math.cos(abs(g[3])/2))
            feasible.append((v,err,bound,is_arc,sag))
    if feasible:
        line=next((x for x in feasible if not x[3]),None)
        meaningful=[x for x in feasible if not x[3] or x[4]>source_resolution_m or curve_intent=='curved']
        chosen=min(meaningful or feasible,key=lambda x:x[2]) if line is None or curve_intent=='curved' else min(meaningful or [line],key=lambda x:x[2])
        v,err,bound,is_arc,sag=chosen
        return result(v,origin,err,bound,1,len(feasible),'single_arc_preserving_source_curvature' if is_arc else 'single_line')
    if curve_intent=='straight':raise ValueError('STRAIGHT_SOURCE_NEEDS_REVIEW: do not bend a known straight road to follow noise')
    stations=np.r_[0,np.cumsum(lengths)]
    ids=sorted(set(np.linspace(0,len(p)-1,min(anchor_count,len(p))).round().astype(int).tolist()))
    # Include candidates by physical chainage when pixel sampling is uneven. Retain the original graph.
    if max(lengths)>2*min(lengths):
        targets=np.linspace(0,stations[-1],min(anchor_count,len(p)))
        physical=[int(np.argmin(np.abs(stations-station))) for station in targets]
        ids=sorted(set(ids).union(physical))
    tangents=[]
    for k in ids:
        lo,hi=max(0,k-3),min(len(p),k+4)
        if tangent_window_m is not None:
            lo=min(lo,int(np.searchsorted(stations,stations[k]-tangent_window_m)))
            hi=max(hi,min(len(p),int(np.searchsorted(stations,stations[k]+tangent_window_m))+1))
        t=stations[lo:hi]-stations[k]
        deg=min(2,len(t)-1)
        derivative=np.array([np.polyfit(t,p[lo:hi,axis],deg)[-2] for axis in (0,1)])
        derivative/=np.linalg.norm(derivative);tangents.append(tuple(derivative))
    if endpoint_tangents is not None:tangents[0],tangents[-1]=endpoint_tangents
    cache={};N=len(ids)
    for i in range(N-1):
        for j in range(i+1,N):
            a,b=p[ids[i]],p[ids[j]]
            join,b0,b1=biarc(tuple(a),tangents[i],tuple(b),tangents[j])
            if max(abs(b0),abs(b1))>=1 or min(math.dist(a,join),math.dist(join,b))<1e-8:continue
            v=merge_cocircular([(a[0],a[1],b0),(join[0],join[1],b1),(b[0],b[1],0.)])
            # Exact points ON the candidate are sufficient to reject a violating
            # span cheaply. Passing this witness test is never acceptance.
            witness=dense(v,step=.8,sag=.02)
            if distances_to_polyline(witness,p[ids[i]:ids[j]+1])>tolerance:continue
            err,bound=deviation(v,p[ids[i]:ids[j]+1])
            if bound<=tolerance:cache[i,j]=(v,err,bound)
    # Lexicographic objective: primitive count, then worst local error.
    cost=[(math.inf,math.inf)]*N;cost[0]=(0,0.);prev={}
    for j in range(1,N):
        for i in range(j):
            if (i,j) not in cache:continue
            v,e,bound=cache[i,j];candidate=(cost[i][0]+len(v)-1,max(cost[i][1],bound))
            if candidate<cost[j]:cost[j]=candidate;prev[j]=i
    if N-1 not in prev:
        reachable=[i for i,c in enumerate(cost) if math.isfinite(c[0])]
        k=max(reachable,default=0)
        raise ValueError('NO_VALID_SMOOTH_FIT: refine genuine source/anchors; no kink fallback; last reachable source index='+str(ids[k])+' of '+str(len(p))+'; next anchor='+str(ids[min(k+1,N-1)]))
    path=[];j=N-1
    while j:i=prev[j];path.append((i,j));j=i
    v=[]
    for i,j in reversed(path):v.extend(cache[i,j][0][:-1])
    v.append((p[-1,0],p[-1,1],0.));v=merge_cocircular(v)
    for i in range(1,len(v)-1):
        if abs(wrap(end_angles(v[i-1:i+1])[1]-end_angles(v[i:i+2])[0]))>1e-6:raise ValueError('G1_DISCONTINUITY')
    err,bound=deviation(v,p)
    if bound>tolerance:raise ValueError('FINAL_DEVIATION_LIMIT')
    return result(v,origin,err,bound,N,len(cache),'candidate_graph_minimum_then_cocircular_merge')

def _shorten_verified(v,samples,k,rmin,tol):
 try:
  from scipy.optimize import least_squares
  from shapely.geometry import LineString
 except ImportError as exc:
  raise ValueError('Optional shortening requires scipy and shapely. Retain the original candidate and check the input.') from exc
 v=np.asarray(v);xy0=v[0,:2];end=v[-1,:2]-xy0
 tgt=np.asarray(samples)-xy0
 chord=np.linalg.norm(np.diff(v[:,:2],axis=0),axis=1)
 theta=4*np.arctan(v[:-1,2]);lens=chord/np.sinc(theta/(2*np.pi));L=lens.sum()
 ang=end_angles(v)[0]
 while len(lens)>k:
  loss=(lens[:-1]*lens[1:]/(lens[:-1]+lens[1:]))**2*np.abs(np.diff(theta/lens))
  ix=np.argmin(loss)
  lens[ix]+=lens[ix+1];theta[ix]+=theta[ix+1];lens=np.delete(lens,ix+1);theta=np.delete(theta,ix+1)
 x=np.r_[ang,lens,np.clip(theta,-2.98,2.98)]
 target=tgt[:,0]+1j*tgt[:,1];ss=np.r_[0,np.abs(np.diff(target)).cumsum()]
 def parts(x):
  a=x[0];dl=x[1:k+1];dt=x[k+1:];p=a+np.r_[0,dt.cumsum()[:-1]]
  w=dl*np.sinc(dt/(2*np.pi))*np.exp(1j*(p+dt/2))
  return dl,dt,p,np.r_[0,w.cumsum()]
 def residual(x):
  dl,dt,p,u=parts(x)
  ends=dl.cumsum();s=ss*ends[-1]/ss[-1]
  idx=np.minimum(np.searchsorted(ends,s),k-1)
  ds=s-(ends-dl)[idx];dk=dt[idx]*(ds/dl[idx])
  pred=u[idx]+ds*np.sinc(dk/(2*np.pi))*np.exp(1j*(p[idx]+dk/2))
  errors=(pred-target)*np.exp(-1j*(p[idx]+dk))
  dist=abs(errors.imag)
  return np.r_[errors.imag,errors.real*.18,6*np.maximum(dist-.18,0),np.maximum(np.abs(dt)*rmin-dl,0)*30,(u[-1]-target[-1]).real*100,(u[-1]-target[-1]).imag*100]
 lo=np.r_[ang-1.2,np.ones(k)*min(.27,min(lens)*.8),np.full(k,-3.)]
 hi=np.r_[ang+1.2,np.full(k,L*1.05),np.full(k,3.)]
 sol=least_squares(residual,x,bounds=(lo,hi),x_scale='jac',max_nfev=65,ftol=1e-6,gtol=1e-6)
 dl,dt,p,u=parts(sol.x)
 d=target[-1]/u[-1]
 u=u*d
 verts=[[a.real+xy0[0],a.imag+xy0[1],math.tan(t/4)]for a,t in zip(u,np.r_[dt,0])]
 verts[0][:2]=list(xy0);verts[-1][:2]=list(v[-1,:2])
 line=dense(verts,.055,.0008)
 from plan_trace_geometry import offset_line,offset_arc
 ref=dense([(*a,0)for a in samples],.04,.0008)
 obs=max(distances_to_polyline(line,ref),distances_to_polyline(ref,line))
 bound=obs+.0284
 err=max((math.degrees(abs(wrap(end_angles(verts[i-1:i+1])[1]-end_angles(verts[i:i+2])[0]))) for i in range(1,len(verts)-1)),default=0.)
 valid=bound<=tol and err<.0001 and LineString(line).is_simple and np.all(dl*abs(d)>np.abs(dt)*rmin)
 if valid and rmin>0:
  for direction in (-1,1):
   side=[]
   for a,b in zip(verts,verts[1:]):
    g=geometry(a[:2],b[:2],a[2])
    if g:
     arc=offset_arc(*g,direction*rmin);p,q=arc["start"],arc["end"]
    else:p,q=offset_line(a[:2],b[:2],direction*rmin)
    if side and math.dist(side[-1][:2],p)>1e-5:valid=False
    if side:side.pop()
    side.extend([(*p,a[2]),(*q,0.)])
   if not LineString(dense(side,.055,.0008)).is_simple:valid=False
 return dict(vertices=verts,accepted=bool(valid),parts=k,bound=bound,observed_max_deviation_m=obs,turn=err,iterations=sol.nfev)

def reduce_from_original(vertices,original,tolerance,*,half_width=0.,controls=()):
    """Smooth open spans only. Keep both true endpoints. A result is a candidate, never an approval."""
    if controls:raise ValueError("split at every required control first")
    v=np.array(vertices,float);obs=np.asarray(original,float)
    if v.ndim!=2 or v.shape[1]!=3 or len(v)<2 or obs.ndim!=2 or obs.shape[1]!=2 or len(obs)<3:
        raise ValueError('raw points and complete native bulges required')
    if not (np.isfinite(v).all() and np.isfinite(obs).all() and math.isfinite(half_width) and
            math.isfinite(tolerance) and tolerance>.0284 and half_width>=0.):raise ValueError('bad fit limits')
    if any(math.dist(v[i,:2],obs[i])>1e-5 for i in (0,-1)):raise ValueError('source endpoint mismatch')
    if math.dist(v[0,:2],v[-1,:2])<1e-6 or np.min(np.linalg.norm(np.diff(obs,axis=0),axis=1))<1e-9:
        raise ValueError("distinct open observations required")
    tries=[];best=None
    for k in range(len(v)-2,0,-1):
        z=_shorten_verified(v,obs,k,half_width,tolerance)
        tries.append([k,z['accepted'],z['bound']])
        if z['accepted']:best=z;v=np.array(z['vertices'],float)
        elif (len(tries)>1 and not tries[-2][1]) or z['bound']>tolerance*2.7:break
    if not best:raise ValueError("NO_SHORTER_PROVEN_CANDIDATE; keep verified original if valid")
    return dict(status="FIT_CANDIDATES_NOT_DESIGN_ACCEPTANCE",trials=tries,
                primitive_count=best["parts"],observed_max_deviation_m=best["observed_max_deviation_m"],
                conservative_sampling_bound_m=best["bound"],polyline_count=1,
                vertices=[{"x":float(a),"y":float(b),"bulge":float(c)}for a,b,c in best["vertices"]],
                requires="junctions, actual offset sides and same-version readback")

def fit_material_arc(endpoints, controls, witnesses, tolerance, *, resolution, material, max_sweep=math.pi):
    """Use fixed contact ends and separate checks, in planar drawing units. No design acceptance."""
    ends=np.asarray(endpoints,float); fit=np.asarray(controls,float); check=np.asarray(witnesses,float)
    if (ends.shape!=(2,2) or any(points.ndim!=2 or points.shape[1]!=2 or len(points)<3 for points in (fit,check))
        or not all(np.isfinite(q).all() for q in (ends,fit,check)) or not str(material or '').strip()
        or not all(math.isfinite(z) for z in (resolution,tolerance,max_sweep))
        or not 0<resolution<=tolerance or not 0<max_sweep<=math.pi):
        raise ValueError("need named material, two contacts, controls and independent checks")
    chord=ends[1]-ends[0]; span=float(np.linalg.norm(chord))
    if span<=2*resolution:raise ValueError("indistinct endpoints")
    for group in (fit,check):
        t=(group-ends[0])@chord/span**2
        if min(t)<=0 or max(t)>=1 or np.ptp(t)<.5:
            raise ValueError("check both end regions along the same bounded interface")
        if len({tuple(p)for p in group})!=len(group):raise ValueError("duplicate reference points")
    if any(float(np.min(np.linalg.norm(fit-q,axis=1)))<resolution for q in check):
        raise ValueError("fit and check pixels must be distinct")
    pool=[]
    def residual(points,c,r,t,s):
        angles=np.arctan2(points[:,1]-c[1],points[:,0]-c[0])
        along=np.mod((angles-t)*np.sign(s),2*math.pi)
        across=np.abs(np.linalg.norm(points-c,axis=1)-r)
        tip=np.minimum(np.linalg.norm(points-ends[0],axis=1),np.linalg.norm(points-ends[1],axis=1))
        return np.where(along<=abs(s),across,tip)
    for i,p in enumerate(fit):
        v=fit_circle(np.array([ends[0],p,ends[1]])-ends[0])
        if not v:continue
        bulge=v[0][2]
        z=geometry(ends[0],ends[1],bulge)
        if z is None or abs(z[3])>max_sweep:continue
        err=residual(fit,*z)
        pool.append((float(np.max(err)),float(np.percentile(err,90)),i,bulge,z))
    if not pool:raise ValueError("no bounded arc candidate")
    _,_,idx,b,z=min(pool,key=lambda r:r[:3])
    c,r,t,s=z
    a=c+r*np.array([math.cos(t+s/2),math.sin(t+s/2)])
    test=residual(check,*z);err=residual(fit,*z)
    return dict(material=material,status="CANDIDATE_ONLY",control_index=idx,apex=a.tolist(),
                vertices=[[*ends[0],b],[*ends[1],0.]],radius=r,sweep_deg=math.degrees(s),
                original_max=float(err.max()),witness_max=float(test.max()),witness_errors=test.tolist(),
                outlying_controls=np.flatnonzero(err>tolerance).tolist(),
                outlying_checks=np.flatnonzero(test>tolerance).tolist(),
                within_sample_limit=bool(max(err.max(),test.max())<=tolerance),
                design_accepted=False,scope="local observations only, verify registration, both sides and junctions")


def check_offset_pair(observed_width, design_width, tolerance):
    """Necessary geometric condition on the same normal station, never a sufficient one."""
    if not all(math.isfinite(x) and x>0 for x in (observed_width,design_width,tolerance)):
        raise ValueError("positive observed width, design width and tolerance required")
    half_error=abs(observed_width-design_width)*.5
    return dict(best_possible_max_on_normal=half_error,conflict=half_error>tolerance)


def native_arc_merge_trial(vertices, *, allow_terminal_line=False, entry_angle=None):
    """Finite co-turning native arcs -> one tangent arc. Returns None if radial projection is not certified monotone."""
    v=np.asarray(vertices,float)
    if v.ndim!=2 or v.shape[1]!=3 or len(v)<3 or not np.isfinite(v).all():return None
    origin=v[0,:2].copy();v=v.copy();v[:,:2]-=origin
    t0,t1=end_angles(v)
    if entry_angle is not None:t0=entry_angle
    candidate=tangent_arc(v[0,:2],v[-1,:2],(math.cos(t0),math.sin(t0)))
    if candidate is None:return None
    g=geometry(candidate[0][:2],candidate[1][:2],candidate[0][2])
    if g is None:return None
    center,radius,_,sweep=g;direction=math.copysign(1,sweep)
    span=0.;worst=0.
    for i,(a,b) in enumerate(zip(v,v[1:])):
        old=geometry(a[:2],b[:2],a[2])
        if old is None:
            if not allow_terminal_line or i!=len(v)-2:return None
            # A finite tangent connector has one possible interior distance
            # extremum, at the clamped perpendicular foot. Its radial angle
            # must advance in the same sense as the preceding arcs.
            d=b[:2]-a[:2];x=a[:2]-center;y=b[:2]-center
            cross=x[0]*y[1]-x[1]*y[0]
            if direction*cross<=0:return None
            foot=x+d*np.clip(-float(x@d)/float(d@d),0.,1.)
            worst=max(worst,*(abs(float(np.linalg.norm(pt))-radius) for pt in (x,y,foot)))
            span+=abs(math.atan2(cross,float(x@y)))
            continue
        c,r,start,turn=old
        if direction*turn<=0 or r<=float(np.linalg.norm(c-center)):return None
        # Derivative of the projected polar angle has constant sign. Check both
        # endpoints and all radial extrema on this finite directed arc.
        direction_to=math.atan2(center[1]-c[1],center[0]-c[0])
        probes=[start,start+turn]
        for angle in (direction_to,direction_to+math.pi):
            if ((angle-start)*direction)%(2*math.pi)<=abs(turn):probes.append(angle)
        for angle in probes:
            pt=c+r*np.array([math.cos(angle),math.sin(angle)])
            worst=max(worst,abs(float(np.linalg.norm(pt-center))-radius))
        sa=math.atan2(a[1]-center[1],a[0]-center[0]);sb=math.atan2(b[1]-center[1],b[0]-center[0])
        span+=((sb-sa)*direction)%(2*math.pi)
    if abs(span-abs(sweep))>1e-8:return None
    return {"radius_m":radius,"bulge":candidate[0][2],"start":(v[0,:2]+origin).tolist(),
            "end":(v[-1,:2]+origin).tolist(),"radial_max_m":worst,
            "out_tangent_error_deg":abs(math.degrees(wrap(end_angles(candidate)[1]-t1))),
            "scope":"native finite arc shape only; retain real junctions and verify both physical edges"}

def review_segmentation(case):
    """Compare a bounded, no-break span in the reopened native DWG with a simpler fitting candidate."""
    from trace_outline_audit import bound_json, bound_file, saved_parts
    bound_file(case["drawing"])
    native=bound_json(case["native"]);source=bound_json(case["source"])
    digest=case["drawing"]["sha256"];reopen=bound_json(case["reopen"])
    if not (reopen.get("reopened") is True and reopen.get("drawing_sha256")==digest and
            reopen.get("native_sha256")==case["native"]["sha256"]):
        raise ValueError("missing same-save native reopening")
    if native.get("drawing_sha256",native.get("sha256",digest))!=digest or native.get("status")!="READ":
        raise ValueError("native records do not identify a successful read of this drawing")
    curves={r["h"]:r for r in native["curves"]}
    spans=source["runs"];rows=[]
    if not spans or len({row["id"] for row in spans})!=len(spans):raise ValueError("empty or duplicate source spans")
    if set(case["bindings"])!={row["id"] for row in spans}:raise ValueError("source/target span mismatch")
    for span in spans:
        if span.get("source_kind") not in ("visible_plan_edge","approved_axis_from_both_edges") or span.get("internal_controls")!=[] or not span.get("controls_basis"):
            raise ValueError("split at verified mandatory joins or resolve control roles before simplification")
        bound_file(span["controls_basis"])
        if span["source_kind"]=="approved_axis_from_both_edges":
            edges=span.get("edge_evidence",{})
            if set(edges)!={"left","right"} or edges["left"]["sha256"]==edges["right"]["sha256"]:
                raise ValueError("derived axis requires its two distinct side records")
            for ref in edges.values():bound_file(ref)
        points=np.asarray(span["points"],float)
        tang=span.get("endpoint_tangents")
        if tang is None:raise ValueError("provide oriented tangents at both neighbouring joins")
        bound=case["tolerance_m"];angle=case["endpoint_angle_tolerance_degrees"];end_tol=case["endpoint_tolerance_m"]
        if not (math.isfinite(end_tol) and end_tol>=0 and math.isfinite(angle) and 0<=angle<90 and math.isfinite(bound)):
            raise ValueError("invalid project tolerances")
        parts=case["bindings"][span["id"]]
        if not isinstance(parts,dict) or "segment_range" not in parts:raise ValueError("one named finite native range required")
        saved=saved_parts([parts],curves)[0]
        origin=points[0]; local=saved.copy();local[:,:2]-=origin
        center_err,saved_bound=deviation(local,points-origin)
        gaps=[float(np.linalg.norm(saved[k,:2]-points[k])) for k in (0,-1)]
        angles=end_angles(local)
        ends=[abs(math.degrees(wrap(t-math.atan2(v[1],v[0])))) for t,v in zip(angles,tang)]
        junctions=[abs(math.degrees(wrap(end_angles(local[k-1:k+1])[1]-end_angles(local[k:k+2])[0]))) for k in range(1,len(local)-1)]
        count=len(saved)-1
        candidate=fit_run(points,bound,endpoint_tangents=tang,endpoint_angle_tolerance_degrees=angle,
                          curve_intent=span.get("curve_intent","auto"),source_resolution_m=span.get("source_resolution_m",0.))
        native_trial=native_arc_merge_trial(saved,allow_terminal_line=(
            span.get("terminal_line_role")=="non_control_connector" and
            span.get("source_kind")=="approved_axis_from_both_edges"))
        if native_trial and candidate["primitive_count"]>1 and span.get("curve_intent")!="straight":
            single=[(*local[0,:2],native_trial["bulge"]),(*local[-1,:2],0.)]
            err,upper=deviation(single,points-origin)
            angular=[abs(math.degrees(wrap(t-math.atan2(v[1],v[0])))) for t,v in zip(end_angles(single),tang)]
            if max(gaps)<=end_tol and upper<=bound and max(angular)<=max(angle,1e-6):
                candidate=result(single,origin,err,upper,2,1,"single_saved_run_arc_checked_against_source")
        has_arc=any(abs(v[2])>1e-10 for v in saved[:-1])
        wrong_intent=(span.get("curve_intent")=="curved" and not has_arc or span.get("curve_intent")=="straight" and has_arc)
        status=("SAVED_GEOMETRY_OUTSIDE_SCOPE" if wrong_intent or max(gaps)>end_tol or max(ends+junctions)>max(angle,1e-6) or saved_bound>bound
                else "SIMPLER_FEASIBLE" if candidate["primitive_count"]<count else "NO_SIMPLER_CANDIDATE_FOUND")
        rows.append(dict(id=span["id"],status=status,saved_segments=count,candidate_segments=candidate["primitive_count"],
                         native_one_arc_comparison=native_trial,
                         raw_peak_m=center_err,saved_upper_m=saved_bound,endpoint_errors_m=gaps,
                         end_tangent_errors_deg=ends,max_internal_join_deg=max(junctions,default=0),candidate=candidate))
    return {"drawing_sha256":digest,"runs":rows,"requires_revision":any(r["status"]!="NO_SIMPLER_CANDIDATE_FOUND" for r in rows),
            "scope":"Named smooth spans only. Widths, both material edges, junction roles, labels and hatch closure need their original same-save checks."}


def result(v,origin,err,bound,anchors,edges,mode):
    return {'status':'FIT_CANDIDATES_NOT_DESIGN_ACCEPTANCE','reference_basis':'supplied_working_points',
            'vertices':[{'x':float(x+origin[0]),'y':float(y+origin[1]),'bulge':float(b)} for x,y,b in v],
            'polyline_count':1,'primitive_count':len(v)-1,'observed_max_deviation_m':err,
            'conservative_sampling_bound_m':bound,'anchor_count':anchors,'feasible_edges':edges,'mode':mode,
            'scope':'Smooth open source edge only. Junction selection/source identity/plan acceptance separate.'}

if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument('input');ap.add_argument('output')
    ap.add_argument('--review-saved',action='store_true',help='Reconcile original pixel observations with the actual saved drawing')
    ap.add_argument("--review-segments",action="store_true",help="Compare actual reopened finite spans with fewer admissible primitives")
    ap.add_argument("--material-arc",action="store_true",help="Isolated interface only: two fixed contact ends, independent checks, and original observations")
    args=ap.parse_args()
    if sum((args.review_saved,args.review_segments,args.material_arc))>1:ap.error("choose one review mode")
    d=json.loads(Path(args.input).read_text(encoding='utf-8-sig'))
    if args.material_arc:
        try:
            if d.get("internal_controls"):raise ValueError("Split at required controls first")
            trial=fit_material_arc(d["endpoints"],d["controls"],d["witnesses"],d["tolerance"],
                                   material=d["material"],resolution=d["resolution"])
        except (TypeError,ValueError,KeyError) as exc:
            trial=dict(status="CHECK_INPUT",error=str(exc),design_accepted=False,within_sample_limit=False)
        Path(args.output).write_text(json.dumps(trial,ensure_ascii=False,indent=2),encoding="utf8")
        print(json.dumps({"status":trial["status"],"sample":trial["within_sample_limit"],"design_accepted":False}))
        raise SystemExit(0 if trial["within_sample_limit"] else 1)
    if args.review_segments:
        try: review=review_segmentation(d)
        except (OSError,ValueError,TypeError,KeyError,IndexError) as exc:
            review={"requires_revision":True,"input_error":str(exc),"runs":[]}
        Path(args.output).write_text(json.dumps(review,ensure_ascii=False,indent=2),encoding="utf8")
        print(json.dumps({"runs":len(review["runs"]),"requires_revision":review["requires_revision"]}))
        raise SystemExit(1 if review["requires_revision"] else 0)
    if args.review_saved:
        from trace_outline_audit import audit_saved_outline
        try:
            review=audit_saved_outline(d)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            review={"audit":"saved_outline","verified":False,"input_error":str(exc),"runs":{}}
        Path(args.output).write_text(json.dumps(review,ensure_ascii=False,indent=2),encoding='utf8')
        print(json.dumps({'audit':review['audit'],'verified':review['verified'],'runs':len(review['runs'])}))
        raise SystemExit(0 if review['verified'] else 1)
    out={'source':args.input,'tolerance_m':d.get('tolerance_m',.3),'runs':[],'status':'FIT_CANDIDATES_NOT_DESIGN_ACCEPTANCE'}
    for run in d['runs']:
        if run.get("internal_controls"):
            raise ValueError("Split the semantic run at its mandatory junctions before fitting")
        if run.get("source_kind")=="approved_axis_from_both_edges":
            from trace_outline_audit import bound_file
            sides=run.get("edge_evidence",{})
            if set(sides)!={"left","right"} or sides["left"]["sha256"]==sides["right"]["sha256"]:
                raise ValueError("A derived axis needs distinct left and right source evidence")
            for ref in sides.values():bound_file(ref)
        elif run.get("source_kind")!="visible_plan_edge":
            raise ValueError("Only visible source edges or an axis derived from both edges may claim source-fit tolerance")
        if run.get('reduce_from_vertices') is not None:
            if run.get('endpoint_tangents') is not None or run.get('curve_intent','auto')!='auto':
                raise ValueError('fixed end tangents or fixed line types must use the original controlled solver')
            if not run.get('no_internal_control_basis'):
                raise ValueError('missing basis for an uninterrupted span')
            reduced=reduce_from_original(run['reduce_from_vertices'],run['points'],out['tolerance_m'],
                half_width=run.get('half_width_m',0.),controls=run.get('internal_controls',[]))
            out['runs'].append(dict(id=run['id'],source_ref=run['source_ref'],**reduced))
            continue
        out['runs'].append({'id':run['id'],'source_ref':run['source_ref'],**fit_run(run['points'],out['tolerance_m'],endpoint_tangents=run.get('endpoint_tangents'),curve_intent=run.get('curve_intent','auto'),source_resolution_m=run.get('source_resolution_m',0.),endpoint_angle_tolerance_degrees=run.get('endpoint_angle_tolerance_degrees',0.))})
    Path(args.output).write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'status':out['status'],'runs':[{k:r[k] for k in ['id','polyline_count','primitive_count','conservative_sampling_bound_m']} for r in out['runs']]},ensure_ascii=False))
