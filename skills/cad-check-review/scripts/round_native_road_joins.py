"""Local tangent fillets of LINE/ARC road loops; preserves primitive geometry.
Only call for identified smooth road junctions, never arbitrary true corners.
"""
import math
import numpy as np
from fit_source_edges import geometry,wrap

def cross(a,b):return float(a[0]*b[1]-a[1]*b[0])
def norm(v):return v/np.linalg.norm(v)
def j(v):return np.array([-v[1],v[0]])
def tangent(a,b,bulge,end):
 g=geometry(a,b,bulge)
 if g:return math.copysign(1,g[3])*j(norm((b if end else a)-g[0]))
 return norm(b-a)
def fraction(g,a,b,p):
 if not g:return float((p-a)@(b-a)/((b-a)@(b-a)))
 angle=math.atan2(p[1]-g[0][1],p[0]-g[0][0]);delta=angle-g[2]
 if g[3]>0:delta%=2*math.pi
 else:delta=-((-delta)%(2*math.pi))
 return delta/g[3]
def locus(a,b,g,r,side):
 if g:
  radius=g[1]-math.copysign(1,g[3])*side*r
  if radius<=0:return None
  return ('circle',g[0],radius)
 return ('line',a+side*r*j(norm(b-a)),norm(b-a))
def intersections(a,b):
 if a[0]=='line' and b[0]=='line':
  den=cross(a[2],b[2])
  return [] if abs(den)<1e-10 else [a[1]+a[2]*cross(b[1]-a[1],b[2])/den]
 if a[0]=='line':a,b=b,a
 if b[0]=='line':
  c,R=a[1],a[2];p,t=b[1],b[2];along=float((c-p)@t);foot=p+along*t;h2=R*R-float((foot-c)@(foot-c))
  if h2<0:return []
  return [foot+math.sqrt(h2)*t,foot-math.sqrt(h2)*t]
 c,R=a[1],a[2];d,S=b[1],b[2];v=d-c;D=np.linalg.norm(v)
 if D<1e-9 or D>R+S or D<abs(R-S):return []
 t=(R*R-S*S+D*D)/(2*D);h2=R*R-t*t
 if h2<-.000001:return []
 foot=c+t*v/D;off=math.sqrt(max(0,h2))*j(v/D)
 return [foot+off,foot-off]
def foot(g,a,b,c):
 if g:return g[0]+g[1]*norm(c-g[0])
 t=norm(b-a);return a+t*float((c-a)@t)

def fillet(a,q,b,ba,bb,budget=.08):
 ga=geometry(a,q,ba);gb=geometry(q,b,bb)
 ta=tangent(a,q,ba,True);tb=tangent(q,b,bb,False)
 delta=math.atan2(cross(ta,tb),float(ta@tb))
 if abs(delta)<math.radians(.05) or abs(delta)>math.radians(175):return None
 side=math.copysign(1,delta)
 # Displacement bound is checked below; start with the largest useful local radius.
 r=min(2.,budget/max(1e-7,1/math.cos(abs(delta)/2)-1))
 for _ in range(12):
  la=locus(a,q,ga,r,side);lb=locus(q,b,gb,r,side)
  if la and lb:
   for center in sorted(intersections(la,lb),key=lambda x:np.linalg.norm(x-q)):
    pa,pb=foot(ga,a,q,center),foot(gb,q,b,center)
    ua,ub=fraction(ga,a,q,pa),fraction(gb,q,b,pb)
    if not(.15<ua<.999999 and .000001<ub<.85):continue
    aa=math.atan2(pa[1]-center[1],pa[0]-center[0]);ab=math.atan2(pb[1]-center[1],pb[0]-center[0])
    sweep=(ab-aa)%(2*math.pi) if side>0 else -((aa-ab)%(2*math.pi))
    if abs(sweep)>=math.pi:continue
    if np.linalg.norm(side*j(norm(pa-center))-tangent(a,pa,math.tan(ga[3]*ua/4) if ga else 0,True))>1e-5:continue
    if abs(np.linalg.norm(q-center)-r)>budget+1e-7:continue
    return (pa,pb,math.tan(ga[3]*ua/4) if ga else 0,math.tan(sweep/4),math.tan(gb[3]*(1-ub)/4) if gb else 0,r)
  r*=.65
 return None

def round_loop(vertices,protected_points=(),budget=.08):
 v=[dict(x) for x in vertices];changes=[];original=[(x['x'],x['y']) for x in v]
 # Original junctions only; never recurse through newly created tangent joins.
 for p in original:
  idx=next((i for i,x in enumerate(v) if math.dist((x['x'],x['y']),p)<1e-8),None)
  if idx is None or any(math.dist(p,z)<.35 for z in protected_points):continue
  prev=v[idx-1];q=v[idx];nxt=v[(idx+1)%len(v)]
  a=np.array([prev['x'],prev['y']]);qq=np.array([q['x'],q['y']]);b=np.array([nxt['x'],nxt['y']])
  f=fillet(a,qq,b,prev['bulge'],q['bulge'],budget)
  if not f:continue
  pa,pb,ba,bf,bb,r=f;prev['bulge']=ba
  v[idx:idx+1]=[{'x':float(pa[0]),'y':float(pa[1]),'bulge':ba*0+bf}, {'x':float(pb[0]),'y':float(pb[1]),'bulge':bb}]
  changes.append({'original':p,'radius':r,'max_corner_displacement_budget':budget})
 return v,changes
