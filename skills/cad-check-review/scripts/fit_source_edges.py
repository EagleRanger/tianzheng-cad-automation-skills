"""Fit approved source edges into ONE native LINE/ARC polyline per semantic run.

Reuses the existing biarc kernel. No raster color segmentation, road skeleton,
boolean junction trimming, CAD IO, or silent fallback to a kinked polyline.
The reported optimum is over the explicit candidate-anchor graph only.
"""
import ast,json,math
from pathlib import Path
import numpy as np

KERNEL=Path(__file__).resolve().parents[1]/"library/scripts/fit_optimal_biarc_alignment.py"
tree=ast.parse(KERNEL.read_text(encoding='utf8'))
ns={'math':math}
exec(compile(ast.Module(body=[n for n in tree.body if isinstance(n,ast.FunctionDef)],type_ignores=[]),str(KERNEL),'exec'),ns)
biarc=ns['biarc']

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
    a=line[:-1];v=line[1:]-a;den=np.sum(v*v,axis=1)
    if np.any(den<1e-18):raise ValueError('duplicate source point')
    maxima=0.
    for i in range(0,len(points),128):
        w=points[i:i+128,None,:]-a
        t=np.clip(np.sum(w*v,axis=2)/den,0,1)
        d=np.linalg.norm(w-t[:,:,None]*v,axis=2)
        maxima=max(maxima,float(np.min(d,axis=1).max()))
    return maxima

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

def fit_run(points,tolerance=.30,anchor_count=22,endpoint_tangents=None,tangent_window_m=None,
            curve_intent='auto',source_resolution_m=0.,endpoint_angle_tolerance_degrees=0.):
    points=np.asarray(points,float)
    if len(points)<3 or tolerance<=.027:raise ValueError('source points or tolerance insufficient')
    origin=points[0].copy();p=points-origin
    lengths=np.linalg.norm(np.diff(p,axis=0),axis=1)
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
    args=ap.parse_args()
    d=json.loads(Path(args.input).read_text(encoding='utf-8-sig'))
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
        if run.get('source_kind')!='visible_plan_edge':raise ValueError('Only visible source edges may claim source-fit tolerance')
        out['runs'].append({'id':run['id'],'source_ref':run['source_ref'],**fit_run(run['points'],out['tolerance_m'],endpoint_tangents=run.get('endpoint_tangents'),curve_intent=run.get('curve_intent','auto'),source_resolution_m=run.get('source_resolution_m',0.),endpoint_angle_tolerance_degrees=run.get('endpoint_angle_tolerance_degrees',0.))})
    Path(args.output).write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'status':out['status'],'runs':[{k:r[k] for k in ['id','polyline_count','primitive_count','conservative_sampling_bound_m']} for r in out['runs']]},ensure_ascii=False))
