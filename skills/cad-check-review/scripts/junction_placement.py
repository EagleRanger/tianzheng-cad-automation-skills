"""Fit the last arc of a branch against both visible edges on a finite receiving road.

Inputs in metres and one Cartesian frame. Vertices are [x, y, bulge]. The
terminal runs toward the junction. The two edge samples are keyed +1 (left)
and -1 (right) relative to this direction. No CAD writes or side effects.
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys
if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'cad-dimension-annotation/scripts/grid_runtime/deps'))
import numpy as np
from fit_source_edges import geometry, wrap
from round_native_road_joins import intersections
from road_junction_axis import through_path

EPS=1e-7


def check(ok,code):
    if not ok:
        raise ValueError(code)


def direction(t):
    return np.array([math.cos(t),math.sin(t)])


def angle(v):
    return math.atan2(v[1],v[0])


def rot(v):
    return np.array([-v[1],v[0]])


class Piece:
    def __init__(self,a,b,bulge):
        self.a,self.b=np.asarray(a,float),np.asarray(b,float)
        self.bulge=float(bulge)
        self.g=geometry(self.a,self.b,self.bulge)
        if self.g:
            self.c,self.r,self.t,self.s=self.g
            self.length=self.r*abs(self.s)
            self.unit=direction(self.t+math.copysign(math.pi/2,self.s))
        else:
            self.length=math.dist(a,b)
            self.unit=(self.b-self.a)/self.length

    def xy(self,u):
        return self.c+self.r*direction(self.t+self.s*u) if self.g else self.a+u*(self.b-self.a)

    def heading(self,u):
        return math.copysign(1.,self.s)*rot(direction(self.t+self.s*u)) if self.g else self.unit

    def parameter(self,p):
        if self.g:
            return wrap(angle(p-self.c)-self.t)/self.s
        return float((p-self.a)@self.unit/self.length)

    def shift(self,x):
        if self.g:
            check(self.r-math.copysign(1.,self.s)*x>EPS,'OFFSET_INVERSION')
        return Piece(self.a+x*rot(self.unit),self.b+x*rot(self.heading(1.)),self.bulge)

    def full(self):
        if self.g:return ('circle',self.c,self.r)
        return ('line',self.a,self.unit)

    def cut(self,u,v):
        check(abs(u-v)*self.length>EPS,'EMPTY_CUT')
        check(not self.g or abs(self.s*(v-u))<math.pi,'IMPROPER_TURN')
        return Piece(self.xy(u),self.xy(v),math.tan(self.s*(v-u)/4) if self.g else 0.)

    def gap(self,p):
        if not self.g:
            u=np.clip((p-self.a)@self.unit,0.,self.length)
            return np.linalg.norm(p-self.a-u[:,None]*self.unit,axis=1)
        h=p-self.c
        x=np.sign(self.s)*(np.arctan2(h[:,1],h[:,0])-self.t)%(2*math.pi)
        end=np.minimum(np.linalg.norm(p-self.a,axis=1),np.linalg.norm(p-self.b,axis=1))
        return np.where(x<=abs(self.s),abs(np.linalg.norm(h,axis=1)-self.r),end)

    def vertices(self):
        return [[*self.a,self.bulge],[*self.b,0.]]


def finite_hits(curve,parts):
    hits=[]
    for i,p in enumerate(parts):
        for x in intersections(curve.full(),p.full()):
            f,g=curve.parameter(x),p.parameter(x)
            if -EPS<=g<=1+EPS and -EPS<=f<=1+EPS:
                if not any(math.dist(x,r[0])<1e-6 for r in hits):hits.append((x,i,g))
    return hits


def station(parts,s):
    for i,c in enumerate(parts):
        if -EPS<=s<=c.length+EPS:
            return i,min(1.,max(0.,s/c.length))
        s-=c.length
    raise ValueError('OUTSIDE_FINITE_PARENT')


def connection(branch,main,ps,side,half,mhalf,fillet):
    # Offset both axes. The fillet centre lies at the intersection of the
    # two additional offsets on the free side of the paving.
    approach=branch.shift(side*half)
    edge=[p.shift(ps*mhalf) for p in main]
    direction_out=side*ps
    centers=approach.shift(side*fillet) if fillet else approach
    pool=[]
    for i,p in enumerate(edge):
        receive=p.shift(ps*fillet) if fillet else p
        for z in intersections(centers.full(),receive.full()):
            u,v=centers.parameter(z),receive.parameter(z)
            if not -EPS<=v<=1+EPS or u<=0:continue
            a,b=approach.xy(u),p.xy(v)
            if np.linalg.norm(a-branch.b)>4*(half+mhalf+fillet):continue
            if approach.g and abs(u*approach.s)>=math.pi:continue
            if fillet:
                phi=wrap(angle(b-z)-angle(a-z))
                if phi*side<=EPS or abs(phi)>=math.pi-EPS:continue
                f=Piece(a,b,math.tan(phi/4))
                if f.unit@approach.heading(u)<1-1e-7 or f.heading(1.)@p.heading(v)*direction_out<1-1e-7:continue
            else:f=None
            pool.append((abs(1-u),i,u,v,f))
    check(pool,'NO_FINITE_EDGE_CONTACT')
    _,i,u,v,f=min(pool,key=lambda x:x[0])
    arm=approach.cut(0.,u)
    hits=finite_hits(arm,edge)
    check(all(math.dist(x,arm.b)<1e-5 for x,_,_ in hits),'EARLY_CROSSING')
    result=[arm]
    if f:result.append(f)
    end=1. if direction_out>0 else 0.
    if abs(v-end)>EPS:result.append(edge[i].cut(v,end))
    if direction_out>0:result.extend(edge[i+1:])
    else:result.extend(p.cut(1.,0.)for p in reversed(edge[:i]))
    return result,i


def measure(edge,points):
    return np.minimum.reduce([s.gap(points)for s in edge])


def metrics(d):
    return dict(mean=float(np.mean(d)),p95=float(np.percentile(d,95)),maximum=float(np.max(d)))


def objective(halves):
    # Equal bank weights. A single bad pixel cannot steer the endpoint;
    # retain maximum error as an independent non-regression guard.
    return sum((m['mean']+m['p95'])/2 for m in halves)/len(halves)


def optimize(case):
    name=case['name']
    original=np.asarray(case['terminal'],float)
    check(original.shape==(2,3) and np.isfinite(original).all(),'TERMINAL_REQUIRED')
    fixed=case.get('mode','fixed')
    check(fixed in ('fixed','derived'),'UNKNOWN_CONTROL')
    src=Piece(original[0,:2],original[1,:2],original[0,2])
    raw=through_path([('assigned',case['parent_width'],case['parent'])],route='assigned')
    main=[Piece(p[:2],q[:2],p[2])for p,q in zip(raw,raw[1:])]
    check(all(abs(p.bulge)<1 for p in main+[src]),'SPLIT_MAJOR_ARC')
    output=dict(name=name,reference=case.get('reference'),input=src.vertices(),status='KEEP',chosen=src.vertices(),shift=0.,write=False)
    if fixed=='fixed' or case.get('controls') or case.get('fixed_radius') or case.get('fixed_tangent'):
        return dict(output,reason='PROTECTED_ENDPOINT')
    check(isinstance(case.get('reference'),str) and case['reference'].strip(),'EVIDENCE_REQUIRED')
    hits=finite_hits(src,main)
    if len(hits)!=1 or math.dist(hits[0][0],src.b)>1e-6:
        return dict(output,status='DISCUSS',reason='NO_UNIQUE_DIRECT_CONTACT')
    _,j,u=hits[0]
    length=sum(p.length for p in main)
    s0=sum(p.length for p in main[:j])+main[j].length*u
    half,mhalf=case['child_width']/2,case['parent_width']/2
    noise,limit=case['noise'],case['search']
    fillet=case.get('fillet',0.)
    check(all(math.isfinite(v) and v>0 for v in (half,mhalf,noise,limit)) and math.isfinite(fillet) and fillet>=0,'INVALID_DIMENSIONS')
    check(limit<src.length,'NONLOCAL_SEARCH')
    samples={k:np.asarray(case.get('points',{}).get(str(k),[]),float) for k in [-1,1]}
    for d in samples.values():
        if d.ndim!=2 or d.shape[1]!=2 or len(d)<8 or len(np.unique(d,axis=0))<8 or not np.isfinite(d).all() or np.linalg.norm(np.ptp(d,axis=0))<max(2*half,6*noise):
            return dict(output,reason='INSUFFICIENT_BILATERAL_EVIDENCE')
    if abs(rot(main[j].heading(u))@src.heading(1))<=1e-5:
        return dict(output,status='DISCUSS',reason='TANGENTIAL_CONTACT')
    ps=1 if rot(main[j].heading(u))@(-src.heading(1))>0 else -1
    def trial(delta):
        i,v=station(main,s0+delta)
        end=main[i].xy(v)
        sweep=2*wrap(angle(end-src.a)-angle(src.unit))
        check(abs(sweep)<math.pi and (end-src.a)@src.unit>0,'TURN_BACK')
        branch=src if delta==0 else Piece(src.a,end,math.tan(sweep/4))
        check(abs(branch.bulge)<1 and branch.unit@src.unit>=1-1e-8,'TANGENT_BREAK')
        check(-ps*(rot(main[i].heading(v))@branch.heading(1))>EPS,'WRONG_BANK')
        check(len(finite_hits(branch,main))==1,'NON_UNIQUE_CONTACT')
        losses={};cuts={}
        for k,d in samples.items():
            lines,ix=connection(branch,main,ps,k,half,mhalf,fillet)
            losses[k]=measure(lines,d)
            cuts[k]=dict(segment=ix,approach=lines[0].vertices(),contact=lines[1].vertices() if fillet else None,
                         parent_point=lines[1 if fillet else 0].b.tolist())
        scores={k:metrics(d) for k,d in losses.items()}
        return dict(shift=float(delta),curve=branch.vertices(),segment=i,edges=cuts,stats=scores,
                    radius=branch.r if branch.g else None,score=objective(list(scores.values()))),losses
    try:base,old=trial(0.)
    except ValueError as err:return dict(output,status='DISCUSS',reason=str(err))
    output.update(baseline=base)
    # Reject unrelated features and accidental duplicate sampling of the same curb.
    if any(float(np.median(x))>half for x in old.values()) or np.array_equal(samples[-1],samples[1]):
        return dict(output,status='DISCUSS',reason='UNBOUND_EDGE_EVIDENCE')
    records=[];blocked=Counter()
    count=min(160,max(12,math.ceil(limit/noise)))
    for d in np.linspace(-limit,limit,2*count+1):
        if abs(d)<EPS:continue
        try:row,losses=trial(d)
        except ValueError as err:blocked[str(err)]+=1;continue
        records.append((row,losses))
    records.append((base,old))
    output['rejected']=dict(blocked)
    output['trials']=[dict(shift=x['shift'],score=x['score'],stats=x['stats']) for x,_ in records]
    best,losses=min(records,key=lambda v:(v[0]['score'],abs(v[0]['shift'])))
    output.update(trial=best)
    if base['score']-best['score']<noise:return dict(output,reason='BELOW_NOISE')
    if any(best['stats'][k][key]-base['stats'][k][key]>noise
           for k in samples for key in ('mean','p95','maximum')):
        return dict(output,reason='OPPOSITE_EDGE_REGRESSION')
    # The arrays are ordered by station. Report ambiguity rather than
    # optimizing again on a disjoint bank or on a clipped search boundary.
    gains=[]
    for parity in (0,1):
        gains.append(objective([metrics(v[parity::2])for v in old.values()])-
                     objective([metrics(v[parity::2])for v in losses.values()]))
    output['split_gain']=gains
    if min(gains)<=0:
        return dict(output,reason='INCONSISTENT_SUPPORT')
    if abs(best['shift'])>=limit-EPS or min(s0+best['shift'],length-s0-best['shift'])<=limit/count:
        return dict(output,status='DISCUSS',reason='SEARCH_BOUNDARY')
    return dict(output,status='CANDIDATE',chosen=best['curve'],shift=best['shift'],reason='LOCAL_IMPROVEMENT')

def solve(case):
    """Use the installed finite-contact method first. Never create a tail to bridge a miss."""
    from road_junction_axis import direct_contact
    from road_endpoint_contacts import reverse
    from fit_source_edges import end_angles
    allowed={'name','mode','reference','terminal','parent','child_width','parent_width','fillet',
             'noise','search','points','fixed_radius','fixed_tangent','controls','at_start'}
    check(isinstance(case,dict) and not set(case)-allowed,'UNKNOWN_OR_UNBOUND_INPUT')
    check(isinstance(case.get('name'),str) and case['name'].strip(),'MISSING_CASE_NAME')
    flip=case.get('at_start',False)
    check(type(flip) is bool,'INVALID_ENDPOINT')
    chain=np.array(case['terminal'],float)
    check(chain.ndim==2 and chain.shape[1]==3 and len(chain)>=2 and np.isfinite(chain).all(),'BAD_TERMINAL')
    check(np.min(np.linalg.norm(np.diff(chain[:,:2],axis=0),axis=1))>EPS,'BAD_TERMINAL')
    if flip:chain=np.asarray(reverse(chain))
    info=dict(name=case['name'],reference=case.get('reference'),write=False,shift=0.,
              chosen=chain[-2:].tolist(),axis=case['terminal'])
    if case.get('mode','fixed')=='fixed' or case.get('controls') or case.get('fixed_radius') or case.get('fixed_tangent'):
        return dict(info,status='KEEP',reason='PROTECTED_ENDPOINT')
    check(case.get('mode')=='derived','UNKNOWN_CONTROL')
    if len(chain)>2 and abs(wrap(end_angles(chain[-3:-1])[1]-end_angles(chain[-2:])[0]))>1e-6:
        return dict(info,status='DISCUSS',reason='UPSTREAM_TANGENT_BREAK')
    # The assigned segment must already be in contact or have a local
    # extension of the very same primitive. No fallback to a straight leg.
    check(math.isfinite(case['noise']) and case['noise']>0,'NEED_SOURCE_PRECISION')
    check(math.isfinite(case['search']) and case['search']>0,'NEED_LOCAL_EXTENT')
    direct,meta=direct_contact(chain,case['parent'],at_start=False,
               source_id=case['reference'],local_limit=case['search'])
    if direct is None or len(direct)!=len(chain):
        return dict(info,status='DISCUSS',reason=meta.get('reason','MULTI_SEGMENT_TRIM'),direct=meta)
    candidate=optimize(dict(case,terminal=direct[-2:].tolist()))
    proposed=direct.copy()
    if candidate['status']=='CANDIDATE':proposed[-2:]=candidate['chosen']
    if candidate['status']=='DISCUSS':proposed=chain
    candidate.update(direct=meta,axis=reverse(proposed) if flip else proposed.tolist(),
                     requires=['finite_banks','associated_regions','tags','reopen_and_plot'])
    return candidate


def main(argv=None):
    parser=argparse.ArgumentParser(description='终段沿指定主路有限曲线试位，只输出拟合与证据，不写图')
    parser.add_argument('--job',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args(argv)
    import hashlib
    raw=args.job.read_bytes()
    data=json.loads(raw)
    cases=data['cases']
    check(isinstance(cases,list) and len(cases)>0,'NO_CASES')
    rows=[]
    for i,c in enumerate(cases):
        try:rows.append(solve(c))
        except (KeyError,ValueError,TypeError,IndexError,ArithmeticError) as e:
            rows.append(dict(name=c.get('name',str(i)) if isinstance(c,dict) else str(i),
                             status='INVALID',reason=str(e),write=False))
    names=[r['name']for r in rows if r['status']!='INVALID']
    check(len(names)==len(set(names)),'DUPLICATE_NAME')
    summary=dict(Counter(r['status'] for r in rows))
    payload=dict(input_sha256=hashlib.sha256(raw).hexdigest(),
                 solver_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                 summary=summary,cases=rows,production_approved=False)
    with args.out.open('x',encoding='utf-8')as f:
        json.dump(payload,f,ensure_ascii=False,indent=2,allow_nan=False)
    print(json.dumps(summary,ensure_ascii=False))
    return 2 if 'INVALID' in summary or 'DISCUSS' in summary else 0


if __name__=='__main__':
    raise SystemExit(main())
