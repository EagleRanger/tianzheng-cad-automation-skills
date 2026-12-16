"""Remeasure paired source edges without a candidate axis. The initial profile
targets light neutral pavement in a calibrated colour plan. No DWG access.
"""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np

def _values(a,ndim,tail=()):
    q=np.asarray(a,float)
    if q.ndim!=ndim or not len(q) or (tail and q.shape[-len(tail):]!=tail) or not np.isfinite(q).all():
        raise ValueError('缺少有限取样值或点列维数错误')
    return q

def corridor(image,guide,stations,matrix,origin,reference_indices,reference_edges,raw_edges,protected=()):
    """Independent image-edge observations. No fitted arc, target residual or CAD width is an input."""
    import cv2
    path=_values(guide,2,(2,));xp=np.arange(len(path))
    matrix=_values(matrix,2,(2,2));origin=_values(origin,1,(2,))
    stations=_values(stations,1);reference_indices=_values(reference_indices,1)
    reference_edges=_values(reference_edges,3,(2,2))
    absent=np.array([row is None for row in raw_edges])
    raw_edges=_values([np.zeros((2,2)) if row is None else row for row in raw_edges],3,(2,2))
    if len(stations)!=len(raw_edges) or len(reference_edges)!=len(reference_indices):
        raise ValueError('测站与边点数量不一致')
    if not np.all(np.diff(stations)>0) or not np.all(np.diff(reference_indices)>0):
        raise ValueError('测站不递增')
    if (min(stations[0],reference_indices[0])<0 or max(stations[-1],reference_indices[-1])>xp[-1]
            or abs(np.linalg.det(matrix))<1e-14 or np.linalg.cond(matrix)>10):
        raise ValueError('测站越界或配准矩阵退化')
    protected=set(protected)
    if not protected.issubset(set(stations)):raise ValueError('保护位置不在本批测站内')
    def scan(ind):
        return np.stack([np.interp(ind,xp,col) for col in path.T],axis=1)
    m=scan(stations);t=scan(stations+3)-scan(stations-3)
    if np.any(np.linalg.norm(t,axis=1)<1e-9):raise ValueError('导线切向不明')
    n=np.c_[-t[:,1],t[:,0]]/np.linalg.norm(t,axis=1)[:,None]
    r=np.arange(-32,32.125,.125);points=m[:,None,:]+n[:,None,:]*r[None,:,None]
    tex=cv2.remap(image,points[:,:,0].astype('f'),points[:,:,1].astype('f'),cv2.INTER_LINEAR).astype(float)
    b,g,R=tex.transpose(2,0,1)
    strict=np.minimum.reduce([b-162,g-175,R-184,43-R+b,R-g+3])
    samples=np.array(raw_edges,copy=True);evidence=[]
    samples[absent]=np.nan
    widths=np.linalg.norm(reference_edges[:,1]-reference_edges[:,0],axis=1)
    for i,x in enumerate(stations):
        if x in protected:
            evidence.append('protected');continue
        j=np.searchsorted(reference_indices,x)
        if not 0<j<len(reference_indices) or reference_indices[j]-reference_indices[j-1]>1.01:
            evidence.append('unbracketed');continue
        mix=(x-reference_indices[j-1])/(reference_indices[j]-reference_indices[j-1])
        estimated=reference_edges[j-1]*(1-mix)+reference_edges[j]*mix
        h=np.linalg.norm(n[i]@matrix.T)
        d0=(m[i]@matrix.T+origin)
        d=n[i]@matrix.T/h
        prior=(estimated-d0)@d/h
        raw=prior if absent[i] else (raw_edges[i]-d0)@d/h
        if min(prior[1]-prior[0],raw[1]-raw[0])<=0:raise ValueError('左右边不匹配')
        if np.any(abs(raw)>30) or (not absent[i] and np.linalg.norm((raw_edges[i]-d0)-raw[:,None]*d*h,axis=1).max()>h*.5):
            evidence.append('outside_profile');continue
        zone=points[i,(r>=min(raw[0],prior[0])-5)&(r<=max(raw[1],prior[1])+5)]
        if np.any(zone<0) or np.any(zone>=np.array(image.shape[1::-1])-1):
            evidence.append('outside_image');continue
        typical=np.median(widths[max(0,j-6):j+6])
        if not absent[i] and (raw[1]-raw[0])*h<typical+max(.16*typical,2.8*h):
            evidence.append('raw');continue
        score=strict[i]
        lo=np.where((score[:-1]<=0)&(score[1:]>0))[0]
        hi=np.where((score[:-1]>0)&(score[1:]<=0))[0]
        crosses=[[r[a]-score[a]*(r[a+1]-r[a])/(score[a+1]-score[a]) for a in ids] for ids in (lo,hi)]
        update=[]
        for k in (0,1):
            drift=abs(raw[k]-prior[k]);other=abs(raw[1-k]-prior[1-k])
            if not absent[i]:
                if drift<max(2.8,.12*(prior[1]-prior[0])) or (raw[k]-prior[k])*(2*k-1)<=0:continue
                # Allow for normal raster uncertainty. An unusually distant second
                # side needs direct material support and a dominant first-side jump.
                if other>min(2.5,max(1.8,drift/5)):
                    if other>min(drift/5,4) or not any(abs(q-raw[1-k])<=1 for q in crosses[1-k]):continue
            window=4.0 if absent[i] else min(3.0,drift*.55)
            slope=(1-2*k)*(tex[i,4:].mean(1)-tex[i,:-4].mean(1))
            steps=np.flatnonzero((slope[1:-1]>=slope[:-2])&(slope[1:-1]>=slope[2:])&(slope[1:-1]>=9))+1
            opts=list(crosses[k])
            method='material'
            if not opts or min(abs(q-prior[k]) for q in opts)>=(min(window,2.5) if absent[i] else window):
                opts.extend(r[steps+2])
                method='contrast'
            if not opts:continue
            trial=min(opts,key=lambda a:abs(a-prior[k]))
            if abs(trial-prior[k])<window:
                samples[i,k]=d0+trial*h*d
                update.append(method+'_'+str(k))
        if absent[i]:
            if len(update)==2 and (samples[i,1]-samples[i,0])@d/h>=5.5 and abs(np.linalg.norm(samples[i,1]-samples[i,0])-typical)<=max(.32*typical,3*h):
                evidence.append("gap_candidate");continue
            samples[i]=np.nan;evidence.append("gap_unresolved");continue
        if len(update)!=1 or (samples[i,1]-samples[i,0])@d/h<5.5 or abs(np.linalg.norm(samples[i,1]-samples[i,0])-typical)>abs((raw[1]-raw[0])*h-typical)+1e-6:
            samples[i]=raw_edges[i]
            evidence.append('ambiguous');continue
        evidence.append(update[0])
    return samples,evidence


def refit(vertices,observations,radius,*,alert_m):
    """Fixed end positions and bearings. Fit only the supplied training observations."""
    v=_values(vertices,2,(3,))
    observations=_values(observations,2,(2,))
    if not 0<alert_m or not np.isfinite([radius,alert_m]).all() or radius<=0 or len(observations)<3:
        raise ValueError('需要正的半宽、预警距离和足量观测')
    o=v[0,:2];b=v[:,:2]-o
    n=len(v)-1
    if n<1:raise ValueError("需要有效弧段")
    if n<3:return v.tolist()
    turns=4*np.arctan(v[:-1,2])
    lengths=np.linalg.norm(np.diff(b,axis=0),axis=1)/np.sinc(turns/(2*np.pi))
    if np.any(lengths<1e-6) or max(abs(turns))>=np.pi:raise ValueError('需要连续非零小弧')
    first=np.arctan2(*b[1,::-1])-turns[0]*.5
    chords=np.diff(b,axis=0)
    bearings=np.arctan2(chords[:,1],chords[:,0])
    if np.max(np.abs(np.angle(np.exp(1j*(bearings-turns*.5-first-np.r_[0.,np.cumsum(turns[:-1])])))))>1e-5:
        raise ValueError('真实转角需先切分，禁止跨角磨平')
    def directions(q):
        angle=first+np.cumsum(q)-q
        return angle,np.sinc(q/(2*np.pi))*np.exp(1j*(angle+q/2))
    _,vec=directions(turns)
    i,p=max(((i,p) for i in range(n) for p in range(i+1,n)),key=lambda ab:abs((vec[ab[0]]*vec[ab[1]].conjugate()).imag)*np.sqrt(lengths[ab[0]]*lengths[ab[1]]))
    if abs((vec[i]*vec[p].conjugate()).imag)<.08:return v.tolist()
    keep=np.delete(np.arange(n),[i,p]);end=complex(*b[-1]);obs=np.asarray(observations,float)-o
    pts=obs[:,0]+1j*obs[:,1];orig=b[:,0]+1j*b[:,1]
    def parts(x):
        T=turns.copy();T[:-1]+=x[n-2:];T[-1]-=sum(x[n-2:])
        a,step=directions(T);L=lengths.copy();L[keep]+=x[:n-2]
        gap=end-L[keep]@step[keep]
        L[[i,p]]=np.linalg.solve(np.array([step[[i,p]].real,step[[i,p]].imag]),[gap.real,gap.imag])
        return L,T,a,np.r_[0j,np.cumsum(L*step)]
    def objective(x):
        L,T,a,Z=parts(x)
        local=(pts[:,None]-Z[None,:-1])*np.exp(-1j*a)
        curv=T/np.maximum(L,1e-7)
        along=np.arctan2(curv*local.real,1-curv*local.imag)
        s=np.where(abs(curv)<1e-9,local.real,along/np.where(abs(curv)>1e-10,curv,1))
        s=np.clip(s,0,L);theta=s*curv
        diff=local-s*np.sinc(theta/(2*np.pi))*np.exp(1j*theta/2)
        d=np.min(np.abs(diff),axis=1)
        return np.r_[d,np.maximum(0,d-.95*alert_m)*26,abs(Z-orig),.09*(L-lengths),.30*(T-turns),
            25*np.maximum(abs(T)*(radius+.08)-L,0),25*np.maximum(.7*lengths-L,0),
            25*np.minimum(T*np.sign(turns),0)]
    bound=np.r_[np.minimum(lengths[keep]*.23,.60),np.minimum(abs(turns[:-1])*.75,.1)]
    if not np.all(bound>0):return v.tolist()
    x=np.zeros(len(bound));err=objective(x);damping=.01
    for _ in range(35):
        eps=1e-7
        jac=np.stack([(objective(x+d)-err)/eps for d in np.eye(len(x))*eps],axis=1)
        H=jac.T@jac
        update=np.linalg.solve(H+damping*np.diag(1+np.diag(H)),-jac.T@err)
        if np.linalg.norm(update)<1e-8:break
        y=np.clip(x+update,-bound,bound)
        other=objective(y)
        if other@other < err@err:
            x,err=y,other
            damping=max(1e-9,damping*.35)
        else:damping*=6
    for _ in range(8):
        L,T,a,Z=parts(x)
        if max(abs(Z-orig))<=.5 and min(T*turns)>0:break
        x*=.5
    if max(abs(T))>=np.pi:return v.tolist()
    if min(L-(radius+.04)*abs(T))<=0 or min(T*turns)<0 or max(abs(Z-orig))>.65:return v.tolist()
    return [[float(q.real+o[0]),float(q.imag+o[1]),float(np.tan(t/4))]for q,t in zip(Z,np.r_[T,0.])]

def measure(packet,base):
    import cv2
    spec=packet['image']
    blob=(Path(base)/spec['path']).read_bytes()
    sha=hashlib.sha256(blob).hexdigest()
    if sha!=spec['sha256']:raise ValueError('源图版本与采样不一致')
    image=cv2.imdecode(np.frombuffer(blob,np.uint8),cv2.IMREAD_COLOR)
    if image is None or list(image.shape[1::-1])!=spec['size_px']:raise ValueError('画布不匹配')
    if packet.get('profile')!='light-stone-on-colour-v1':raise ValueError('未指定适用材质')
    rows=[];seen=set()
    for run in packet['runs']:
        if not run['id'] or run['id'] in seen:raise ValueError('测线标识缺失或重复')
        seen.add(run['id'])
        if 'protected' not in run:raise ValueError('须列明该组真实变宽、口部保护站')
        pairs,why=corridor(image,run['guide'],run['stations'],packet['matrix'],packet['origin'],
            run['reference_indices'],run['reference_edges'],run['raw_edges'],run['protected'])
        rows.append(dict(id=run['id'],stations=run['stations'],raw_edges=run['raw_edges'],
            candidate_edges=[z.tolist() if np.isfinite(z).all() else None for z in pairs],method=why,check_stations=[x for x,n in zip(run['stations'],why)
                                                               if n not in ('raw','protected')]))
        if 'width_screen' in run:
            from fit_source_edges import check_offset_pair
            config=run['width_screen']
            width=float(config['width_m']);limit=float(config['edge_alert_m'])
            check_offset_pair(width,width,limit)
            flags=[]
            for at,points,how in zip(run['stations'],pairs,why):
                if not np.isfinite(points).all() or how in ('protected','outside_image','outside_profile','unbracketed'):
                    continue
                length=float(np.linalg.norm(points[1]-points[0]))
                test=check_offset_pair(length,width,limit)
                if test['conflict']:
                    flags.append(dict(station=at,measured_m=length,method=how,**test))
            rows[-1]['guide_width_warnings']=flags
        if 'trial_axis' in run:
            req=run['trial_axis']
            if run['protected'] or req.get('controls_split') is not True:
                raise ValueError('试拟合前必须按真实控制切分，受保护点不能进自由拼弧')
            out=refit(req['vertices'],np.mean(run['reference_edges'],axis=1),
                      req['half_width_m'],alert_m=req['alert_m'])
            rows[-1]['trial_vertices']=out
            rows[-1]['trial_status']='CANDIDATE_ONLY'
    if not rows:raise ValueError('测线为空')
    return dict(source=sha,automatic_geometry_change=False,status='MEASUREMENTS_ONLY',runs=rows)


def main():
    p=argparse.ArgumentParser(description='浅色铺面彩平单侧异常扩宽复测，仅输出证据。输入需图像指纹、配准、导线、原双边和保护站。')
    p.add_argument('--input',required=True,type=Path)
    p.add_argument('--out',required=True,type=Path)
    args=p.parse_args()
    raw=args.input.read_bytes();data=measure(json.loads(raw),args.input.parent)
    data['packet_sha256']=hashlib.sha256(raw).hexdigest()
    with args.out.open('x',encoding='utf8') as f:json.dump(data,f,allow_nan=False,ensure_ascii=False)
    print(json.dumps(dict(status=data['status'],rows=len(data['runs']),stations=sum(len(r['stations']) for r in data['runs']))))

if __name__=='__main__':
    main()
