"""Exact specified-radius tangent fillet between oriented native curve chains.
Unlike a cosmetic smoother this never shrinks the requested radius to force a fit.
Input A approaches the corner; B leaves it. Both retained sides are explicit.
"""
import math,numpy as np
from fit_source_edges import geometry,end_angles,wrap
from native_curve_parts import lengths
from round_native_road_joins import intersections,fraction,foot,norm,j
def signed_locus(a,b,g,r,turn):
 if g:
  signed=g[1]-math.copysign(1,g[3])*turn*r
  if abs(signed)<1e-9:return None
  return ('circle',g[0],abs(signed))
 return ('line',a+turn*r*j(norm(b-a)),norm(b-a))
def signed_foot(g,a,b,center,r,turn):
 if g:return g[0]+g[1]*math.copysign(1,g[1]-math.copysign(1,g[3])*turn*r)*norm(center-g[0])
 return foot(g,a,b,center)
def direction(g,a,b,p):return norm(b-a) if g is None else math.copysign(1,g[3])*j(norm(p-g[0]))
def exact_fillet(A,B,radius,max_trim=None):
 if math.dist(A[-1][:2],B[0][:2])>1e-5:raise ValueError('CORNER_ENDPOINTS_NOT_COINCIDENT')
 delta=wrap(end_angles(B)[0]-end_angles(A)[1])
 if abs(delta)<math.radians(.05):return {'status':'already_tangent'}
 turn=math.copysign(1,delta);interior=math.pi-abs(delta)
 if max_trim is None:max_trim=min(20.,max(5.,2*radius/max(math.tan(interior/2),.03)+2.))
 la=lengths(A);lb=lengths(B);sa=np.r_[0.,np.cumsum(la)];sb=np.r_[0.,np.cumsum(lb)];total=sa[-1];candidates=[]
 for i,(aa,ab) in enumerate(zip(A,A[1:])):
  if total-sa[i+1]>max_trim:continue
  a=np.array(aa[:2]);b=np.array(ab[:2]);ga=geometry(a,b,aa[2]);locusA=signed_locus(a,b,ga,radius,turn)
  if locusA is None:continue
  for k,(ba,bb) in enumerate(zip(B,B[1:])):
   if sb[k]>max_trim:continue
   c=np.array(ba[:2]);d=np.array(bb[:2]);gb=geometry(c,d,ba[2]);locusB=signed_locus(c,d,gb,radius,turn)
   if locusB is None:continue
   for center in intersections(locusA,locusB):
    p=signed_foot(ga,a,b,center,radius,turn);q=signed_foot(gb,c,d,center,radius,turn);u=fraction(ga,a,b,p);v=fraction(gb,c,d,q)
    if not(-1e-8<=u<=1+1e-8 and -1e-8<=v<=1+1e-8):continue
    u=float(np.clip(u,0,1));v=float(np.clip(v,0,1));cutA=float(total-(sa[i]+la[i]*u));cutB=float(sb[k]+lb[k]*v)
    if not(1e-7<cutA<=max_trim and 1e-7<cutB<=max_trim):continue
    t0=math.atan2(p[1]-center[1],p[0]-center[0]);t1=math.atan2(q[1]-center[1],q[0]-center[0]);sweep=turn*((turn*(t1-t0))%(2*math.pi))
    if not(1e-6<abs(sweep)<math.pi):continue
    tangA=turn*j(norm(p-center));tangB=turn*j(norm(q-center));err=max(np.linalg.norm(tangA-direction(ga,a,b,p)),np.linalg.norm(tangB-direction(gb,c,d,q)))
    if err>1e-6:continue
    candidates.append({'status':'exact_radius_fillet','radius':radius,'center':center.tolist(),'vertices':[(float(p[0]),float(p[1]),math.tan(sweep/4)),(float(q[0]),float(q[1]),0.)],'trim_A':cutA,'trim_B':cutB,'A_segment':i,'B_segment':k,'sweep_degrees':math.degrees(sweep),'tangent_vector_error':float(err)})
 if not candidates:raise ValueError('SPECIFIED_RADIUS_DOES_NOT_FIT_RETAINED_CURVES')
 return min(candidates,key=lambda x:x['trim_A']+x['trim_B'])
