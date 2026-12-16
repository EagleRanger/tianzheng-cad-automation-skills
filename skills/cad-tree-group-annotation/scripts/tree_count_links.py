"""Count-line grouping uses only plants. Map classification helpers are informational.
Never use this exemption for ordinary leaders or text.
"""
from itertools import permutations
import math
from shapely.geometry import LineString, Point, Polygon
from shapely.strtree import STRtree


def road_roles(rows):
    return {r['h']:r.get('role','barrier') for r in rows}


def one_path(segment, touched, roles):
    """Accept only one transverse road crossing. Tangencies and unknown objects remain held."""
    if not touched:return None
    stations=[]
    for h,shape in touched:
        kind=roles.get(h)
        if kind not in ('axis','edge','curb') or not segment.crosses(shape):return None
        crossing=segment.intersection(shape)
        if crossing.geom_type!='Point':return None
        stations.append((segment.project(crossing),kind,h))
    stations.sort()
    axes=[q for q in stations if q[1]=='axis']
    if len(axes)!=1:return None
    x,_,key=axes[0]
    sides=[d for d,kind,h in stations if kind=='edge']
    if len(sides)!=2 or not sides[0]<x<sides[1]:return None
    if any(not sides[0]-1e-6<=d<=sides[1]+1e-6 for d,kind,h in stations if kind=='curb'):return None
    return dict(axis=key,hit_order=[h for d,kind,h in stations],across=sides[1]-sides[0])


def join_path(scene,keep,remove,lines,limit,spacing):
    """Keep the terminal anchor. Reorder within each group to use one short transverse bridge."""
    groups={r['id']:r for r in scene['groups'] if r['family']=='tree'}
    a,b=groups[keep],groups[remove]
    if len(set(a['members']+b['members']))!=len(a['members'])+len(b['members']):
        raise ValueError('两组重复成员')
    pt={h:t['center'] for h,t in scene['trees'].items()}
    combined=a['members']+b['members']
    attrs={(scene['trees'][h]['species'],scene['trees'][h]['spec']) for h in combined}
    if len(attrs)!=1 or not all(next(iter(attrs))):raise ValueError('合注须同树种同规格')
    if len(combined)!=a['quantity']+b['quantity']:raise ValueError('原标注数量不守恒')
    if not math.isfinite(limit) or limit<=0 or not math.isfinite(spacing) or spacing<0:
        raise ValueError('缺邻近间距依据')
    anchors=[h for h in a['members'] if math.dist(pt[h],a['leader'][0])<1e-6]
    if len(anchors)!=1:raise ValueError('原引出点不是唯一真树心')
    fixed=[Point(p) for h,p in pt.items() if h not in combined]
    for obj in scene['groups']:
        if obj['id'] in (keep,remove):continue
        if len(obj.get('chain',[]))>1:fixed.append(LineString(obj['chain']))
        fixed.append(LineString(obj['leader']))
        fixed.extend(Polygon(t)for t in obj['body'])
    fence=STRtree(fixed)
    links={}
    for i,h in enumerate(combined):
        for j in combined[i+1:]:
            line=LineString([pt[h],pt[j]])
            if not 0<line.length<=limit:continue
            if len(fence.query(line,predicate='dwithin',distance=spacing)):continue
            if any(line.distance(Point(pt[x]))<spacing for x in combined if x not in (h,j)):continue
            links[h,j]=links[j,h]=(line.length,None)
    # Traverse one group at a time. Prune by length and reject self-intersection.
    paths=[(0.,anchors)]
    for i in range(1,len(combined)):
        candidates=a['members'] if i<len(a['members'])else b['members']
        pool=[]
        for cost,seq in paths:
            for h in candidates:
                if h in seq or (seq[-1],h)not in links:continue
                length,road=links[seq[-1],h]
                test=seq+[h]
                if not LineString([pt[x]for x in test]).is_simple:continue
                pool.append((cost+length,test))
        paths=sorted(pool)[:128]
        if not paths:raise ValueError('缺少就近可读串线')
    order=paths[0][1]
    u,v=order[len(a['members'])-1:len(a['members'])+1]
    span,road=links[u,v]
    return dict(order=order,points=[pt[h]for h in order],pair=[u,v],length=span,road=road)

def from_rows(segment,rows):
    """Separate one witnessed road from walls, open water and unresolved lines."""
    hit=[]
    for r in rows:
        path=LineString(r['path'])
        if path.intersects(segment):hit.append((r['h'],path))
    return one_path(segment,hit,road_roles(rows)) if hit else None


def crossings_ok(polyline,rows):
    count=0
    obstacles=[(r['h'],LineString(r['path'])) for r in rows]
    for a,b in zip(polyline,polyline[1:]):
        line=LineString([a,b])
        touched=[(k,s)for k,s in obstacles if line.intersects(s)]
        if not touched:continue
        if not one_path(line,touched,road_roles(rows)):return False
        count+=1
    return count<=1
