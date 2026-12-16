"""Refit a pinned, visible edge against the source raster with a distance budget.
No changes to the source, opposite side, width, centreline, or annotations.
"""
import argparse, json, math, sys, time
from pathlib import Path
import numpy as np
import cv2, ezdxf
import simplify_visible_edge as sj
import trace_visible_edge as te
import fit_source_edges as geom


def linprog(*args,**kwargs):
    from scipy.optimize import linprog as lp
    return lp(*args,**kwargs)

def params(v):
 a=np.arctan(v[:-1,2])*4
 return np.linalg.norm(np.diff(v[:,:2],axis=0),axis=1)/np.sinc(a/(2*np.pi)),a
def assess(v,p):
 L,a=params(v)
 z0=p-v[0,:2];t=z0[:,0]+1j*z0[:,1];dz=v[:,:2]-v[0,:2];z=dz[:,0]+1j*dz[:,1]
 hd=np.diff(z)*np.exp(-.5j*a);hd/=abs(hd)
 return sj.projections(t,z,hd,L,a)[0]
def initial(v,fracs):
 L,a=params(v)
 knots=np.r_[0.,np.asarray(fracs)*sum(L),sum(L)]
 lens=np.diff(knots)
 turns=np.diff(np.interp(knots,np.r_[0.,L.cumsum()],np.r_[0.,a.cumsum()]))
 raw,_,_=sj.native(lens,turns,complex(*(v[-1,:2]-v[0,:2])))
 return np.column_stack([raw.real+v[0,0],raw.imag+v[0,1],np.tan(np.r_[turns,0.]/4.)])
def flex(v,p,goal=.092,maxit=12,limit=.95,radius=2.,debug=False,freeze=1,shape_weight=.15,mean_weight=2.,direction=0):
 L,a=params(v);n=len(a);tar=p-p[0];target=tar[:,0]+1j*tar[:,1]
 def eva(L,a):
  z,hd,size=sj.native(L,a,target[-1]);err,i,f,pt,norm=sj.projections(target,z,hd,size,a)
  return z,size,err,i,f,pt,norm
 def merit(L,a,e):
  return 500*max(goal,max(abs(e)))+np.sum(abs(np.diff(a/L)))+shape_weight*sum(abs(a))+mean_weight*np.mean(abs(e))
 z,L,d,i,f,pt,norm=eva(L,a);trust=.08
 for it in range(maxit):
  base=merit(L,a,d)
  if debug:print(it, round(max(abs(d)),5),round(base,5),end=' ')
  bins=np.linspace(0,len(d),1+min(len(d),max(40,6*n)),dtype=int)
  active=np.unique([k+j for k,l in zip(bins,bins[1:]) for j in (d[k:l].argmin(),d[k:l].argmax())])
  J=sj.normal_jacobian(z,a,i[active],f[active],pt[active],norm[active]);gap=d[active]
  # Differential of relative length, including rescaling to the pinned endpoint.
  E=np.eye(2*n-1)
  T=E[n-1:]
  dz=np.diff(z)
  rel=np.vstack([E[:n-1],np.zeros(2*n-1)])
  rel-=np.real(np.r_[dz[:-1],dz*sj.derivative(a)+1j*(z[-1]-z[1:])]/z[-1])
  D=np.diff((T-a[:,None]*rel)/L[:,None],axis=0)
  reg=np.vstack([D,T]);b0=np.r_[np.diff(a/L),a]
  if mean_weight:
   mid=bins[:-1];G=sj.normal_jacobian(z,a,i[mid],f[mid],pt[mid],norm[mid])
   reg=np.vstack([reg,G]);b0=np.r_[b0,d[mid]]
  obj=np.r_[np.zeros(2*n-1),500.,np.ones(n-1),np.full(n,shape_weight),np.full(len(bins)-1 if mean_weight else 0,mean_weight/(len(bins)-1))]
  A=np.vstack([J,-J,-rel,T-rel*(L/radius)[:,None],-T-rel*(L/radius)[:,None]])
  b=np.r_[-gap,gap,1-limit/L,L/radius-a,L/radius+a]
  if direction in (-1,1):
   A=np.r_[A,-direction*T]
   b=np.r_[b,direction*a]
  pad=np.zeros((len(A),len(reg)+1))
  pad[:len(J)*2,0]=-1
  R=np.c_[reg,np.zeros(len(reg))]
  A=np.vstack([np.c_[A,pad],np.c_[R,-np.eye(len(reg))],np.c_[-R,-np.eye(len(reg))]])
  b=np.r_[b,-b0,b0]
  bound=0 if it<freeze else trust
  sol=linprog(obj,A,b,bounds=[(-bound,bound)]*(n-1)+[(-.6,.6)]*n+[(goal,None)]+[(0,None)]*len(reg),method='highs')
  if not sol.success:break
  eff=np.r_[sol.x[:n-1],0];da=sol.x[n-1:2*n-1]
  best=None;value=base
  for rate in (1.,.5,.25,.125,.0625,.03125):
   na=a+rate*da
   if max(abs(na))>=3.1:continue
   trial=eva(L*np.exp(rate*eff),na)
   t=merit(trial[1],na,trial[2])
   if t<value and min(trial[1])>=limit*.985 and min(trial[1]/np.maximum(abs(na),1.e-8))>=radius*.98:
    best=(na,trial);value=t;fraction=rate
    if t<base-.02:break
  if best is not None:
   a,(z,L,d,i,f,pt,norm)=best
   if it>=freeze:trust=min(trust*(1.35 if fraction>=.5 else .65),.2)
  elif it>=freeze:
   trust*=.28
  if trust<.0006:break
 if debug:print()
 return np.column_stack([z.real+p[0,0],z.imag+p[0,1],np.tan(np.r_[a,0.]*.25)])
def sparse(v,p,tol=.094,maxit=8,weight=.05):
 # A piecewise constant curvature solution with a sparse set of changes.
 L,a=params(v)
 n=len(a);tar=p-p[0];target=tar[:,0]+1j*tar[:,1]
 def assess0(L,a):
  z,hd,l=sj.native(L,a,target[-1])
  err,i,f,pt,norm=sj.projections(target,z,hd,l,a)
  return z,l,err,i,f,pt,norm
 z,L,d,i,f,pt,norm=assess0(L,a)
 for _ in range(maxit):
  # Interval constraints are active on both sides of the fitted edge.
  bins=np.linspace(0,len(d),1+min(len(d),max(45,5*n)),dtype=int)
  active=np.unique([k+j for k,l in zip(bins,bins[1:]) for j in (d[k:l].argmin(),d[k:l].argmax())])
  jac=sj.normal_jacobian(z,a,i[active],f[active],pt[active],norm[active])[:,n-1:]
  N=3*n
  J=np.zeros((len(active),N));J[:,:n]=jac
  U=np.r_[J,-J];U[:,-1]=-1.
  rhs=np.r_[-d[active],d[active]]
  scale=1./L
  D=np.diff(np.diag(scale),axis=0)
  dif=np.r_[D,np.eye(n)]
  C=np.c_[dif,-np.eye(2*n-1),np.zeros(2*n-1)]
  A=np.r_[U,C,C-2*np.c_[dif,np.zeros((2*n-1,2*n))]]
  b=np.r_[rhs,-dif@a,dif@a]
  obj=np.r_[np.zeros(n),np.ones(n-1),np.full(n,weight),300.]
  sol=linprog(obj,A,b,bounds=[(-2.95-x,2.95-x)for x in a]+[(0.,None)]*(2*n-1)+[(tol,None)],method='highs')
  if not sol.success:break
  da=sol.x[:n]
  a+=da
  z,L,d,i,f,pt,norm=assess0(L,a)
  if max(abs(da))<1e-6:break
 splits0=np.r_[0,np.where(abs(np.diff(a/L))>1.e-6)[0]+1,n]
 turn=np.diff(np.r_[0.,np.cumsum(a)][splits0])
 z=z[splits0]
 return np.column_stack([z.real+p[0,0],z.imag+p[0,1],np.tan(np.r_[turn,0.]*.25)])
def uniform0(v,width):
 L,a=params(v);size=np.ceil(L/width).astype(int)
 fracs=np.concatenate([x+np.linspace(0,d,s+1)[1:]for x,d,s in zip(np.r_[0.,L.cumsum()[:-1]],L,size)])[:-1]/sum(L)
 return initial(v,fracs)
def merge(v,k):
 L,a=params(v)
 j=np.delete(np.arange(len(L)+1),k)
 ll=np.diff(np.r_[0.,L.cumsum()][j]);turns=np.diff(np.r_[0.,a.cumsum()][j])
 z,_,_=sj.native(ll,turns,complex(*(v[-1,:2]-v[0,:2])))
 return np.column_stack([z.real+v[0,0],z.imag+v[0,1],np.tan(np.r_[turns,0.]/4)])
def prune(v,p,tol=.097,stop=2,tries=3,**kwargs):
 track=[v];opt=kwargs.copy()
 while len(v)>stop+1:
  L,a=params(v);delta=abs(np.diff(a/L))*(L[:-1]*L[1:]/(L[:-1]+L[1:]))**2
  best=None;score=1e5
  for j in np.argsort(delta)[:tries]:
   vv=merge(v,j+1)
   new=flex(vv,p,goal=tol-.001,freeze=1,maxit=10,**opt)
   l,t=params(new);peak=max(abs(assess(new,p)))
   val=peak+.0015*sj.turns(new)+.005*sum(abs(np.diff(t/l)))+.01*(min(l)<1.)
   if peak<=tol and val<score:
    best=new;score=val
    if sj.turns(new)<=sj.turns(v) and peak<tol-.0005:break
  if best is None:break
  v=best;track.append(v)

 return track

def material_roles(image,base,n,raw,visible,red):
    # Evidence on either side of a short obstruction, not the fitted curve.
    import cv2
    rr=np.arange(-5.,5.1,.5)
    signed=((raw-base)*n).sum(axis=1)
    at=np.arange(len(visible))
    def shoulders(ix):
        g=(ix>=0)&(ix<len(at))
        slots=np.clip(ix,0,len(at)-1)
        g&=visible[slots]&~red[slots]
        vals=np.where(g,signed[slots],0.)
        count=g.sum(axis=1)
        return vals.sum(1)/np.maximum(count,1),count
    left,lc=shoulders(at[:,None]-np.arange(7,15))
    right,rc=shoulders(at[:,None]+np.arange(7,15))
    support=(lc>=5)&(rc>=5)&(abs(left-right)<3.5)
    ref=(left+right)*.5
    predicted=base+n*ref[:,None]
    def colour(p):
        return cv2.remap(image,(p[:,None,:]+rr[None,:,None]*n[:,None,:]).astype('f'),None,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE).astype(float).transpose(2,0,1)
    B,G,R=colour(predicted)
    foliage=(G-B>30)&(R-B>30)&(G>=R-35)
    protrudes=foliage[:,6:10].sum(1)>=2
    crown=support & ~red & (ref-signed>1.0)&protrudes&(foliage[:,10:16].sum(1)>=4)
    b,g,r=colour(raw)
    shadow=(r<204)&(r-b<7)&(abs(g-b)<21)&(b>100)
    outer=((g-b>25)&(g>r-20))
    shade=visible&~red&(shadow[:,2:9].sum(1)>=3)&(outer[:,12:18].sum(1)>=4)
    # The normal offsets are relative to a curved guide. Use physical
    # image coordinates, not those offsets, to extrapolate across leaves.
    for i in np.flatnonzero(crown):
        ix=at[(np.abs(at-i)>=4)&(np.abs(at-i)<=12)&visible&~red&~crown]
        if np.sum(ix<i)>=3 and np.sum(ix>i)>=3:
            basis=np.column_stack([np.ones(len(ix)),ix-i])
            reg=np.linalg.lstsq(basis,raw[ix],rcond=None)[0]
            residual=np.linalg.norm(basis@reg-raw[ix],axis=1)
            weight=1./np.maximum(residual,.75)
            predicted[i]=np.linalg.lstsq(basis*weight[:,None],raw[ix]*weight[:,None],rcond=None)[0][0]
    return crown,shade,predicted
def finalfit(old,p0,p,threshold):
    # Coarse knot discovery, then refine all errors, including the former check cuts.
    length=float(sum(params(old)[0]))
    spacing=max(1.5,length/43)
    pool=[]
    def offer(v):
        if max(abs(assess(v,p)))<threshold*.99:pool.append(v)
    offer(old)
    if pool:return old
    def polish(v):
        size=params(v)[0]
        options=dict(limit=min(min(size)*.92,1.18),radius=1.80 if length<40 else 2.5,mean_weight=2.,shape_weight=.4)
        return flex(v,p,goal=round(threshold*.93,8),freeze=1,maxit=16,**options)
    if len(old)<=3:
        offer(polish(old))
        if pool:return pool[0]
    for step in (spacing,spacing*.8):
        ini=sparse(uniform0(old,step),p0,round(threshold*.94,8),weight=.05)
        if max(abs(assess(ini,p0)))>1.1*threshold:continue
        hist=prune(ini,p0,round(threshold*.978,8),stop=2,tries=3,radius=2.5 if length>40 else 1.8,limit=min(params(ini)[0])*.95,mean_weight=1.5)
        for v in hist[::-1][:3]:
            offer(polish(v))
            if pool:break
        if pool:break
    if not pool:
        offer(polish(old))
    return pool[0] if pool else old

def precision(old,baseline,coarse,dense,source,goal):
    if max(abs(assess(baseline,dense)))<goal*.99:
        return baseline,'preserved'
    # Try a change of radii first. Retain straight terminals if the source permits.
    length,turn=params(old)
    terminal=[i for i in {0,len(length)-1} if turn[i]==0.]
    if terminal or len(length)>2:
        t=source-source[0]
        z,angles,_=sj.optimise(t[:,0]+1j*t[:,1],length,turn,zero=terminal)
        v=np.column_stack([z.real+source[0,0],z.imag+source[0,1],np.tan(np.r_[angles,0.]/4.)])
        if (max(abs(assess(v,dense)))<goal*.982 and sj.turns(v)<=sj.turns(old)
             and min(params(v)[0])>=min(min(length),1.)):
            return v,'redistributed'
    v=finalfit(old,coarse,dense,goal)
    if sj.turns(v)>sj.turns(old):
        l,_=params(v)
        if sj.turns(old)==0:
            # Preserve an originally monotone turn. Keep straight intervals admissible.
            seed=initial(old,np.cumsum(l)[:-1]/sum(l))
            w=flex(seed,dense,goal=round(.93*goal,8),limit=min(.95,min(l)),radius=2.,
                   direction=np.sign(sum(turn)),freeze=2,maxit=18)
        else:
            w=flex(v,dense,goal=round(.956*goal,8),limit=min(1.1,min(l)),radius=1.8,
                   maxit=18,shape_weight=1.,mean_weight=1.)
        if sj.turns(w)<sj.turns(v) and max(abs(assess(w,dense)))<goal*.986:v=w
    # A vanishing turn is a native line, not a bogus kilometre-radius arc.
    L,T=params(v)
    T[abs(T)<1.e-6]=0.
    z,_,_=sj.native(L,T,complex(*(old[-1,:2]-old[0,:2])))
    simple=np.column_stack([z.real+old[0,0],z.imag+old[0,1],np.tan(np.r_[T,0.]*.25)])
    if max(abs(assess(simple,dense)))<goal*.99:v=simple
    return v,'local_refit'

def transition_samples(image,b,n,keep,mask,M,O,search=24):
 left=np.asarray(keep);adj=np.arange(len(b)-1)
 patch=np.zeros(len(b),bool)
 for x in np.flatnonzero(mask):
    patch[max(0,x-4):x+5]=True
 ids=adj[np.isin(adj,left)&(patch[:-1]|patch[1:])]
 if not len(ids):return np.empty((0,2))
 if len(ids)>90:
     return np.vstack([transition_samples(image,b,n,group,mask,M,O,search) for group in np.array_split(ids,1+len(ids)//90)])
 # Contrast can change in sub-pixel steps at leaf tips. Check both sides of a transition.
 t=np.repeat(ids,64);f=np.tile((np.arange(64)+.5)/64,len(ids))[:,None]
 mid=(1-f)*b[t]+f*b[t+1];normal=(1-f)*n[t]+f*n[t+1];normal/=np.linalg.norm(normal,axis=1)[:,None]
 q,ok,_,_=te.observe(image,mid,normal,search)
 return q[ok]@M.T+O

def guard_detail(v,work,cache,goal):
    # Concentrate finer sampling at either a jump or a high approach to the limit.
    ids=work['ids'];obs=work['raw']
    e=assess(v,obs)
    near=ids[abs(e)>.63*goal]
    boundary=ids[:-1][abs(np.diff(e))>.45*goal]
    mask=np.zeros(len(cache[0]),bool)
    mask[np.r_[near,boundary]]=True
    detail=cache[-2](ids[:-1][np.diff(ids)==1],mask)
    work['detail']=detail
    if len(detail)==0:return v
    errs=abs(assess(v,detail))
    if max(errs)<goal:return v
    # A sharp shift requires the same high-resolution challenge across the whole run.
    detail=cache[-2](ids[:-1][np.diff(ids)==1],np.ones_like(mask))
    work['detail']=detail
    errs=abs(assess(v,detail))
    use=np.unique(np.r_[np.arange(0,len(detail),30),np.flatnonzero(errs>.92*goal)])
    p=work['dense']
    target=np.vstack([p[:-1],detail[use],p[-1:]])
    # Restrict tiny radii and keep the number of editable joints unchanged.
    proposal=flex(v,target,goal=round(.98*goal,8),limit=1.,radius=2.0,maxit=22,
                  shape_weight=.2,mean_weight=2.)
    if max(abs(assess(proposal,detail)))<goal and max(abs(assess(proposal,p)))<goal:
        return proposal
    return v

def refine_shoulder(v,work,goal):
    # If an isolated tip hides a small part of the edge, check sub-pixel
    # transitions without promoting any foliage pixel into an editable vertex.
    extra=work['tips']
    if not len(extra):return v
    err=abs(assess(v,extra))
    if max(err)<.99*goal:return v
    q=work['dense']
    use=np.unique(np.r_[np.arange(0,len(extra),8),np.argsort(err)[-30:]])
    target=np.vstack([q[:-1],extra[use],q[-1:]])
    w=flex(v,target,goal=round(.96*goal,8),limit=1.,radius=2.5,shape_weight=.4,maxit=20)
    def accepted(u):
        return (max(abs(assess(u,target)))<goal*.992 and max(abs(assess(u,extra)))<goal*.992 and
            sj.turns(u)<=sj.turns(v)+1 and all(g.get('check',True) for g in bridge_review(u,work,goal)))
    if accepted(w):return w
    L,a=params(v)
    line=geom.dense(v,step=.025,sag=.0004)
    foot=int(np.argmin(np.linalg.norm(line-extra[np.argmax(err)],axis=1)))
    # One same-sense support set back from the obstruction. No knots at the hidden tip.
    existing=np.cumsum(L)[:-1]/sum(L)
    for direction in (-1.,1.):
        candidate=foot/len(line)+direction*max(1.,sum(L)*.005)/sum(L)
        if min(abs(np.r_[0.,existing,1.]-candidate))*sum(L)<1.:continue
        seed=initial(v,sorted(list(existing)+[candidate]))
        q=work['quarters'];focus=np.vstack([q[:-1],extra[::9],extra[err>.8*goal],q[-1:]])
        u=flex(seed,focus,goal=round(.96*goal,8),limit=1.,radius=9.,maxit=12,shape_weight=.55)
        if accepted(u):return u
    return v

def observations(image,ref,row,M,origin):
    b,n,_=te.normals(ref['guide'])
    n*=1 if row['side']=='right' else -1
    search=int(ref.get('search_px',24))
    raw,ok,_,red=te.observe(image,b,n,search)
    crown,shadow,pred=material_roles(image,b,n,raw,ok,red)
    dense={}
    for frac in (0.125,.25,.375,.50,.625,.75,.875,.09,.34,.59,.84):
        v=n[:-1]*(1-frac)+n[1:]*frac
        v/=np.linalg.norm(v,axis=1)[:,None]
        q,use,unused,flags=te.observe(image,b[:-1]*(1-frac)+b[1:]*frac,v,search)
        dense[frac]=(q@M.T+origin,use)
    tip=lambda ids:transition_samples(image,b,n,ids,crown,M,origin,search)
    return raw,ok,red,crown,shadow,pred@M.T+origin,dense,lambda ids,mask:transition_samples(image,b,n,ids,mask,M,origin,search),tip

def collect(part,cache,M,origin):
    raw,ok,red,crown,shadow,pred,dense,__,tip=cache
    ids=np.asarray(part['samples'],int)
    if not ok[ids].all() or not np.allclose(raw[ids],part['source_px'],atol=1.e-7,rtol=0):
        raise ValueError('source observations changed')
    obs=raw[ids]@M.T+origin
    eligible=ids[:-1][np.diff(ids)==1]
    errors=[]
    def sample(fracs,original=True):
        sub=[ids] if original else []
        points=[obs] if original else []
        for f0 in fracs:
            q,mask=dense[f0];pick=eligible[mask[eligible]]
            sub.append(pick+f0);points.append(q[pick])
            errors.extend((eligible[~mask[eligible]]+f0).tolist())
        st=np.hstack(sub)
        return np.vstack(points)[np.argsort(st)]
    mixed=sample([.5])
    quarters=sample([.25,.5,.75])
    training=sample(np.arange(1,8)/8.)
    blind=sample([.09,.34,.59,.84],False)
    if not len(blind):raise ValueError('no independent visible sections')
    gaps=[]
    for a,b in part['inferred_intervals']:
        probe=np.arange(a+1,b)
        is_crown=bool(crown[probe].all()) and not red[probe].any()
        gaps.append(dict(interval=[a,b],role='canopy' if is_crown else 'unconfirmed',
                         guide=pred[probe].tolist() if is_crown else []))
    return dict(raw=obs,ids=ids,tips=tip(eligible),mixed=mixed,quarters=quarters,dense=training,blind=blind,
                shadow=obs[shadow[ids]],crown=crown[ids],gaps=gaps,
                other_missing=sorted(set(errors)),dark_visible=ids[shadow[ids]].tolist())

def check_edge(v,work):
    # Bound the two-way distance along each *visible* measured span. With
    # arc-length parameter s the norm of d²x/ds² is curvature. The linear
    # interpolation remainder is bounded by max(curvature)*span²/8.
    p=work['raw']
    if not np.allclose(v[[0,-1],:2],p[[0,-1]],rtol=0,atol=1.e-7):raise ValueError('pinned end moved')
    L,a=params(v)
    if min(L)<1.e-6 or max(abs(a))>=np.pi:raise ValueError('degenerate primitive')
    te.check_simple(geom.dense(v,.033,.0004))
    z0=p-v[0,:2];t=z0[:,0]+1j*z0[:,1]
    z=v[:,:2]-v[0,:2];z=z[:,0]+1j*z[:,1]
    hd=np.diff(z)*np.exp(-.5j*a);hd/=abs(hd)
    e,i,f,pt,norm=sj.projections(t,z,hd,L,a)
    endoff=abs(t-pt)
    s=np.r_[0.,L.cumsum()][i]+f*L[i]
    if np.min(np.diff(s))<-1.e-7:raise ValueError('projection reverses')
    mask=np.diff(work['ids'])==1
    kap=abs(a)/L
    local=np.maximum(kap[i[:-1]],kap[i[1:]])
    for q in np.flatnonzero(np.diff(i)>1):
        local[q]=max(kap[i[q]:i[q+1]+1])
    bound=np.maximum(endoff[1:],endoff[:-1])+local*np.diff(s)**2/8.
    turn=max([abs(geom.wrap(geom.end_angles(v[ii-1:ii+1])[1]-geom.end_angles(v[ii:ii+2])[0]))for ii in range(1,len(v)-1)]+[0.])
    if turn>1e-6:raise ValueError('non tangent joint')
    return dict(two_way_bound=float(max(bound[mask])),joint_error_rad=turn,
                min_radius=float(min(L/np.maximum(1.e-15,abs(a)))),min_length=float(min(L)))

def met(v,points):
    err=abs(assess(v,points))
    return dict(n=len(err),peak=float(max(err)),p90=float(np.percentile(err,90)))

def evaluate_case(v,work):
    q=check_edge(v,work)
    for name in ('mixed','dense','blind','shadow','tips','detail'):
        if len(work[name]):q[name]=met(v,work[name])
    q.update(segments=len(v)-1,reversals=int(sj.turns(v)))
    q['maximum']=max(q['two_way_bound'],q['dense']['peak'],q['blind']['peak'],q.get('tips',{}).get('peak',0.),q.get('detail',{}).get('peak',0.))
    return q
def bridge_review(v,work,tol):
    # No new joint may be driven by a canopy silhouette inside the gap.
    L,angle=params(v)
    z=v[:,:2]-v[0,:2];z=z[:,0]+1j*z[:,1]
    hd=np.diff(z)*np.exp(-.5j*angle);hd/=abs(hd)
    p=work['raw']-v[0,:2]
    _,idxs,frac,_,_=sj.projections(p[:,0]+1j*p[:,1],z,hd,L,angle)
    chain=idxs+frac
    knots=np.arange(1,len(v)-1)
    idx=work['ids']
    result=[]
    for gap in work['gaps']:
        a,b=gap['interval'];row=dict(interval=[a,b],role=gap['role'])
        if gap['role']=='canopy':
            lo,hi=chain[np.searchsorted(idx,[a,b])]
            row['extra_joint']=bool(np.any((lo<knots)&(knots<hi)))
            row['trend_only_m']=met(v,np.array(gap['guide']))['peak']
            row['check']=not row['extra_joint'] and row['trend_only_m']<tol
        result.append(row)
    return result

def run(packet,folder,base,out,goal,keep=()):
    import scipy
    if out.exists():raise FileExistsError(out)
    if not np.isfinite(goal) or goal<=0:raise ValueError("positive metre limit required")
    start=time.perf_counter()
    spec,source,image,drawing=sj.read_source(packet,folder)
    reduced=json.loads((base/'reduce.json').read_bytes())
    path=base/'edge_min.dxf';r=reduced['summary']
    if (r['source']!=source['summary']['source'] or r['input_dxf']!=source['summary']['reopened_sha256']
        or r['packet']!=source['summary']['input_sha256'] or sj.digest(path.read_bytes())!=r['final_dxf']):
        raise ValueError("different edge stage")
    if goal>r['screen_m']:raise ValueError("do not loosen the original tolerance")
    keep=set(keep)|{q['handle']for q in reduced['parts']if q['decision']=='control_locked'}
    doc=ezdxf.readfile(path)
    if sj.digest(path.read_bytes())!=r['final_dxf']:raise ValueError('changed input')
    M=np.array(spec['matrix']);origin=np.array(spec['origin'])
    rows=[];items={};witness=[];prior=[]
    for ref,row in zip(spec['runs'],source['runs'],strict=True):
        if row['id']!=ref['id'] or row['side'] not in ('left','right'):raise ValueError('wrong run')
        cache=observations(image,ref,row,M,origin)
        for part in row['parts']:
            if 'handle' not in part:continue
            key=part['handle'];entity=doc.entitydb[key]
            if key in items or entity.dxftype()!='LWPOLYLINE' or entity.closed:
                raise ValueError('not a unique open edge')
            original=np.asarray(drawing.entitydb[key].get_points('xyb'))
            if not np.allclose(original,part['vertices'],atol=1.e-8,rtol=0):raise ValueError('wrong edge geometry')
            old=np.array(entity.get_points('xyb'))
            work=collect(part,cache,M,origin)
            work["detail"]=np.empty((0,2))
            before=evaluate_case(old,work)
            if key in keep:v,decision=old,'protected'
            else:
                v,decision=precision(original,old,work['quarters'],work['dense'],work['mixed'],goal)
                polished=refine_shoulder(v,work,goal)
                if polished is not v:v,decision=polished,'canopy_margin_refit'
                challenge=guard_detail(v,work,cache,goal)
                if challenge is not v:v,decision=challenge,'transition_refit'
                if len(work['detail']):before['detail']=met(old,work['detail'])
            v[[0,-1],:2]=old[[0,-1],:2]
            candidate=evaluate_case(v,work)
            gaps=bridge_review(v,work,goal)
            # A fitted candidate is not a source recovery. A doubtful join is not committed.
            if (any(not g.get('check',True) for g in gaps) or
                (candidate['maximum']>=goal and candidate['maximum']>=before['maximum'])):
                v,decision=old,'review'
            entity.set_points(v,format='xyb')
            rec=dict(handle=key,route=row['id'],side=row['side'],decision=decision,before=before,
                     red=part.get('red_near',[]),shade=work['dark_visible'],unread=work['other_missing'],
                     crown_candidates=work['ids'][work['crown']].tolist(),bridge_trials=gaps)
            rows.append(rec);items[key]=(work,v,old,entity.dxf.layer)
    if not items or set(items)!={e.dxf.handle for e in doc.modelspace()} or not set(keep)<=set(items):
        raise ValueError("wrong entity set")
    out.mkdir(parents=True)
    new=out/'edge_precision.dxf'
    doc.saveas(new);doc2=ezdxf.readfile(new)
    if doc2.audit().errors or len(doc2.modelspace())!=len(rows):raise ValueError("reopen failed")
    for rec in rows:
        key=rec['handle'];work,v,old,layer=items[key]
        e=doc2.entitydb[key]
        u=np.array(e.get_points('xyb'))
        if e.closed or e.dxf.layer!=layer or not np.allclose(u,v,atol=1e-8,rtol=0):
            raise ValueError("readback mismatch")
        check=evaluate_case(u,work)
        rec['after']=check
        rec['bridges']=bridge_review(u,work,goal)
        rec['inside_limit']=check['maximum']<goal and all(x.get('check',True) for x in rec['bridges'])
        witness.append(abs(assess(u,work['blind'])))
        prior.append(abs(assess(old,work['blind'])))
    status='EDGE_REFINEMENT_CANDIDATE' if all(x['inside_limit']for x in rows) else 'CHECK_REQUIRED'
    def total(field):
        q=np.concatenate(prior if field=='before'else witness)
        return dict(segments=sum(r[field]['segments'] for r in rows),
          points=sum(r[field]['mixed']['n']for r in rows),
          original_peak=max(r[field]['mixed']['peak'] for r in rows),
          detail_peak=max(r[field].get('detail',{}).get('peak',0)for r in rows),
          detail_n=sum(r[field].get('detail',{}).get('n',0)for r in rows),
          bound=max(r[field]['two_way_bound']for r in rows),
          shade_n=sum(r[field].get('shadow',{}).get('n',0)for r in rows),
          tip_peak=max(r[field].get('tips',{}).get('peak',0)for r in rows),
          tip_n=sum(r[field].get('tips',{}).get('n',0)for r in rows),
          full_n=sum(r[field]['dense']['n']for r in rows),full_peak=max(r[field]['dense']['peak']for r in rows),
          blind_n=len(q),blind_p90=float(np.percentile(q,90)),blind_peak=float(np.max(q)))
    summary=dict(status=status,goal_m=goal,before=total('before'),after=total('after'),
        source=r['source'],input_sha256=r['final_dxf'],output_sha256=sj.digest(new.read_bytes()),
        program_sha256=sj.digest(Path(__file__).read_bytes()),scipy=scipy.__version__,
        inherited_gaps=r.get('inherited_source_gaps',{}),elapsed_s=round(time.perf_counter()-start,3))
    (out/'precision.json').write_text(json.dumps(dict(summary=summary,runs=rows),ensure_ascii=False,
            allow_nan=False,indent=2),encoding='utf8')
    return summary

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='原彩平单侧边线精度优化，固定真实端点，原可见边全量复查。')
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--from-edge',type=Path,required=True)
    parser.add_argument('--from-reduced',type=Path,required=True)
    parser.add_argument('--max-m',type=float,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--keep',nargs='*',default=[])
    parser.add_argument('--solver-dir',type=Path,help='本机已安装的 SciPy 所在父目录，仅本次进程使用')
    cfg=parser.parse_args()
    if cfg.solver_dir:sys.path.append(str(cfg.solver_dir.resolve(strict=True)))
    try:import scipy.optimize
    except ImportError:parser.error("需要 SciPy。已有独立依赖目录可用 --solver-dir 指定。")
    reply=run(cfg.input,cfg.from_edge,cfg.from_reduced,cfg.out,cfg.max_m,[s.upper() for s in cfg.keep])
    print(json.dumps(reply,ensure_ascii=False))
    raise SystemExit(0 if reply['status']=='EDGE_REFINEMENT_CANDIDATE' else 2)
