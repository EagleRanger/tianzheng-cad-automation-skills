"""Finite angular-dimension contact; never infer a failure from block names."""
import math,itertools,hashlib,json

def _dist(a,b):
    if not a or not b or len(a)<2 or len(b)<2 or not all(math.isfinite(x) for x in (*a,*b)):
        raise ValueError("端划读回坐标无效")
    return math.dist(a[:2],b[:2])

def _point_segment(p,a,b):
    p,a,b=(complex(*q[:2]) for q in (p,a,b))
    if p==a or p==b or a==b:return 0.
    t=max(0.,min(1.,((p-a)/(b-a)).real))
    return abs(p-(a+(b-a)*t))


def _spacing(left,right):
    a,b,c,d=left+right
    def side(p,x,y):return (y[0]-x[0])*(p[1]-x[1])-(y[1]-x[1])*(p[0]-x[0])
    if side(a,c,d)*side(b,c,d)<0 and side(c,a,b)*side(d,a,b)<0:return 0.
    return min(_point_segment(p,x,y)for pair,(x,y) in [(left,right),(right,left)]for p in pair)


def _contact(ends,ticks,lengths,widths,tol,lines=None):
    if len(ticks)!=2 or len(ends)<2:return dict(state="NO_TWO_TICKS")
    pairs=[[_dist(ticks[0],p),_dist(ticks[1],q)] for p,q in itertools.permutations(ends,2) if _dist(p,q)>tol]
    if not pairs:return dict(state="NO_DISTINCT_ARC_ENDS")
    gaps=min(pairs,key=lambda v:max(v))
    span=_dist(*ticks)
    state="OPEN" if max(gaps)>tol else "CONTACT"
    clearance=None
    if lines and len(lines)==2 and len(widths)==2:
        clearance=_spacing(lines[0],lines[1])-.5*sum(widths)
        if clearance<=tol and state=="CONTACT":state="CHECK_SHORT_CLEARANCE"
    elif len(lengths)==len(widths)==2 and span<=.5*(sum(lengths)+sum(widths)):
        if state=="CONTACT":state="CHECK_SHORT_CLEARANCE"
    return dict(state=state,offsets=gaps,maximum=max(gaps),tick_span=span,clearance=clearance)

def measure(row,tol=1e-5):
    fact=(row.get('angle') or {}).get('tickProof')
    if fact is not None:
        return _contact(fact['ends'],fact['ticks'],fact.get('lengths',[]),fact.get('widths',[]),tol,fact.get('strokes'))
    ends=[];ticks=[];lengths=[];widths=[];lines=[]
    for p in row.get("parts",row.get("rows",[])):
        k=p.get("type",p.get("kind",p.get("k")))
        if k=="arc":
            ends.extend([p.get("first",p.get("a")),p.get("last",p.get("z"))])
        if k in ("poly","polyline","block_pl"):
            line=p.get("p") or p.get("pts") or [v['p']for v in p.get('vertices',[])]
            if len(line)!=2 or p.get('Closed') or any(abs(z.get('b',z.get('bulge',0)))>1e-8 for z in p.get("vertices",[])):continue
            a,b=line
            length=_dist(a,b)
            if length<=tol:return dict(state="DEGENERATE_TICK")
            ticks.append([(x+y)/2 for x,y in zip(a,b)])
            lines.append([a,b]);lengths.append(length);widths.append(p.get('w',p.get('width',0)))
    return _contact(ends,ticks,lengths,widths,tol,lines)

def audit(data,handles=None):
    rows=data.get('annotations',data.get('rec',data.get('rows',[])))
    targets=set(h.upper() for h in handles or [])-{'*'}
    seen=set();items=[];fail=[];unverified=[]
    for raw in rows:
        r=raw.get('data',raw)
        if not (r.get("angle") or r.get("rx")=="AcDb3PointAngularDimension" or r.get("kind")=="dim" or
                raw.get('variant') and r.get('rows')):continue
        h=r['h'].upper()
        if targets and h not in targets:continue
        seen.add(h)
        q=measure(r)
        info=dict(handle=h,variant=raw.get('variant'),**q)
        items.append(info)
        if q['state']=='OPEN':fail.append(h)
        elif q['state']!='CONTACT':unverified.append(h)
    missing=sorted(targets-seen)
    return dict(status='REPAIR_TICK_CONTACT' if fail else 'CHECK_TICK_GEOMETRY' if not items or unverified or missing else 'TICK_CONTACT_VERIFIED',
                measured=len(items),contacts=sum(i['state']=='CONTACT' for i in items),open_handles=fail,
                review_handles=unverified,missing=missing,items=items,visual_acceptance=False)
