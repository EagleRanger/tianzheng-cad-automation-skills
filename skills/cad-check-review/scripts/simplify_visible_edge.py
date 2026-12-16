"""Reduce unprotected open edge runs against original unsmoothed samples."""
import math
import itertools
import argparse
import hashlib
import json
import time
from pathlib import Path

import cv2
import ezdxf
import numpy as np
import fit_source_edges as geom
import trace_visible_edge as trace

def polar(x):
    n=(len(x)+1)//2
    lengths=np.exp(np.r_[x[:n-1],0.])
    angles=x[n-1:]
    return lengths,angles

def native(lengths,angles,endpoint):
    yaw=np.r_[0.,angles.cumsum()[:-1]]
    dz=lengths*np.exp(1j*(yaw+angles*.5))*np.sinc(angles/(2*np.pi))
    z=np.r_[0j,dz.cumsum()]
    if abs(z[-1])<1e-7*sum(lengths):raise ValueError("invalid sweep")
    scale=endpoint/z[-1]
    return z*scale, np.exp(1j*yaw)*scale/abs(scale), lengths*abs(scale)

def projections(target,z,heading,L,a):
    # Work on finite arcs. When radial projection falls outside, use the nearer endpoint.
    loc=(target[:,None]-z[:-1])*heading.conj()
    phi=np.arctan2(loc.real*a,L-loc.imag*a)
    valid=np.abs(a)>1e-8
    f=np.where(valid,phi/np.where(valid,a,1.),loc.real/L)
    outside=(f<0)|(f>1)
    f=np.where(outside,(np.abs(target[:,None]-z[1:])<np.abs(loc)).astype(float),f)
    da=f*a
    samples=z[:-1]+heading*(L*f*np.sinc(da/(2*np.pi)))*np.exp(.5j*da)
    sq=np.abs(samples-target[:,None])
    i=sq.argmin(axis=1);r=np.arange(len(i))
    d=samples[r,i]-target
    direction=heading[i]*np.exp(1j*da[r,i])
    normal=1j*direction
    at_end=(f[r,i]==0)|(f[r,i]==1)
    normal[at_end]=d[at_end]/np.maximum(1.e-14,abs(d[at_end]))
    return (d*normal.conj()).real, i, f[r,i], samples[r,i],normal

def derivative(theta):
    x=np.asarray(theta)
    busy=np.abs(x)>1e-4
    out=-x/12.0
    out[busy]=.5/np.tan(.5*x[busy])-1./x[busy]
    return out+.5j

def normal_jacobian(z,a,i,f,pt,norm):
    # Endpoints are pinned by a similarity. Project the motion onto local normals.
    steps=np.diff(z)
    which=np.arange(len(a))
    previous=i[:,None]>which
    partial=i[:,None]==which
    dL=np.where(previous,steps,np.where(partial,(pt-z[i])[:,None],0j))
    rot=steps*derivative(a)
    local=(pt-z[i])*derivative(f*a[i])*f
    da=np.where(previous,rot+1j*(pt[:,None]-z[1:]),np.where(partial,local[:,None],0j))
    end_j=np.r_[steps[:-1],rot+1j*(z[-1]-z[1:])]
    J=np.column_stack([dL[:,:-1],da])-pt[:,None]/z[-1]*end_j
    return (J*norm[:,None].conj()).real

def optimise(target,L,a,zero=(),coarse=False):
    # Continuation from least squares to peak error. No raster or reference smoothing.
    x=np.r_[np.log(L[:-1]/L[-1]),a]
    keep=np.ones(len(x),bool)
    for i0 in zero:keep[len(L)-1+i0]=False
    x[~keep]=0.
    def evaluate(x):
        lengths,angles=polar(x)
        z,hd,size=native(lengths,angles,target[-1])
        return z,size,angles,projections(target,z,hd,size,angles)
    z,size,angles,info=evaluate(x)
    passes=((2,9),(5,4)) if coarse else ((2,11),(5,7),(12,7),(25,7),(52,8),(105,7))
    for power,loops in passes:
        damp=.0001
        for _ in range(loops):
            err,i,f,pt,norm=info
            jac=normal_jacobian(z,angles,i,f,pt,norm)
            jac[:,~keep]=0.
            peak=max(float(np.max(np.abs(err))),1e-10)
            base=np.abs(err/peak)
            weight=np.maximum(base**(power-2),1e-12)
            M=jac.T*weight
            H=M@jac
            step=np.linalg.solve(H+np.diag(damp*(1+np.diag(H))),-M@err)
            if np.max(abs(step))<2e-6:break
            step*=min(1,.6/np.max(abs(step)))
            e0=np.mean(base**power)
            for rate in (1.,.5,.25,.125,.0625,.03125,.015625):
                y=x+step*rate
                if max(abs(y[len(L)-1:]))>3.139:continue
                s,n,t,q=evaluate(y)
                if min(n)<.20 or max(n)>4*abs(target[-1]):continue
                e=np.inf if np.max(abs(q[0]))>3*peak else np.mean(abs(q[0]/peak)**power)
                if e<e0:
                    x,z,size,angles,info=y,s,n,t,q
                    damp=max(damp*.25,1e-10)
                    break
            else:
                damp*=15
                if damp>.5:break
    return z,angles,np.abs(info[0])

def seeds(v,k):
    dz=np.diff(v[:,:2],axis=0)
    angles=4*np.arctan(v[:-1,2])
    lens=np.linalg.norm(dz,axis=1)/np.sinc(.5*angles/np.pi)
    n=len(lens)
    def merge(ends):
        points=np.r_[0.,ends]
        ya=np.interp(points,np.r_[0.,lens.cumsum()],np.r_[0.,angles.cumsum()])
        return np.diff(points),np.diff(ya)
    yield merge(np.linspace(0,sum(lens),k+1)[1:])
    if k==1:return
    for keep in itertools.islice(itertools.combinations(range(1,n),k-1),35):
        cut=np.r_[0,keep,n].astype(int)
        yield np.diff(np.r_[0.,lens.cumsum()][cut]),np.diff(np.r_[0.,angles.cumsum()][cut])

def points(v):
    return np.asarray(v,float)[:,:2]

def probe(image,guide,side,search,M,origin):
    # Extra, interleaved source cuts. The optimiser never sees these points.
    base,n,_=trace.normals(guide)
    mid=(base[1:]+base[:-1])/2
    nm=n[:-1]+n[1:]
    nm/=np.linalg.norm(nm,axis=1)[:,None]
    q,ok,_,red=trace.observe(image,mid,nm*(-1 if side=="left" else 1),search)
    return q@M.T+origin,ok,red

def turns(v):
    a=4*np.arctan(np.asarray(v)[:-1,2])
    b=np.sign(a[np.abs(a)>1e-6])
    return int(np.count_nonzero(np.diff(b)))

def measure(v,obs,ids,extra,tol):
    if not np.isfinite(v).all() or not np.allclose(points(v)[[0,-1]],obs[[0,-1]],atol=1e-7,rtol=0):
        raise ValueError("endpoints changed")
    screen=trace.verify(v,obs,ids,tol)
    # All old stations are now constraints. Do not claim them as validation.
    screen.pop("held_count")
    screen.pop("held_max_m")
    line=geom.dense(v,step=.022,sag=.0004)
    check,seq=trace.project(extra,line)
    if len(check)<2 or np.min(np.diff(seq))<-.02:raise ValueError("invalid probe coverage or order")
    return dict(screen=screen,extra_n=len(check),extra_peak=float(max(check)),
                extra_p90=float(np.percentile(check,90)),mean=float(np.mean(check)),
                ok=bool(screen['within_screen'] and max(check)+.0004<=tol))

def candidates(v,obs,k):
    # Try alternate contiguous merges. Re-optimise split positions, not just radii.
    target=obs-v[0,:2]
    target=target[:,0]+1j*target[:,1]
    opt=[]
    starts=list(seeds(v,k))
    if len(starts)>5:
        # Use only a sparse preview to rank basins. No preview can approve a curve.
        preview=target[np.linspace(0,len(target)-1,min(90,len(target))).astype(int)]
        rank=[]
        for j,(L,a) in enumerate(starts):
            try:
                _,_,err=optimise(preview,L,np.clip(a,-3.10,3.10),coarse=True)
                rank.append((float(max(err)),j))
            except (ValueError,np.linalg.LinAlgError,FloatingPointError):
                continue
        starts=[starts[j] for _,j in sorted(rank)[:3]]
    for L,a in starts:
        if np.max(abs(a))>=np.pi:a=np.clip(a,-3.10,3.10)
        try:
            z,turn,err=optimise(target,L,a)
        except (ValueError,np.linalg.LinAlgError,FloatingPointError):
            continue
        if np.isfinite(err).all():
            opt.append((float(max(err)),z,turn))
    if not opt:return []
    opt.sort(key=lambda r:r[0])
    prelim=opt[:4]
    # Retain an existing straight tail if it can be fitted equally well.
    if k>1 and abs(v[-2,2])<1.e-10:
        _,z,a=opt[0]
        L=abs(np.diff(z))/np.sinc(a/(2*np.pi))
        z,a,err=optimise(target,L,a,[k-1])
        if max(err)<=opt[0][0]+1e-4:
            prelim.insert(0,(float(max(err)),z,a))
    solutions=[]
    for peak,z,ang in prelim:
        shape=np.column_stack([z.real+v[0,0],z.imag+v[0,1],np.tan(np.r_[ang,0.]/4)])
        shape[[0,-1],:2]=v[[0,-1],:2]
        if not any(np.allclose(shape,c[1],atol=.0001,rtol=0.) for c in solutions):
            solutions.append((peak,shape))
    return solutions

def reduce_run(v,obs,ids,extra,tol,locked=False):
    prior=measure(v,obs,ids,extra,tol)
    record={'before':prior,'trials':[]}
    if locked:
        record['decision']='control_locked'
        return v,record
    # Avoid adding a tiny compensating arc to make the point count look better.
    min_chord=min(float(min(np.linalg.norm(np.diff(points(v),axis=0),axis=1))),4*tol)
    for k in range(1,len(v)-1):
        options=candidates(v,obs,k)
        log={'segments':k,'best_sample_peak':min((o[0] for o in options),default=None)}
        record['trials'].append(log)
        for peak,u in options:
            if peak>tol:
                log.setdefault('rejected','source_limit')
                continue
            if min(np.linalg.norm(np.diff(points(u),axis=0),axis=1))<min_chord:
                log.setdefault('rejected','short_compensating_arc')
                continue
            if turns(u)>turns(v):
                log.setdefault('rejected','added_reversal')
                continue
            try:check=measure(u,obs,ids,extra,tol)
            except ValueError as exc:
                log.setdefault('rejected',str(exc))
                continue
            if not check['ok']:
                log.setdefault('rejected','bidirectional_or_probe_limit')
                log.setdefault('screen',check)
                continue
            log.pop('rejected',None)
            log.update(screen=check,accepted=True)
            record['decision']='reduced'
            return u,record
    record['decision']='already_single' if len(v)==2 else 'keep_existing'
    return v,record

def digest(b):
    return hashlib.sha256(b).hexdigest()

def read_source(packet,folder):
    b=packet.read_bytes()
    spec=json.loads(b)
    data=json.loads((folder/'edge.json').read_bytes())
    ref=data['summary']
    img=(packet.parent/spec['image']['path']).read_bytes()
    path=folder/'edge.dxf'
    if (digest(b)!=ref['input_sha256'] or digest(img)!=ref['source']
            or digest(path.read_bytes())!=ref['reopened_sha256'] or spec['screen_m']!=ref['screen_m']):
        raise ValueError('source image, station packet or DXF version mismatch')
    im=cv2.imdecode(np.frombuffer(img,np.uint8),cv2.IMREAD_COLOR)
    if im is None or list(im.shape[1::-1])!=spec['image']['size_px']:raise ValueError('image unavailable')
    doc=ezdxf.readfile(path)
    if digest(path.read_bytes())!=ref['reopened_sha256']:raise ValueError('DXF changed')
    return spec,data,im,doc

def run(packet,folder,out,locked=()):
    start=time.perf_counter()
    if out.exists():raise FileExistsError(out)
    spec,data,image,doc=read_source(packet,folder)
    M,origin=np.asarray(spec['matrix']),np.asarray(spec['origin'])
    tol=spec['screen_m']
    rows=[];bindings={};seen=set()
    for item,ref in zip(data['runs'],spec['runs'],strict=True):
        if item['id']!=ref['id']:raise ValueError('wrong run')
        side=item['side'];g=ref['guide']
        if side not in ('left','right') or ref.get('side','auto') not in ('auto',side):raise ValueError('side mismatch')
        # Do not use the original guide as a shape constraint.
        search=int(ref.get('search_px',24))
        sign=-1 if side=='left' else 1
        _,src,mask,_,_,_=trace.pick(image,g,sign,search)
        obs_new,valid,red=probe(image,g,side,search,M,origin)
        for part in item['parts']:
            if 'handle' not in part:continue
            key=part['handle']
            if key in seen:raise ValueError('duplicate entity')
            seen.add(key)
            e=doc.entitydb[key]
            if e.dxftype()!='LWPOLYLINE' or e.closed:raise ValueError('only directed open edge runs')
            v=np.array(e.get_points('xyb'))
            if not np.allclose(v,part['vertices'],atol=1e-8,rtol=0):raise ValueError('wrong vertices')
            ids=np.asarray(part['samples'],int)
            if (len(ids)<8 or min(ids)<0 or max(ids)>=len(mask) or min(np.diff(ids))<=0 or
                not np.all(mask[ids]) or not np.allclose(src[ids],part['source_px'],atol=1.e-7,rtol=0)):
                raise ValueError('original pixel samples changed')
            if np.any(np.diff(ids)>1+int(ref.get('bridge_px',0))):raise ValueError('gap changed')
            for a,b in ref.get('exclude',[]):
                if item['guide_stations'][ids[0]]<=b and item['guide_stations'][ids[-1]]>=a:
                    raise ValueError('protected interface')
            obs=src[ids]@M.T+origin
            enter=ids[:-1][np.diff(ids)==1]
            use=enter[valid[enter]]
            extra=obs_new[use]
            reduced,rec=reduce_run(v,obs,ids,extra,tol,key in locked)
            if rec['decision']=='reduced':e.set_points(reduced,format='xyb')
            bindings[key]=(obs,ids,extra,reduced,e.dxf.layer)
            rec.update(handle=key,route=item['id'],side=side,original_segments=len(v)-1,
                       segments=len(reduced)-1,red_probe_count=int(np.sum(red[use])),
                       extra_undetected=len(enter)-len(use),kept_gaps=part['inferred_intervals'])
            rows.append(rec)
    if not rows or seen!={e.dxf.handle for e in doc.modelspace()} or not set(locked)<=seen:
        raise ValueError('incomplete set of previously traced edges')
    if not seen or any(not np.isfinite(r['before']['screen']['peak_m']) for r in rows):
        raise ValueError('invalid source evidence')
    out.mkdir(parents=True)
    path=out/'edge_min.dxf'
    doc.saveas(path)
    doc2=ezdxf.readfile(path)
    if doc2.audit().errors or len(doc2.modelspace())!=len(rows):raise ValueError('DXF audit')
    for rec in rows:
        key=rec['handle'];obs,ids,extra,v,layer=bindings[key]
        e=doc2.entitydb[key];u=np.array(e.get_points('xyb'))
        if e.dxf.layer!=layer or e.closed or not np.allclose(u,v,atol=1e-8,rtol=0):
            raise ValueError('changed during save')
        rec['after']=measure(u,obs,ids,extra,tol)
        if rec['decision']=='reduced' and not rec['after']['ok']:raise ValueError('readback rejected')
    status='EDGE_REVIEW_REQUIRED' if any(not x['after']['ok'] for x in rows) else 'REDUCED_EDGE_CANDIDATE'
    ref=data['summary']
    summary=dict(status=status,algorithm_sha=digest(Path(__file__).read_bytes()),
        old_report_sha=digest((folder/'edge.json').read_bytes()),method='fewest_found_fixed_endpoints_tangent_line_arc',
        input_dxf=ref['reopened_sha256'],source=ref['source'],packet=ref['input_sha256'],
        final_dxf=digest(path.read_bytes()),screen_m=tol,runs=len(rows),
        fixed_ends=len(rows)*2,interior_before=sum(r['original_segments']-1 for r in rows),
        interior_after=sum(r['segments']-1 for r in rows),
        inherited_source_gaps={r['id']:r['not_verified'] for r in data['runs']},
        original_segments=sum(r['original_segments']for r in rows),segments=sum(r['segments']for r in rows),
        old_points=sum(r['after']['screen']['visible']for r in rows),probe_points=sum(r['after']['extra_n']for r in rows),
        extra_unmeasured=sum(r['extra_undetected']for r in rows),
        peak_m=max(r['after']['screen']['peak_m']for r in rows),
        probe_max_m=max(r['after']['extra_peak']for r in rows),elapsed_s=round(time.perf_counter()-start,3))
    (out/'reduce.json').write_text(json.dumps(dict(summary=summary,parts=rows),ensure_ascii=False,
                                        allow_nan=False,indent=2),encoding='utf8')
    return summary

if __name__=='__main__':
    ap=argparse.ArgumentParser(description='按已生成的单侧边线及同版原图试减节点。只输出新 DXF 和对照回执。')
    ap.add_argument('--input',required=True,type=Path,help='原取边输入 JSON')
    ap.add_argument('--from-edge',required=True,type=Path,help='含 edge.json、edge.dxf 的已核取边目录')
    ap.add_argument('--out',required=True,type=Path,help='新的输出目录')
    ap.add_argument('--keep',nargs='*',default=[],help='有固定内部控制、方向或半径的保留对象句柄')
    args=ap.parse_args()
    reply=run(args.input,args.from_edge,args.out,set(h.upper()for h in args.keep))
    print(json.dumps(reply,ensure_ascii=False))
    raise SystemExit(0 if reply['status']=='REDUCED_EDGE_CANDIDATE' else 2)
