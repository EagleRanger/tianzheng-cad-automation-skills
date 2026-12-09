"""Detect shape anomalies before road offsets. Detection is NOT source semantics.

Input: fitted native bulges + matching dense source edge, in metres.
Never delete source evidence, straighten real corners, or relabel AI reconstructions
as measured edges. Returned intervals need source review before local refitting.
"""
import math
import numpy as np
from fit_source_edges import geometry, dense, deviation

def inspect_fit(vertices, source, width, tolerance=.30):
    v=[(p['x'],p['y'],p.get('bulge',0.)) for p in vertices]
    src=np.asarray(source,float);origin=np.asarray(v[0][:2]);src=src-origin
    v=[(x-origin[0],y-origin[1],b) for x,y,b in v]
    prim=[];stations=[0.]
    for i,(a,b) in enumerate(zip(v,v[1:])):
        g=geometry(a[:2],b[:2],a[2]);turn=g[3] if g else 0.
        length=g[1]*abs(turn) if g else math.dist(a[:2],b[:2])
        prim.append({'index':i,'length_m':length,'turn_rad':turn,'radius_m':g[1] if g else None})
        stations.append(stations[-1]+length)
    candidates=[]
    for i in range(len(prim)):
        for j in range(i+2,min(i+7,len(v))):
            parts=prim[i:j];turns=np.array([p['turn_rad'] for p in parts]);L=sum(p['length_m'] for p in parts)
            if L<max(2.,width) or L>max(18.,width*12):continue
            # A monotone broad arc is not a zigzag and must retain its curvature.
            excess=float(np.abs(turns).sum()-abs(turns.sum()))
            if excess<math.radians(5):continue
            a=np.asarray(v[i][:2]);b=np.asarray(v[j][:2]);u=b-a;chord=np.linalg.norm(u)
            if chord<1e-8 or L/chord>1.04:continue
            ia=int(np.argmin(np.linalg.norm(src-a,axis=1)));ib=int(np.argmin(np.linalg.norm(src-b,axis=1)))
            if ib<=ia+2:continue
            proposed=[(a[0],a[1],0.),(b[0],b[1],0.)]
            err,bound=deviation(proposed,src[ia:ib+1])
            if bound<=tolerance:
                candidates.append({'kind':'REVERSAL_WITH_STRAIGHT_SUPPORT','first_primitive':i,'last_primitive':j-1,
                    'source_indices':[ia,ib],'length_m':L,'line_bound_to_raw_m':bound,
                    'excess_turn_degrees':math.degrees(excess),'replacement_candidate':[
                        {'x':float(a[0]+origin[0]),'y':float(a[1]+origin[1]),'bulge':0.},
                        {'x':float(b[0]+origin[0]),'y':float(b[1]+origin[1]),'bulge':0.}],
                    'action':'Check source visibility, true interfaces, and neighboring tangents; refit together, never splice a kink.'})
    chosen=[];occupied=set()
    for c in sorted(candidates,key=lambda q:-q['length_m']):
        ids=set(range(c['first_primitive'],c['last_primitive']+1))
        if not ids&occupied:chosen.append(c);occupied|=ids
    for p in prim:
        if p['radius_m'] is not None and p['radius_m']<width and p['index'] not in occupied:
            i=p['index'];chosen.append({'kind':'TIGHT_TERMINAL' if i in (0,len(prim)-1) else 'TIGHT_BODY_ARC',
                'first_primitive':i,'last_primitive':i,'radius_m':p['radius_m'],'length_m':p['length_m'],
                'action':'Separate end-cap/junction from road body or inspect false image turn; not an instruction to narrow road.'})
    return {'status':'SOURCE_REVIEW_REQUIRED' if chosen else 'NO_LISTED_ANOMALY',
        'issues':chosen,'semantics_verified':False,'auto_modified':False,
        'note':'Flags indicate geometric symptoms, not proof of tree occlusion or redline error.'}

def self_test():
    # Exact circle never becomes a straight-support reversal. Actual notch stays.
    arc=[{'x':0.,'y':0.,'bulge':.1},{'x':10.,'y':0.,'bulge':0.}]
    assert not inspect_fit(arc,dense([(0,0,.1),(10,0,0)],.1),1.5)['issues']
    bump=[{'x':0.,'y':0.,'bulge':.05},{'x':4.,'y':0.,'bulge':-.05},{'x':8.,'y':0.,'bulge':0.}]
    raw=dense([(0,0,.05),(4,0,-.05),(8,0,0)],.1)
    assert inspect_fit(bump,raw,1.5)['issues'][0]['kind']=='REVERSAL_WITH_STRAIGHT_SUPPORT'
    notch=raw.copy();notch[(notch[:,0]>3)&(notch[:,0]<5),1]+=1.
    assert not any(x['kind']=='REVERSAL_WITH_STRAIGHT_SUPPORT' for x in inspect_fit(bump,notch,1.5)['issues'])
    return {'tests':3,'passed':3,'scope':'straight-support detection, true curve and notch protection; not raster semantic acceptance'}

if __name__=='__main__':
    import json
    print(json.dumps(self_test()))
