"""Group by physical plant identity and tree-centre spacing. No base-map features."""
from collections import defaultdict
from itertools import combinations
from statistics import median
from math import dist
from shapely.geometry import LineString,Point

def nearby(trees,groups):
    """Each tree must have a real centre, species, spec and symbol diameter.
    Prefer a direct join. If no end is near, permit rerouting through the same centres.
    """
    xy={h:tuple(t['center'][:2]) for h,t in trees.items()}
    if not xy:return []
    pool={g['text']:(list(g['trees']),[g]) for g in groups}
    if sorted(h for members,_ in pool.values() for h in members)!=sorted(xy):
        raise ValueError('Non-unique member inventory')
    kind={h:(t['species'],str(t.get('spec') or ''),t.get('node') or '_') for h,t in trees.items()}
    sets=defaultdict(list)
    for h,c in kind.items():sets[c].append(h)
    limits={}
    for c,ids in sets.items():
        sizes=[trees[h]['diameter'] for h in ids if trees[h].get('diameter',0)>0]
        if len(ids)<2 or not all(c):continue
        typical=median(min(dist(xy[a],xy[b]) for b in ids if b!=a) for a in ids)
        # A distant pair alone is not evidence of local spacing.
        if not sizes and len(ids)<3:continue
        d=median(sizes) if sizes else typical
        if len(ids)<4:typical=min(typical,d)
        limits[c]=1.5*min(typical,1.45*d)
    def path(keys):return LineString([xy[i]for i in keys])
    while True:
        choices=[]
        for i,j in combinations(sorted(pool),2):
            a,b=pool[i][0],pool[j][0];c=kind[a[0]]
            if c not in limits or any(kind[h]!=c for h in a+b):continue
            for x in (a,a[::-1]):
                for y in (b,b[::-1]):
                    p,q=x[-1],y[0];gap=dist(xy[p],xy[q])
                    if 1e-6<gap<=limits[c]:
                        choices.append((gap,i,j,p,q,x+y,limits[c]))
        for gap,i,j,p,q,order,cap in sorted(choices):
            bridge=path([p,q])
            if not path(order).is_simple:continue
            if any(bridge.intersects(path(keys)) for k,(keys,_) in pool.items()
                   if k not in (i,j) and len(keys)>1):continue
            if any(bridge.distance(Point(xy[h]))<.18*trees[h].get('diameter',cap/3) for h in xy if h not in (p,q)):continue
            left=pool.pop(i)[1];right=pool.pop(j)[1]
            pool[i]=(order,left+right)
            break
        else:
            options=[]
            for i,j in combinations(sorted(pool),2):
                a,b=pool[i][0],pool[j][0];c=kind[a[0]]
                if c not in limits or any(kind[h]!=c for h in a+b):continue
                cap=limits[c]
                if min(dist(xy[u],xy[v]) for u in a for v in b)>cap:continue
                old={frozenset((u,v)) for g in (a,b) for u,v in zip(g,g[1:])}
                neighbours={v:[] for v in a+b}
                for u,v in combinations(a+b,2):
                    d=dist(xy[u],xy[v])
                    if d<=1e-6 or d>cap:continue
                    edge=path((u,v))
                    if any(edge.intersects(path(keys)) for k,(keys,_) in pool.items()
                           if k not in (i,j) and len(keys)>1):continue
                    if any(edge.distance(Point(xy[h]))<.18*trees[h].get('diameter',cap/3)for h in xy if h not in(u,v)):continue
                    cost=d+(.2*cap if frozenset((u,v)) not in old else 0)
                    neighbours[u].append((v,cost));neighbours[v].append((u,cost))
                states=[(0.,[v]) for v in a+b]
                for _ in range(len(a+b)-1):
                    nxt=[]
                    for cost,seq in states:
                        for v,edge_cost in neighbours[seq[-1]]:
                            if v not in seq and path(seq+[v]).is_simple:
                                nxt.append((cost+edge_cost,seq+[v]))
                    states=sorted(nxt)[:256]
                    if not states:break
                if states:options.append((states[0][0],i,j,states[0][1]))
            if not options:break
            _,i,j,order=min(options)
            old=pool.pop(i)[1]+pool.pop(j)[1];pool[i]=(order,old)
    out=[]
    for order,original in pool.values():
        if len(original)<2:continue
        anchor=max(original,key=lambda g:(bool(g['chain']),len(g['trees'])))
        used=[anchor]+[g for g in original if g is not anchor]
        out.append(dict(keep=anchor['text'],sources=used,order=order,limit=limits[kind[order[0]]]))
    return out

def regroup(node,rows):
    trees={}
    for h,t in node['trees'].items():
        b=rows[h]['b']
        trees[h]=dict(t,diameter=min(b[2]-b[0],b[3]-b[1]))
    return nearby(trees,node['groups'])
