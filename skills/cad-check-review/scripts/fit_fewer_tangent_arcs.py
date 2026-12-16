"""Compress a smooth native line/arc run using a G1 circular spline.
Endpoints stay fixed; arc lengths/turns are solved together, so close bends can
be represented by one larger arc without separately dragging join vertices.
Requires numpy only. Not a semantic junction or raster detector.
"""
import math
import numpy as np
from fit_source_edges import dense,geometry,deviation,wrap,merge_cocircular

def least_squares(fun,x,bounds,max_nfev=180,ftol=1e-7,xtol=1e-7,gtol=1e-7):
    """Bounded damped Gauss-Newton; independently verify output error below."""
    from types import SimpleNamespace
    low,high=bounds;x=np.clip(np.asarray(x,float),low,high);r=fun(x);cost=float(r@r);lam=.01
    for iteration in range(max_nfev):
        jac=np.empty((len(r),len(x)))
        for k in range(len(x)):
            step=1e-5*max(1,abs(x[k]));xx=x.copy();xx[k]=min(high[k],x[k]+step)
            if xx[k]==x[k]:xx[k]=max(low[k],x[k]-step)
            jac[:,k]=(fun(xx)-r)/(xx[k]-x[k])
        jtj=jac.T@jac;gradient=jac.T@r
        if np.max(np.abs(gradient))<gtol:break
        delta=np.linalg.solve(jtj+lam*np.diag(np.maximum(np.diag(jtj),1e-6)),-gradient)
        proposal=np.clip(x+delta,low,high);rr=fun(proposal);cc=float(rr@rr)
        if cc<cost:
            change=cost-cc;x,r,cost=proposal,rr,cc;lam=max(1e-8,lam/3)
            if change<ftol*max(1,cost) or np.linalg.norm(delta)<xtol:break
        else:
            lam*=8
            if lam>1e12:break
    return SimpleNamespace(x=x,nfev=iteration+1,cost=cost)

def reduce_run(vertices,max_vertices,tolerance=.30,end_tangent=None,reference_points=None,*,free_paving=False):
 v=[(x['x'],x['y'],x['bulge']) for x in vertices];origin=np.array(v[0][:2]);vs=[(x-origin[0],y-origin[1],b) for x,y,b in v]
 ref=dense(vs,.20) if reference_points is None else np.asarray(reference_points,float)-origin
 dif=np.linalg.norm(np.diff(ref,axis=0),axis=1);station=np.r_[0,np.cumsum(dif)];L=station[-1]
 ref_end=ref[-1];a,b=vs[:2];alpha0=math.atan2(b[1]-a[1],b[0]-a[0])-2*math.atan(a[2])
 lengths=[];turns=[]
 for a,b in zip(vs,vs[1:]):
  g=geometry(a[:2],b[:2],a[2]);lengths.append(g[1]*abs(g[3]) if g else math.dist(a[:2],b[:2]));turns.append(4*math.atan(a[2]))
 def construct(z,k,with_residual=False):
  ls=z[:k-1];ts=z[k-1:2*k-2];p=np.array([0.,0.]);alpha=alpha0+(z[-1] if free_paving else 0.);parts=[];out=[]
  for li,theta in zip(ls,ts):
   out.append((p[0],p[1],math.tan(theta/4)))
   end=p+li*np.sinc(theta/(2*math.pi))*np.array([math.cos(alpha+theta/2),math.sin(alpha+theta/2)])
   parts.append((p.copy(),alpha,li,theta));p=end;alpha+=theta
  chord=ref_end-p;c=float(np.linalg.norm(chord));delta=wrap(math.atan2(chord[1],chord[0])-alpha);theta=2*delta
  last_length=c if abs(theta)<1e-8 else c*abs(theta)/(2*max(1e-8,abs(math.sin(theta/2))))
  parts.append((p.copy(),alpha,last_length,theta));out.append((p[0],p[1],math.tan(theta/4)));out.append((ref_end[0],ref_end[1],0.))
  if not with_residual:return out
  total=sum(x[2] for x in parts);res=[];acc=0.
  for p,alpha,li,theta in parts:
   u=np.linspace(0,1,12,endpoint=False);a=theta*u
   predicted=p+(li*u*np.sinc(a/(2*math.pi)))[:,None]*np.stack([np.cos(alpha+a/2),np.sin(alpha+a/2)],axis=1)
   s=(acc+li*u)/max(total,1e-8)*L;target=np.stack([np.interp(s,station,ref[:,0]),np.interp(s,station,ref[:,1])],axis=1)
   res.extend((predicted-target).ravel());acc+=li
  res.extend([max(0,abs(parts[-1][3])-2.85)*20,(total-L)*.2])
  if free_paving:
   # Free material spans only. Deter gratuitous reversals and short end stubs.
   turns_per_m=np.asarray([a[3]/max(.01,a[2]) for a in parts])
   res.extend(.26*np.diff(turns_per_m))
   res.extend(.12*turns_per_m)
   res.extend([max(0,min(1.,L/k*.34)-a[2])*2 for a in parts])
  if end_tangent is not None:res.append(wrap(parts[-1][1]+parts[-1][3]-end_tangent)*max(20.,L*5.))
  return np.asarray(res)
 best=None;trials=[]
 for k in range(max(2,max_vertices-1),1,-1):
  cut=np.linspace(0,len(lengths),k+1).round().astype(int)
  li=np.array([sum(lengths[cut[i]:cut[i+1]]) for i in range(k)])
  ti=np.array([sum(turns[cut[i]:cut[i+1]]) for i in range(k)])
  z=np.r_[np.maximum(li[:-1],.2),np.clip(ti[:-1],-2.8,2.8)]
  low=np.r_[np.full(k-1,.15),np.full(k-1,-2.85)];high=np.r_[np.full(k-1,L),np.full(k-1,2.85)]
  if free_paving:
   low=np.r_[low,-.40];high=np.r_[high,.40];z=np.r_[z,0.]
  sol=least_squares(lambda z:construct(z,k,True),z,bounds=(low,high),max_nfev=180,ftol=1e-7,xtol=1e-7,gtol=1e-7)
  proposed=merge_cocircular(construct(sol.x,k))
  try:err,bound=deviation(proposed,ref)
  except ValueError:err,bound=math.inf,math.inf
  trials.append({'arcs':k,'max_bound_m':bound,'iterations':sol.nfev})
  last=proposed[-2:];end_angle=math.atan2(last[1][1]-last[0][1],last[1][0]-last[0][0])+2*math.atan(last[0][2])
  end_ok=end_tangent is None or abs(wrap(end_angle-end_tangent))<=math.radians(.1)
  if free_paving:
   chords=np.linalg.norm(np.diff(np.asarray(proposed)[:,:2],axis=0),axis=1)
   if min(chords)<min(.65,L/k*.18):continue
  if bound<=tolerance and end_ok and all(abs(x[2])<1 for x in proposed[:-1]):
   best={'vertices':[{'x':float(x+origin[0]),'y':float(y+origin[1]),'bulge':float(b)} for x,y,b in proposed],
         'observed_max_deviation_m':err,'conservative_sampling_bound_m':bound,'primitive_count':len(proposed)-1}
  elif best is not None:break
 if best is None:raise ValueError('NO_REDUCTION_WITHIN_TOLERANCE: '+str(trials))
 best.update(trials=trials, old_vertices=len(vertices), status='FIT_CANDIDATES_NOT_DESIGN_ACCEPTANCE',
             reference_basis='input_curve_only' if reference_points is None else 'supplied_working_points')
 return best
