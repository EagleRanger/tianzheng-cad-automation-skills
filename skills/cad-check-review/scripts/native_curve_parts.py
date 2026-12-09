"""Exact LINE/ARC polyline slicing by metric station; no dense output geometry."""
import math
import numpy as np
from fit_source_edges import geometry
from road_endpoint_contacts import closest,reverse
from round_native_road_joins import fraction
def lengths(v):
 result=[]
 for a,b in zip(v,v[1:]):
  g=geometry(a[:2],b[:2],a[2]);result.append(g[1]*abs(g[3]) if g else math.dist(a[:2],b[:2]))
 return result
def station(v,p,tolerance=1e-5):
 q,k=closest(v,p)
 if np.linalg.norm(q-np.array(p))>tolerance:raise ValueError('POINT_NOT_ON_ASSIGNED_CURVE')
 ls=lengths(v);a,b=v[k:k+2];g=geometry(a[:2],b[:2],a[2]);f=float(np.clip(fraction(g,np.array(a[:2]),np.array(b[:2]),q),0,1));return sum(ls[:k])+ls[k]*f
def slice_curve(v,start=0.,stop=None):
 ls=lengths(v);total=sum(ls);stop=total if stop is None else stop
 if start< -1e-6 or stop>total+1e-6 or stop-start<1e-7:raise ValueError('EMPTY_OR_OUTSIDE_CURVE_SLICE')
 start=max(0,start);stop=min(total,stop);out=[];base=0.
 for i,(a,b) in enumerate(zip(v,v[1:])):
  length=ls[i];lo=max(start,base);hi=min(stop,base+length)
  if hi-lo>1e-8:
   f0=(lo-base)/length;f1=(hi-base)/length;p=np.array(a[:2]);q=np.array(b[:2]);g=geometry(p,q,a[2])
   if g:
    c,r,t,sw=g;pp=c+r*np.array([math.cos(t+sw*f0),math.sin(t+sw*f0)]);qq=c+r*np.array([math.cos(t+sw*f1),math.sin(t+sw*f1)]);bulge=math.tan(sw*(f1-f0)/4)
   else:pp=p+(q-p)*f0;qq=p+(q-p)*f1;bulge=0.
   if f0<1e-10:pp=p
   if f1>1-1e-10:qq=q
   if out:
    if np.linalg.norm(np.array(out[-1][:2])-pp)>1e-5:raise ValueError('SLICE_GAP')
    out[-1]=(*pp,bulge)
   else:out.append((*pp,bulge))
   out.append((*qq,0.))
  base+=length
 return out
