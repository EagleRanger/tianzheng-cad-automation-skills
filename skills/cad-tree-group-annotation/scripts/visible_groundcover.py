"""Choose a visible landing point on the measured planting face, then a short local shelf."""
import math
from shapely import maximum_inscribed_circle, get_parts
from shapely.geometry import Point, LineString, Polygon, box
from shapely.ops import unary_union
from shapely.strtree import STRtree
from shapely.prepared import prep


def pockets(region, center, height, length):
    """Poles of visible components and local maxima of clearance for a broad connected strip."""
    reach=max(1.7*length,7*height)
    bounds=box(center[0]-reach,center[1]-reach,center[0]+reach,center[1]+reach)
    candidates=[]
    for part in get_parts(region):
        if part.geom_type!='Polygon' or not part.intersects(bounds):continue
        pole=maximum_inscribed_circle(part,tolerance=height*.004)
        p=tuple(pole.coords[0])
        if math.dist(p,center)<=reach:candidates.append((pole.length,p))
        if part.area<=height**2*7:continue
        # Use real edges for every clearance. The search window must not become a false obstacle.
        lo,bot,hi,top=part.intersection(bounds).bounds
        step=height*.24
        boundary=part.boundary
        inside=prep(part)
        samples={}
        for i in range(math.ceil((hi-lo)/step)):
            for j in range(math.ceil((top-bot)/step)):
                q=Point(lo+(i+.5)*step,bot+(j+.5)*step)
                if inside.contains(q) and q.distance(Point(center))<=reach:
                    samples[i,j]=q.distance(boundary)
        for (i,j),dist in samples.items():
            if dist<height*.26 or any(samples.get((i+a,j+b),0)>dist for a in (-1,0,1) for b in (-1,0,1)):continue
            x,y=lo+(i+.5)*step,bot+(j+.5)*step
            for div in (2,4,8,16,32):
                probe=[Point(x+u*step/div,y+v*step/div) for u in (-1,0,1) for v in (-1,0,1)]
                q=max((t for t in probe if inside.covers(t)),key=boundary.distance)
                x,y=q.x,q.y
            if math.dist(center,(x,y))<=reach:candidates.append((q.distance(boundary),(x,y)))
    chosen=[]
    for radius,p in sorted(candidates,reverse=True):
        if any(math.dist(p,k[1])<height*.65 for k in chosen):continue
        chosen.append((radius,p))
    return chosen


def visible_plan(group,scene,areas,zone_id,barriers,height,mode='visible_auto',reserved=(),inline=None):
    if len(group.get('leader',()))!=3:return None
    anchor,bend,end=group['leader']
    if height<=0 or not math.isfinite(height) or abs(bend[1]-end[1])>1e-5:return None
    width=inline['shelf'] if inline else math.dist(bend,end)
    if width<height or width>height*32 or not group.get('body'):return None
    side=1 if end[0]>bend[0] else -1
    views=set(group['views'])
    kind,zone=areas[zone_id]
    if kind not in ('planting','pit') or not zone.contains(Point(anchor)):return None
    crowns={h:Polygon(t['crown']) for h,t in scene['trees'].items() if views.intersection(t['views'])}
    adjacent={h:c for h,c in crowns.items() if c.intersects(zone)}
    excluded=[p for role,p in areas.values() if role=='excluded']
    obstacles=list(reserved)
    for other in scene['groups']:
        if group['id']==other['id'] or not views.intersection(other['views']):continue
        for label in ('chain','leader'):
            if len(other.get(label,[]))>1:obstacles.append(LineString(other[label]))
        obstacles.extend(Polygon(l) for l in other['body'])
    available=zone.difference(unary_union(list(adjacent.values())+excluded))
    if available.is_empty:return None
    poles=pockets(available,anchor,height,math.dist(bend,end))
    if not poles:return None
    walls=[s for role,s in barriers.values() if role=='barrier']
    fixed=STRtree(obstacles+walls)
    plants=STRtree(list(crowns.values()))
    hard=STRtree([s for role,s in barriers.values()]+excluded)
    named=STRtree([s for kind,s in areas.values() if kind=='planting'])
    def hit(arr,l,gap):return len(arr.query(l,predicate='dwithin',distance=gap))>0
    # No open route is inferred just from a blank plot. Previously external shelves stay advisory.
    old_body=unary_union([Polygon(t) for t in group['body']]).convex_hull
    external=not len(named.query(old_body,predicate='intersects')) and not hit(hard,old_body,0)
    tiny=kind=='pit' and poles[0][0]<height*.2
    # The two-line sample centres the name and square-metre row on a right shelf.
    word_left,word_low,word_right,word_high=old_body.bounds
    compact=max(word_right-word_left+height*1.12,height*3.85)
    trials=[]
    for radius,(x,y) in poles:
        if radius<max(height*.06,min(height*.26,poles[0][0]*.65)):continue
        if hit(fixed,Point(x,y),height*.13):continue
        # A one-tree-pit pinch may only exit through the immediately abutting symbols.
        # Flag the unavoidable neck for visual review, never place the point in a crown.
        for vertical in (-1,1):
            if 'down' in mode and vertical!= -1:continue
            for direction in (side,-side):
                if ('left' in mode and direction>0) or ('right' in mode and direction<0):continue
                variants=[width]
                if not inline and direction>0 and tiny and compact<width:variants.append(compact)
                for span in variants:
                    padding=height*.23 if span==width else max(.23*height,(span-(word_right-word_left))*.5-height*.08)
                    for offset in (0,.25,.50,.75,1.,1.25,1.5,2.):
                        for j in range(10,45):
                            X=x+offset*height*direction; Y=y+vertical*height*j/4
                            foot=[X,Y];edge=[X+direction*span,Y]
                            shelf=LineString([foot,edge])
                            leg=LineString([(x,y),foot])
                            if hit(fixed,leg,(.42 if inline else .17)*height) or hit(fixed,shelf,.17*height):continue
                            hit_crown=hit(plants,leg,height*.08)
                            if hit_crown and not tiny:continue
                            if hit(plants,shelf,height*.2):continue
                            # Use an envelope for the complete name, quantity and superscript.
                            l,r=sorted((X,edge[0]));body=box(l+padding,Y-1.32*height,r-padding,Y+1.32*height)
                            if inline:
                                body=box(l+.24*height,Y+.28*height,r-.24*height,Y+1.32*height)
                            if span!=width and len(group['body'])>=2:
                                # Name and quantity occupy different widths. Check each row against actual neighbouring ink.
                                fragments=sorted((Polygon(p) for p in group['body']),key=lambda p:-p.centroid.y)
                                rows=(fragments[0],unary_union(fragments[1:]))
                                placed=[]
                                for ix,txt in enumerate(rows):
                                    x0,y0,x1,y1=txt.bounds
                                    mid=(l+r)/2+(.075*height if ix==0 else 0)
                                    placed.append(box(mid-(x1-x0)/2,Y+y0-bend[1],mid+(x1-x0)/2,Y+y1-bend[1]))
                                body=unary_union(placed)
                            if hit(fixed,body,.25*height) or hit(plants,body,.23*height) or hit(hard,body,.26*height):continue
                            if hit(hard,shelf,height*.17):continue
                            known=bool(len(named.query(body.buffer(height*.10),predicate='covered_by')))
                            if not known and (not external or len(named.query(body,predicate='intersects'))):continue
                            pinch=[]
                            if hit_crown:
                                for h,p in crowns.items():
                                    if not p.intersects(leg):continue
                                    if h not in adjacent or not zone.covers(Point(scene['trees'][h]['center'])) or p.intersects(LineString([leg.interpolate(2.6*height),foot])):
                                        pinch=None;break
                                    pinch.append(h)
                                if pinch is None:continue
                            # Prefer local poles with a straight exit. Within each corridor use the nearest clear shelf.
                            score=(width-span)*.32+leg.length+1.7*offset*height+.19*math.dist(anchor,[x,y])-.95*min(radius,height*1.65)
                            score+=.4*height*(vertical==1)+(.14 if known else 3.8)*height*(side!=direction)+.6*height*(not known)
                            score+=len(pinch)*height*.15
                            trials.append((score,dict(tip=[x,y],bend=foot,end=edge,leg_length=leg.length,clearance=radius,
                                 shelf_span=span,side='right' if direction==1 else 'left',body_bounds=list(body.bounds),zone=zone_id,
                                 receiver='planting' if known else 'external_review',pinch=pinch,open_area=available.area,
                                 provisional=True,mode=mode)))
                            break
    if not trials:return None
    trials.sort(key=lambda r:r[0])
    return trials[0][1]
