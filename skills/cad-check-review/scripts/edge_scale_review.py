"""Rank same-scope single-edge fits. This helper does not edit drawings."""
import math
import numpy as np

def short_reversals(vertices, pixel_m, width_m):
    v=np.asarray(vertices,float)
    if not math.isfinite(pixel_m) or not math.isfinite(width_m) or min(pixel_m,width_m)<=0:
        raise ValueError("positive image resolution and confirmed width required")
    if len(v)<2 or v.ndim!=2 or v.shape[1]!=3 or not np.isfinite(v).all():
        raise ValueError("need ordered vertices with native bulges")
    b=v[:-1,2];turn=4*np.arctan(b)
    chord=np.linalg.norm(np.diff(v[:,:2],axis=0),axis=1)
    if np.any(chord<1.e-7):raise ValueError("zero segment")
    sag=chord*abs(b)*.5
    length=chord/np.sinc(.5*turn/np.pi)
    hits=[]
    for i in range(1,len(turn)-1):
        if turn[i]*turn[i-1]>=0 or turn[i]*turn[i+1]>=0:continue
        if length[i]<=2*width_m and sag[i]<pixel_m:
            hits.append(dict(segment0=i,span_m=float(length[i]),sag_m=float(sag[i]),
                             sweep_deg=math.degrees(float(turn[i]))))
    return hits

def compare(scopes,variants,measure,resolution_m,protected=()):
    """Each tolerance uses exactly the same original stations; never exclude an outlier."""
    table=[];protected=set(protected)
    for lim,curves in sorted(variants.items()):
        if curves.keys()!=scopes.keys():raise ValueError('incomplete physical coverage')
        peak=0.;count=0;hits={};n=0
        for name,v in curves.items():
            curve=np.array(v,float)
            original,budget_width=scopes[name]
            ends=np.asarray(original,float)[[0,-1],:2]
            if not np.allclose(ends,curve[[0,-1],:2],rtol=0,atol=1e-6):raise ValueError("changed endpoints")
            if name in protected and not np.array_equal(np.asarray(original),curve):
                raise ValueError('protected geometry changed')
            local=short_reversals(curve,resolution_m,budget_width)
            if local and name not in protected:hits[name]=local
            err=np.asarray(measure(name,curve),float)
            if not err.size or not np.all(np.isfinite(err)):raise ValueError("missing original evidence")
            n+=len(err);peak=max(peak,float(np.max(np.abs(err))));count+=len(curve)-1
        table.append(dict(limit=lim,segments=count,peak=peak,n=n,flags=hits,within=bool(peak<=lim)))
    if len({q['n'] for q in table})>1:raise ValueError("station count differs")
    eligible=[q for q in table if q['within'] and not q['flags']]
    return dict(trials=table,preferred=eligible[0]['limit'] if eligible else None,
                needs_visible_review=True,action='source_edge_comparison_only')
