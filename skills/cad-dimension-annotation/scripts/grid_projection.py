"""Top-view WCS, DCS and paper coordinates. DWG twist is in radians."""
import math
def angle(v):
    t=float(v.get('TwistAngle',0))
    if (not math.isfinite(t) or not math.isfinite(v['CustomScale']) or v['CustomScale']<=0
            or list(v['dir'])!=[0,0,1] or v.get('PerspectiveOn') or v.get('NonRectClipOn')):
        raise ValueError('需要矩形顶视正投影视口及真实比例')
    return math.remainder(t,math.tau)
def center(v):
    t=angle(v);c,s=math.cos(t),math.sin(t);x,y=v['view'][:2];p,q=v['target'][:2]
    return p+c*x+s*y,q-s*x+c*y
def basis(t):
    c,s=math.cos(t),math.sin(t)
    return (c,s),(-s,c)
def relative(v):
    t=angle(v);c,s=math.cos(t),math.sin(t);scale=v['CustomScale']
    tx,ty=v['target'][:2];vx,vy=v['view'][:2]
    def xy(p):
        x,y=p[0]-tx,p[1]-ty
        return ((c*x-s*y-vx)*scale,(s*x+c*y-vy)*scale)
    return xy
def pdf(v,window):
    import numpy as np
    local=relative(v)
    shift=np.array([v['paper'][0]-window[0],window[3]-v['paper'][1]])
    def project(p):return shift+np.asarray(local(p))*[1,-1]
    project.twist=angle(v)
    return project
