"""Reuse a selected chain of the finished road boundary to close pavement.
Coordinates in metres. Input vertices are x,y,bulge, with explicit closure for loops.
"""
import math
import numpy as np
from fit_source_edges import geometry,dense
from round_native_road_joins import fraction

def chain(x,closed=False):
    v=np.array(x,float)
    if v.ndim!=2 or v.shape[1]!=3 or len(v)<2 or not np.isfinite(v).all():
        raise ValueError('invalid native chain')
    if min(np.linalg.norm(np.diff(v[:,:2],axis=0),axis=1))<1.e-8:raise ValueError('zero edge')
    if closed and math.dist(v[0,:2],v[-1,:2])>1.e-7:raise ValueError('open boundary')
    return v

def position(v,p,tol):
    hits=[]
    for i,(a,b) in enumerate(zip(v,v[1:])):
        g=geometry(a[:2],b[:2],a[2])
        for f in (0.,1.,np.clip(fraction(g,a[:2],b[:2],p),0,1)):
            if g:
                c,r,theta,s=g
                pt=c+r*np.array([math.cos(theta+s*f),math.sin(theta+s*f)])
            else:pt=a[:2]+(b[:2]-a[:2])*f
            hits.append((math.dist(pt,p),i+float(f)))
    distance,index=min(hits)
    if distance>tol:raise ValueError('free edge does not meet the intended finite curb')
    return index%(len(v)-1) if np.linalg.norm(v[0,:2]-v[-1,:2])<tol else index

def reversed_chain(q):
    return np.c_[q[::-1,:2],-np.r_[q[-2::-1,2],0.]]

def clockwise_run(v,x,y):
    n=len(v)-1
    if y<x:y+=n
    rows=[]
    for step in range(math.floor(x),math.ceil(y)):
        start=max(step,x)-step;stop=min(step+1,y)-step
        if stop-start<1.e-9:continue
        a,b=v[step%n:step%n+2]
        g=geometry(a[:2],b[:2],a[2])
        def point(t):
            if not g:return a[:2]+(b[:2]-a[:2])*t
            c,r,theta,s=g
            return c+r*np.array([math.cos(theta+s*t),math.sin(theta+s*t)])
        rows.append([*point(start),math.tan(math.atan(a[2])*(stop-start))])
        end=point(stop)
    if not rows:raise ValueError('empty shared edge')
    return np.array([*rows,[*end,0.]])

def close_at_curb(free,curb,via,tol=1.e-6):
    """A physical point on the required corner, not the shortest path, chooses the shared side."""
    v=chain(curb,True);q=chain(free)
    i=position(v,q[-1,:2],tol);j=position(v,q[0,:2],tol)
    k=position(v,np.array(via,float)[:2],tol)
    n=len(v)-1
    if min(abs(i-j),abs(i-k),abs(j-k))<1.e-7:raise ValueError('ambiguous contact or corner')
    cut=clockwise_run(v,i,j) if (k-i)%n<(j-i)%n else reversed_chain(clockwise_run(v,j,i))
    z=np.vstack([q[:-1],cut]);z[-1,:2]=z[0,:2]
    return chain(z,True)

def area(v):
    a=chain(v,True);p=a[:,:2]-a[0,:2]
    total=float(np.sum(p[:-1,0]*p[1:,1]-p[:-1,1]*p[1:,0]))
    for x,y in zip(a,a[1:]):
        g=geometry(x[:2],y[:2],x[2])
        if g:total+=g[1]**2*(g[3]-math.sin(g[3]))
    return abs(total)*.5

def check(free,curb,via,hatch,area_tol=1.e-4):
    from shapely.geometry import Polygon
    expected=close_at_curb(free,curb,via);actual=chain(hatch,True)
    # Keep both directions. A large patch elsewhere must not cancel a missing corner.
    def ring(v):
        g=Polygon(dense(v,.012,.000002))
        if not g.is_valid or g.area<=0:raise ValueError('invalid ring')
        return g
    a,b=ring(expected),ring(actual)
    lost=a.difference(b).area
    over=b.difference(a).area
    return dict(ok=bool(max(lost,over,abs(area(expected)-area(actual)))<=area_tol),
                expected_m2=area(expected),actual_m2=area(actual),missing_m2=lost,over_m2=over)


def fit_tangent_trend(curb,guide,radii,turn_sign,protected=(),max_tip_gap=None):
    """Pick finite supports from the two extremes of an observed continuous edge.
    One tangent arc may replace multiple interior arcs. Explicitly protected roles never move.
    """
    from road_endpoint_contacts import closest
    from round_native_road_joins import locus,intersections,foot
    from fit_source_edges import end_angles,wrap
    from shapely import LineString,points,distance
    v=chain(curb)
    g=np.asarray(guide,float)
    if g.ndim!=2 or len(g)<5 or not np.isfinite(g).all() or g.shape[1]!=2 or turn_sign not in (-1,1):
        raise ValueError('need registered edge points and directed turn')
    ends=[closest(v,t) for t in (g[0],g[-1])]
    i,j=sorted([b for _,b in ends])
    if j-i<2:raise ValueError('no compound span or guide crosses ring seam')
    if set(range(i,j+1))&set(protected):raise ValueError('protected interface')
    if max_tip_gap is not None and max(np.linalg.norm(q-p) for (q,_),p in zip(ends,[g[0],g[-1]]))>max_tip_gap:
        raise ValueError('guide not assigned to the correct finite interface')
    a,b=v[i:i+2];c,d=v[j:j+2]
    ga=geometry(a[:2],b[:2],a[2]);gb=geometry(c[:2],d[:2],c[2])
    def crop(x,u,z):
        return [*x[:2],math.tan(math.atan(x[2])*(z-u))]
    options=[]
    for r in radii:
        if not math.isfinite(r) or r<=0:raise ValueError('invalid radius')
        la=locus(a[:2],b[:2],ga,r,turn_sign);lb=locus(c[:2],d[:2],gb,r,turn_sign)
        if la is None or lb is None:continue
        for o in intersections(la,lb):
            p=foot(ga,a[:2],b[:2],o);q=foot(gb,c[:2],d[:2],o)
            u=fraction(ga,a[:2],b[:2],p);z=fraction(gb,c[:2],d[:2],q)
            if not(1.e-7<u<1 and 0<z<1.-1.e-7):continue
            l=p-o;h=q-o
            angle=math.atan2(l[0]*h[1]-l[1]*h[0],float(l@h))
            if angle*turn_sign<=0 or abs(angle)>math.pi-.001:continue
            first=crop(a,0,u);last=[*q,math.tan(math.atan(c[2])*(1.-z))]
            result=chain(np.vstack([v[:i],first,[*p,math.tan(angle/4)],last,v[j+1:]]))
            if any(abs(wrap(end_angles(result[t-1:t+1])[1]-end_angles(result[t:t+2])[0]))>1.e-6 for t in [i+1,i+2]):continue
            poly=LineString(dense(result,.035,.0001))
            if not poly.is_simple:continue
            delta=distance(points(g),poly)
            options.append(dict(vertices=result,radius=r,from_segment=i,to_segment=j,
                         p90=float(np.percentile(delta,90)),peak=float(delta.max())))
    if not options:raise ValueError('no tangent solution within the two finite supports')
    return min(options,key=lambda s:(s['p90'],s['peak']))
