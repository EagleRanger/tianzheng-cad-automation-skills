"""Direct contact from the original offset; through routes retain a single analytic path."""
import math
import numpy as np
from fit_source_edges import geometry,end_angles,wrap
from round_native_road_joins import fraction,intersections
from road_endpoint_contacts import primitive,reverse,closest,trim_or_extend_to_target

def _path(v):
    q=np.array(v,float,copy=True)
    if q.ndim!=2 or q.shape[1]!=3 or len(q)<2 or not np.isfinite(q).all():
        raise ValueError('open [x,y,bulge] chain required')
    if np.any(np.linalg.norm(np.diff(q[:,:2],axis=0),axis=1)<1e-7):
        raise ValueError('zero length')
    q[-1,2]=0.
    return q

def through_path(sections,*,route,position_tolerance=1.e-6,tangent_tolerance=1.e-6):
    """Only after route identity, direction and widths have been assigned.
    Whole input segments are retained. Changes of tangent go back for blending.
    """
    if not route or not sections:raise ValueError('no assigned route')
    result=[];angles=[];w=None
    for name,width,path in sections:
        if name!=route or not math.isfinite(width) or width<=0 or (w is not None and abs(w-width)>position_tolerance):
            raise ValueError('route or width change')
        w=width
        q=_path(path)
        if result:
            if math.dist(result[-1][0:2],q[0,0:2])>position_tolerance:raise ValueError('end gap')
            result.pop()
        result.extend(q)
    for j in range(1,len(result)-1):
        a=end_angles(result[j-1:j+1])[1];b=end_angles(result[j:j+2])[0]
        angles.append(abs(wrap(b-a)))
    if max(angles,default=0.)>tangent_tolerance:raise ValueError('TANGENT_BREAK: blend the through route first')
    return np.array(result)

def direct_contact(original_offset,assigned_parent,*,at_start,local_limit,source_id,local_target=None,tolerance=1.e-6):
    """The only source for this decision is the pre-contact offset.
    Bound the receiving curve to the intended junction, never to a nearby unrelated road.
    No proposal when the original arc misses. A previous repair is not a source.
    """
    if not source_id or not np.isfinite(local_limit) or local_limit<=0:raise ValueError('provide source and local extent')
    v=_path(original_offset)
    parent=_path(assigned_parent)
    target=parent if local_target is None else _path(local_target)
    w=np.array(reverse(v)) if at_start else v
    a,b=w[-2,:2],w[-1,:2];g=geometry(a,b,w[-2,2])
    details=dict(source=source_id,at_start=bool(at_start),point=b.tolist(),
                 original_type='arc' if g else 'line',contact=None)
    try:
        q,info=trim_or_extend_to_target(v,target,at_start,local_limit,tolerance)
        q=_path(q)
        p=q[0 if at_start else -1,:2]
        distance,_=closest(parent,p)
        if np.linalg.norm(p-distance)>tolerance:raise ValueError('target outside parent')
        details.update(status='DIRECT',contact=p.tolist(),mode=info['mode'],target_segment=info['target_segment'],
                       signed_length=float(info.get('signed_change_m',-info.get('trimmed_length_m',0.))))
        return q,details
    except ValueError as exc:
        if str(exc)!='NO_LOCAL_SAME_PRIMITIVE_CONTACT':raise
    # Distinguish a remote circle intersection from a true miss in the whole assigned path.
    forward=[]
    for k,(u,t) in enumerate(zip(parent,parent[1:])):
        h=geometry(u[:2],t[:2],u[2])
        for p in intersections(primitive(a,b,g),primitive(u[:2],t[:2],h)):
            if not -1.e-7<=fraction(h,u[:2],t[:2],p)<=1+1.e-7:continue
            if g:
                c,r,_,s=g
                delta=math.copysign(1.,s)*(math.atan2(*(p-c)[::-1])-math.atan2(*(b-c)[::-1]))%(2*math.pi)
                if delta>math.pi:continue
                d=delta*r
            else:d=float((p-b)@(b-a))/math.dist(a,b)
            if d>tolerance:forward.append((float(d),k,p.tolist()))
    details.update(status='DISCUSS',reason='NONLOCAL_INTERSECTION' if forward else 'NO_FORWARD_INTERSECTION',
                   remote=min(forward) if forward else None)
    return None,details
