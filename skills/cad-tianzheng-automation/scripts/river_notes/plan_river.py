"""Apply after tiling. The project supplies named reaches, not screen angles."""
import numpy as np, math
def validate(b,msg):
 if not b:raise ValueError(msg)
def arrow(r):
 parts=r.get('part',[])
 validate(len(parts)==3 and all(len(p)==2 for p in parts),'unrecognized symbol')
 pts=sorted((np.asarray(p,float) for p in parts),key=lambda u:-math.dist(*u))
 a,b=pts[0]
 end=next((p for p in (a,b) if all(min(math.dist(p,v)for v in z)<1.e-5 for z in pts[1:])),None)
 validate(end is not None,'no common arrowhead')
 t=b if math.dist(end,a)<1e-5 else a
 vec=end-t;wings=[max(z,key=lambda p:math.dist(p,end))-end for z in pts[1:]]
 validate(np.linalg.norm(vec)>.001 and all(np.dot(v,vec)<0 for v in wings) and np.prod([np.linalg.det([vec,v])for v in wings])<0,'ambiguous wings')
 return t,end
def orient(chain,anchor,flow):
 pos=chain.project(Point(anchor));step=min(9.,chain.length/3)
 d=np.subtract(chain.interpolate(min(chain.length,pos+step)).coords[0],chain.interpolate(max(pos-step,0)).coords[0])
 validate(np.linalg.norm(d)>0,'degenerate bank')
 unit=d/np.linalg.norm(d)
 if unit@flow<0:unit=-unit
 validate(unit@flow>math.cos(math.radians(24)),'river flow conflict')
 return unit
def project(v,point):
 validate(v['on'] and v['locked'] and v['dir']==[0,0,1] and not v['perspective'] and not v['clip'],'not a supported viewport')
 c,s=math.cos(v['twist']),math.sin(v['twist'])
 return (np.subtract(point,v['target'])@np.array([[c,s],[-s,c]])-v['view'])*v['z']+v['pc']
def axes(v):
 return v['pc']+v['view']+v['target']+[v['z'],v['twist'],v['w'],v['h']]
