"""Screen paper glyph strokes against the finite road edges visible in the same view."""
import math
import numpy as np


def wid(text):
    return sum(1.05 if x in ".°" else (1.52 if x=="1" else 2.08) for x in text)+.30

def short_dimension(span,label,height):
    # Straight lengths reserve both inclined end strokes, not just a single tick.
    reserve=1.7 if label and str(label).isdigit() else .8
    return bool(label and span < (wid(label)+reserve)*height/2.975)


def text_standoff(height,short=False):
    # Calibrated centre of a displayed glyph in the native grid template.
    return height*((4.65 if short else 2.48)/2.975)


def angular_binding(first,last,center,guide,text,height,*,reference=None,label=None):
    """Test the actual finite sector; anchor in model units, not display pixels."""
    def bearing(v):return math.atan2(v[1],v[0])
    a,b,c,d,p=(np.asarray(v[:2],float) for v in (first,last,center,guide,text))
    radius=float(np.linalg.norm(d-c)); span=math.remainder(bearing(b-c)-bearing(a-c),2*math.pi)
    if min(radius,math.dist(c,a),math.dist(c,b),math.dist(c,p))<=0 or not np.isfinite([*a,*b,*c,*d,*p,radius,span,height]).all() or not 0<abs(span)<math.pi or height<=0:
        raise ValueError('角度或字高不可判')
    shift=radius*math.remainder(bearing(p-c)-bearing(a-c)-span/2,2*math.pi)
    normal=abs(float(np.linalg.norm(p-c))-radius)
    length=radius*abs(span)
    limit=max(height*1e-4,1e-6)
    signed=math.dist(p,c)-radius
    # An approved sample can specify the required paper side.
    error=abs(signed-reference) if reference is not None else min(abs(normal-text_standoff(height)),abs(normal-text_standoff(height,short_dimension(length,label,height))))
    bound=(error<=height*.01+1e-6 and abs(shift)<=limit)
    return dict(along_h=round(shift/height,5),normal_h=round(normal/height,5),
                finite=bool(abs(shift)<=length/2+1e-6),radial_error_h=round(error/height,6),signed_normal_h=round(signed/height,6),
                at_midpoint=bool(abs(shift)<=limit),inside=bool(bound))


def linear_binding(first,last,guide,text,height,*,reference=None,label=None):
    a,b,g,x=(np.asarray(p[:2],float) for p in (first,last,guide,text))
    length=math.dist(a,b)
    if not np.isfinite([*a,*b,*g,*x,height]).all() or length<1e-8 or height<=0:
        raise ValueError('直线尺寸测端或字高不可判')
    u=(b-a)/length
    n=np.array([-u[1],u[0]])
    shift=float((x-(a+b)/2)@u)
    normal=float((x-g)@n)
    error=abs(normal-reference) if reference is not None else min(abs(abs(normal)-text_standoff(height)),abs(abs(normal)-text_standoff(height,short_dimension(length,label,height))))
    mid=abs(shift)<=max(height*1e-4,1e-6)
    return dict(along_h=round(shift/height,5),normal_h=round(abs(normal)/height,5),
                at_midpoint=bool(mid),inside=bool(mid and error<=height*.01+1e-6))


def crossing_cost(dim_line,dim_text,radius_rod):
    """One coordinate leader, including its shelf. None is a prohibited triple."""
    if dim_line and dim_text and radius_rod:return None
    return 160*int(radius_rod)+6*int(dim_text)+1.5*int(dim_line)


def _coordinate_crossings(leaders,letters):
    # Evaluate one finite two-leg leader in one printed view at a time.
    failures=[];observed=[]
    for owner,(kind,leg,lo,hi) in leaders.items():
        if kind!='coordinate':continue
        touched=set()
        for h,(role,lines,a,b) in leaders.items():
            if owner==h or (a>hi+.30).any() or (b<lo-.30).any():continue
            if _gap(leg,lines)>.003:continue
            if role=='coordinate':
                if owner<h:failures.append(dict(handle=owner,other=h,role='coordinate_crossing'))
            else:touched.add(role)
        for h,_,ink,pen,_,role in letters:
            if role!='dimension' or (ink.min(axis=(0,1))>hi+pen).any() or (ink.max(axis=(0,1))<lo-pen).any():continue
            if _gap(leg,ink)<=pen+.003:touched.add('dimension_text')
        cost=crossing_cost('dimension' in touched,'dimension_text' in touched,'radius_rod' in touched)
        if cost is None:failures.append(dict(handle=owner,role='triple_crossing'))
        if touched:observed.append(dict(handle=owner,crossed=sorted(touched),cost=cost))
    return failures,observed


def paths_mm(page, split):
    paths=[]
    for i,p in enumerate(page.get_drawings() if hasattr(page,"get_drawings") else page):
        if not p.get("color") or max(p["color"])>.2 or (p.get("width") or 0)<.18:
            continue
        pts=np.asarray([[list(a),list(b)] for part in p["items"] for a,b in split(part)],float)
        if not len(pts):
            continue
        pts *= 25.4/72
        half=p["width"]*25.4/144
        paths.append((i,pts,half))
    return paths


def _text_paths(tx, project, scale, paths, centers):
    # Only compact paths contained in the oriented native text box.
    x,y,X,Y=tx["b"]
    base=project([(x+X)*.5,(y+Y)*.5])
    t=tx["Rotation"]
    read=t+getattr(project,'twist',0.)
    u=np.array([math.cos(read),-math.sin(read)])
    v=np.array([u[1],-u[0]])
    H=scale*tx.get("Height",tx.get("height"))
    W=scale*(abs(math.cos(t))*(X-x)+abs(math.sin(t))*(Y-y))-abs(math.sin(t*2))*H
    ext=np.array([W,H])*.5
    ids=np.flatnonzero((abs(centers-base)<(np.abs(u)*W+np.abs(v)*H)*.5+.2).all(axis=1))
    picks=[]
    for i in ids:
        k,strokes,pen=paths[i]
        local=(strokes.reshape(-1,2)-base)@np.column_stack([u,v])
        if np.all(np.max(np.abs(local),axis=0)<=ext+.23) and np.ptp(local[:,0])<1.4*H:
            picks.append((k,strokes,pen,local))
    if not picks:
        return None
    # Exclude spurious fragments of other lines. Resolve one uninterrupted
    # run of printed glyphs, not isolated ink near the nominal text position.
    runs=[]
    for p in picks:
        if not runs or runs[-1][-1][0]+1!=p[0]:
            runs.append([])
        runs[-1].append(p)
    scored=[]
    for run in runs:
        local=np.concatenate([row[-1] for row in run])
        w,h=np.ptp(local,axis=0)
        if h < .73*H or w < .73*W or len(run)<max(1,len(tx["s"])-1):
            continue
        scored.append((np.concatenate([row[1] for row in run]),max(row[2] for row in run),
                       [row[0] for row in run]))
    return scored[0] if len(scored)==1 else None


def _edge_lines(native,view,project):
    edges={}
    selected=native.get("boundary_handles")
    for row in native.get("model",[]):
        if row.get("Layer") in view["frozen"] or row.get("Visible") is False or row.get("IsOff") or row.get("IsFrozen") or row.get("IsPlottable") is False:
            continue
        if selected is not None:
            if row["h"] not in selected:continue
        elif row.get("role") not in ("road_edge","paving_edge") and row.get("Layer") not in (
                "01-园建","01-广场","01-路沿石-压边"):
            continue
        points=row["v"]
        lines=[]
        for a,b in zip(points,points[1:]+(points[:1] if row["Closed"] else [])):
            p,q=project(a["p"]),project(b["p"])
            bulge=-a["b"]
            if abs(bulge)<1e-10:
                lines.append(np.array([[p,q]]))
                continue
            dx,dy=q-p
            center=(p+q)/2+np.array([-dy,dx])*(1-bulge**2)/(4*bulge)
            r=np.linalg.norm(p-center)
            sweep=4*math.atan(bulge)
            if not r>0:raise ValueError("Invalid road arc")
            count=max(2,math.ceil(abs(sweep)*math.sqrt(r/(8*.003))))
            phase=np.linspace(0,sweep,count+1)+math.atan2(*(p-center)[::-1])
            pts=center+r*np.column_stack((np.cos(phase),np.sin(phase)))
            lines.append(np.stack((pts[:-1],pts[1:]),axis=1))
        if lines:
            ls=np.concatenate(lines)
            edges[row["h"]]=(ls,ls.min(axis=1),ls.max(axis=1))
    return edges


def _gap(a,b):
    # N segments compared with M segments, including proper crossings.
    def cross(s,t):
        return s[...,0]*t[...,1]-s[...,1]*t[...,0]
    def nearest(point,start,delta):
        t=np.sum((point-start)*delta,axis=-1)/np.maximum((delta*delta).sum(-1),1e-18)
        return np.linalg.norm(point-start-np.clip(t,0,1)[...,None]*delta,axis=-1).min()
    p,q=a[:,None,0],a[:,None,1]
    r,s=b[None,:,0],b[None,:,1]
    ab=q-p
    cd=s-r
    if np.any((cross(ab,r-p)*cross(ab,s-p)<0)&(cross(cd,p-r)*cross(cd,q-r)<0)):
        return 0.
    return float(min(nearest(p,r,cd),nearest(q,r,cd),nearest(r,p,ab),nearest(s,p,ab)))


def _leaders(native,local,project):
    # Native guide extents only. Never compare the infinite tangent.
    spans={}
    for row in native["annotations"]:
        h=row["h"]
        if h not in local:continue
        pts=row.get("g",[])
        if row.get("angle"):
            m=row["angle"]
            a,b,c,q=[project(m[k]) for k in ("first","last","center","arc")]
            radius=np.linalg.norm(q-c)
            t0=math.atan2(*(a-c)[::-1]); da=math.remainder(math.atan2(*(b-c)[::-1])-t0,2*math.pi)
            count=max(2,math.ceil(abs(da)*math.sqrt(radius/(8*.003))))
            t=np.linspace(t0,t0+da,count+1)
            p=c+radius*np.column_stack((np.cos(t),np.sin(t)))
            role="dimension"
        elif (row.get("linear") or row.get("tlinear")) and len(pts)>=4:
            p=np.array([project(v) for v in pts[2:4]])
            role="dimension"
        elif row.get("tradius") and len(pts)>=3:
            p=np.array([project(v) for v in pts[1:3]])
            role="radius_rod"
        elif row.get("ncoord") and len(pts)>=3:
            p=np.array([project(v) for v in pts[:3]])
            role="coordinate"
        else:
            continue
        spans[h]=(role,np.stack((p[:-1],p[1:]),axis=1),p.min(axis=0),p.max(axis=0))
    return spans


def _witnesses(paths,leaders,glyph_ids):
    # The printed extension or tick intersects a real dimension endpoint,
    # even if the dimension itself stops short of its neighbour's ink.
    lines=[(k,*xy[0],pen) for k,xy,pen in paths if k not in glyph_ids and len(xy)==1]
    if not lines:return {}
    ids,a,b,pen=zip(*lines)
    a,b=np.asarray(a),np.asarray(b)
    d=b-a
    length=np.linalg.norm(d,axis=1)
    out={}
    for h,(role,xy,*_) in leaders.items():
        if role!="dimension":continue
        for end,segment in ((xy[0,0],xy[0]),(xy[-1,-1],xy[-1])):
            t=segment[1]-segment[0]
            station=np.clip(((end-a)*d).sum(1)/np.maximum(length**2,1e-18),0,1)
            near=np.linalg.norm(a+station[:,None]*d-end,axis=1)<.15
            transverse=abs(d[:,0]*t[1]-d[:,1]*t[0])>.35*length*np.linalg.norm(t)
            for i in np.flatnonzero(near & transverse & (length>.45) & (length<14)):
                out.setdefault(ids[i],(h,np.array([[a[i],b[i]]]),pen[i]))
    return out


def _paper_conflicts(paths,leaders,letters,calibration):
    ticks=_witnesses(paths,leaders,{k for _,_,_,_,ids,_ in letters for k in ids})
    hits=[];separation=[]
    for i,(h,text,strokes,half,ids,kind) in enumerate(letters):
        low,high=strokes.min(axis=(0,1)),strokes.max(axis=(0,1))
        for k,(owner,tick,pen) in ticks.items():
            if (tick.min(axis=(0,1))>high+.5).any() or (tick.max(axis=(0,1))<low-.5).any():continue
            space=_gap(strokes,tick)-half-pen
            if space<=0:
                hits.append(dict(handle=h,text=text,other=owner,role="printed_end",path=k,gap_mm=round(space,3)))
        for other,word,lines,bpen,bids,category in letters[i+1:]:
            if h==other:continue
            pair={kind,category}=={"tradius","dimension"}
            # A bare saved-print recheck must still find near-touching glyphs.
            # Without the measured extra character advance use the template's
            # 1 mm baseline as a review threshold, never as inferred style approval.
            limit=(calibration["target_gap_mm"] if calibration else 1.) if pair else 0.
            if ((lines.min(axis=(0,1))>high+max(.5,limit+.4)).any() or
                    (lines.max(axis=(0,1))<low-max(.5,limit+.4)).any()):continue
            d=_gap(strokes,lines)-half-bpen
            if d<=limit:
                separation.append(dict(handle=h,other=other,text=text,word=word,
                                      role="text_spacing" if pair else "text_contact",
                                      gap_mm=round(d,3),required_mm=limit))
    return hits,separation


def _arrow_ink(page,leaders,letters):
    ends=[p for kind,xy,_,_ in leaders.values() if kind=="dimension" for p in (xy[0,0],xy[-1,-1])]
    if not ends:return []
    contacts=[]
    for k,path in enumerate(page):
        if path["type"] not in ("fs","f") or not path.get("fill") or max(path["fill"])>.2:
            continue
        low,high=np.array(path["rect"]).reshape(2,2)*(25.4/72)
        if max(high-low)>6 or max(high-low)<.35:continue
        if not np.any(np.all((np.array(ends)>=low-.14)&(np.array(ends)<=high+.14),axis=1)):continue
        lines=np.array([[list(a),list(b)] for kind,*ps in path["items"] if kind=="l" for a,b in [ps]])*25.4/72
        if not len(lines):continue
        for h,text,strokes,half,ids,kind in letters:
            if ((strokes.max(axis=(0,1))<low-.3).any() or (strokes.min(axis=(0,1))>high+.3).any()):continue
            gap=_gap(strokes,lines)-half
            if gap<=0:
                contacts.append(dict(handle=h,text=text,role="filled_arrow",path=k,gap_mm=round(gap,3)))
    return contacts


def _centered_rod(item,annotations,project):
    """Only a uniquely matched finite radius on this very arc may cross its angle text."""
    a=item.get('angle')
    if not a or not a.get('text'):return None
    c,start,stop,t=(project(a[k]) for k in ('center','first','last','text'))
    r=np.linalg.norm(start-c)
    matches=[]
    for note in annotations:
        g=note.get('g',[])
        if not note.get('tradius') or len(g)!=4:continue
        origin,end,arrow=map(project,g[:3])
        if np.linalg.norm(origin-c)>.001 or abs(np.linalg.norm(arrow-c)-r)>.001:continue
        phase=lambda x:math.atan2(*(x-c)[::-1])
        span=math.remainder(phase(stop)-phase(start),math.tau)
        travel=math.remainder(phase(arrow)-phase(start),math.tau)
        if not 0<travel*span or abs(travel)>abs(span)+1e-6:continue
        if _gap(np.array([[t,t]]),np.array([[arrow,end]]))<=.05:matches.append((end,arrow))
    return matches[0] if len(matches)==1 else None


def _printed_paving_clearance(item, tx, strokes, half, ids, drawings, paths, near, scale, own_rod=None):
    """White native DIMTFILL must actually precede these glyphs in this plot.
    A layer, a flag or an unverified mask is never enough to dismiss a contact."""
    if not (item.get('angle') or {}).get('pavingText') or not ids or not drawings:return
    first=min(ids)
    if first<1 or first>=len(drawings):return
    op=drawings[first-1]
    if (not op.get('fill') or min(op['fill'])<.999 or op.get('fill_opacity')!=1
            or len(op['items'])!=6 or any(t[0]!='l' for t in op['items'])):return
    from shapely.geometry import Polygon, MultiPoint
    pts=np.array([[list(t[1]),list(t[2])] for t in op['items']])*25.4/72
    triangles=[]
    for tri in pts.reshape(2,3,2,2):
        if not np.allclose(tri[:,1],np.roll(tri[:,0],-1,axis=0),rtol=0,atol=.002):return
        triangles.append(Polygon(tri[:,0]))
    mask=triangles[0].union(triangles[1])
    h=scale*tx.get('height',tx.get('Height',0))
    glyph=MultiPoint(strokes.reshape(-1,2)).convex_hull
    if (h<=0 or mask.area>glyph.buffer(.56*h).area or not mask.covers(glyph.buffer(half))):return
    # The corresponding plotted edge must have been drawn underneath, and
    # only the independently matched, centred native rod may overprint its own angle.
    seen=False
    lo=strokes.min(axis=(0,1))-.55;hi=strokes.max(axis=(0,1))+.55
    for k,drawn,pen in paths:
        if k in ids or np.any(drawn.max(axis=(0,1))<lo) or np.any(drawn.min(axis=(0,1))>hi):continue
        if _gap(strokes,drawn)>half+pen+.01:continue
        if k>=first:
            if own_rod is None:return
            a,b=own_rod
            # Check both endpoints and the complete path. Do not waive a foreign
            # stroke merely because its direction or layer happens to match.
            if min(max(np.linalg.norm(drawn[0,0]-p),np.linalg.norm(drawn[-1,1]-q))
                   for p,q in ((a,b),(b,a)))>.18:return
            axis=b-a;size=np.linalg.norm(axis)
            if size<.01:return
            along=(drawn.reshape(-1,2)-a)@np.array([axis[1],-axis[0]])/size
            if np.max(np.abs(along))>.18:return
            continue
        if _gap(near,drawn)<=pen:seen=True
    if seen:return dict(handle=item['h'],text=tx['s'],background_path=first-1,glyph_paths=ids)


def real_edge_contacts(native,view,project,paths,local,calibration=None,drawings=()):
    """A review signal only. Never snap real geometry or change a width."""
    edges=_edge_lines(native,view,project)
    paved={o['h'] for o in native.get('model',[]) if o.get('Layer')=='01-广场'
           and o.get('role') in (None,'paving_edge')}
    covered=[]
    centers=np.array([(a.min(axis=(0,1))+a.max(axis=(0,1)))/2 for k,a,pen in paths])
    leaders=_leaders(native,local,project)
    letters=[]
    examined,missing,hits,near_lines={},[],[],[]
    for item in native["annotations"]:
        h=item["h"]
        if h not in local:continue
        for tx in item["tt"]:
            glyph=_text_paths(tx,project,view["CustomScale"],paths,centers)
            if glyph is None:
                missing.append(h)
                continue
            strokes,half,ids=glyph
            examined.setdefault(h,[]).extend(ids)
            kind="tradius" if item.get("tradius") else "coordinate" if item.get("ncoord") else "dimension"
            letters.append((h,tx["s"],strokes,half,ids,kind))
            low,high=strokes.min(axis=(0,1))-.6,strokes.max(axis=(0,1))+.6
            for root,(ls,lower,upper) in edges.items():
                near=ls[((upper>=low)&(lower<=high)).all(axis=1)]
                if not len(near):continue
                d=_gap(strokes,near)-half
                if d<=.003:
                    if root in paved:
                        proof=_printed_paving_clearance(item,tx,strokes,half,ids,drawings,paths,near,view['CustomScale'],
                            _centered_rod(item,(a for a in native['annotations'] if a['h'] in local),project))
                        if proof:
                            covered.append(dict(proof,edge=root));continue
                    hits.append(dict(handle=h,text=tx["s"],edge=root,role="road_or_paving_edge",glyph_to_edge_center_mm=round(d,3)))
            for root,(role,ls,lower,upper) in leaders.items():
                if root==h or np.any(upper<low) or np.any(lower>high):continue
                if role in ("radius_rod","coordinate") and (item.get("angle") or item.get("linear") or item.get("tlinear")):
                    continue  # Owner accepts this, not text-on-text interference.
                gap=_gap(strokes,ls)-half
                if gap<=.003:
                    near_lines.append(dict(handle=h,text=tx["s"],other=root,role=role,gap_mm=round(gap,3)))
    end_offsets=[]
    for h,word,stroke,half,_,kind in letters:
        if kind!="tradius" or h not in leaders:continue
        # _leaders reads grip 1 (free end) before grip 2 (fixed arrow).
        end,tip=leaders[h][1][0]
        length=np.linalg.norm(end-tip)
        if length<=1e-8:continue
        axis=(end-tip)/length
        projection=(stroke.reshape(-1,2)-end)@axis
        end_offsets.append(dict(handle=h,text=word,overhang_mm=round(float(projection.max()+half),4)))
    rejected,crossings=_coordinate_crossings(leaders,letters)
    near_lines.extend(rejected)
    ends,space=_paper_conflicts(paths,leaders,letters,calibration)
    # Bind vector-only candidates to actual glyphs when native data exists.
    # Keep only the affected objects on a targeted check.
    if drawings:
        by_glyph={i:(h,word) for h,word,_,_,seq,kind in letters
                  if kind=='dimension' and word.endswith('°') for i in seq}
        for mark in printed_angular_witnesses(drawings) if by_glyph else ():
            owner=by_glyph.get(mark['glyph'])
            if not owner or by_glyph.get(mark['degree'])!=owner:continue
            if any(r.get('handle')==owner[0] and r.get('path')==mark.get('witness',-1) for r in ends):continue
            ends.append(dict(mark,handle=owner[0],text=owner[1],
                             role='printed_degree' if mark['glyph']==mark['degree'] else 'printed_digit'))

    ends.extend(_arrow_ink(drawings,leaders,letters))
    return dict(radius_end_offsets=end_offsets,coordinate_crossings=crossings,paving_behind_text=covered,printed_ends=ends,spacing=space,leader_contacts=near_lines,checked=len(examined),visible_edge_roots=len(edges),needs_ink=missing,contacts=hits,paths=examined)

def _paper_beziers(items,mm):
    # Adaptive subdivision in physical print units. The endpoints of the
    # control polygon bound the error of each approximating chord.
    segments=[]
    def chord(a,b,c,d,depth=0):
        if depth>=14 or max(np.linalg.norm(b-(2*a+d)/3),np.linalg.norm(c-(a+2*d)/3))<.001:
            segments.append((a,d));return
        l=(a+b)/2;m=(b+c)/2;r=(c+d)/2
        v=(l+m)/2;w=(m+r)/2;mid=(v+w)/2
        chord(a,l,v,mid,depth+1);chord(mid,w,r,d,depth+1)
    for it in items:
        chord(*(np.array(x)*mm for x in it[1:]))
    return np.asarray(segments)


def printed_angular_witnesses(drawings):
    """Review candidates in CAD vector prints without a native handle map.
    Match the stroke run before a degree circle to a transverse witness
    at a printed finite arc end. Do not treat a radius rod as a witness.
    """
    mm=25.4/72
    segments=[];arcs=[];ticks=[];angles=[];runs=[];outlines=[];curved=[]
    for idx,op in enumerate(drawings):
        box=np.array(list(op['rect']))*mm
        w,h=box[2:]-box[:2]
        if op.get('fill') and max(op['fill'])<.2 and .4<max(w,h)<5:
            ticks.append((box[2:]+box[:2])/2)
        if not op.get('color') or max(op['color'])>.2 or not op.get('width'):continue
        pen=op['width']*mm/2;items=op['items']
        if len(items)==1 and items[0][0]=='l' and .45<math.hypot(w,h):
            seg=np.asarray([list(x)for x in items[0][1:3]])*mm
            segments.append((idx,seg,pen))
        # Keep long connected polylines separate from short end ticks
        # and two-piece radius rods. Ignore screened terrain and grids.
        if len(items)>=4 and max(w,h)>12 and pen>=.09 and all(v[0]=='l' for v in items):
            chain=np.array([[list(v[1]),list(v[2])] for v in items])*mm
            if np.max(np.linalg.norm(chain[1:,0]-chain[:-1,1],axis=1))<.05:
                outlines.append((idx,chain,pen,box))
        if items and all(v[0]=='c' for v in items):
            if len(items)==4 and .24<min(w,h) and max(w,h)<1.6 and max(w,h)<1.35*min(w,h):
                angles.append(idx)
            elif max(w,h)>3:
                if pen>=.09:curved.append((idx,items,pen,box))
                for z,j,k in ((items[0],1,2),(items[-1],4,3)):
                    p=np.array(z[j])*mm;t=np.array(z[k])*mm-p
                    if np.linalg.norm(t)>.01:arcs.append((p,t/np.linalg.norm(t)))
    if not angles:return []
    ids,edges,pens=zip(*segments) if segments else ([],[],[])
    edges=np.array(edges).reshape((-1,2,2));ticks=np.array(ticks).reshape((-1,2))
    d=edges[:,1]-edges[:,0];length=np.linalg.norm(d,axis=1)
    finite={}
    for p,t in arcs if len(ticks) else []:
        if np.linalg.norm(ticks-p,axis=1).min()>.32:continue
        f=np.clip(((p-edges[:,0])*d).sum(axis=1)/length**2,0.,1.)
        mask=(np.linalg.norm(edges[:,0]+d*f[:,None]-p,axis=1)<=.17)&(length<18)&(np.abs(d@t)<.15*length)
        for pos in np.flatnonzero(mask):
            key=tuple(sorted(tuple(np.round(v,2)) for v in edges[pos]))
            finite[key]=(ids[pos],edges[pos],pens[pos])
    if not finite and not outlines and not curved:return []
    arc_cache={}
    for deg in angles:
        indices=[];last=drawings[deg]['rect']
        for j in range(deg-1,max(-1,deg-12),-1):
            o=drawings[j];r=o['rect']
            if (not o.get('color') or max(o['color'])>.2 or not o.get('width')
                    or max(r.width,r.height)*mm>6 or len(o['items'])<2
                    or not all(q[0]=='l' for q in o['items'])
                    or max(r.x0-last.x1,last.x0-r.x1,r.y0-last.y1,last.y0-r.y1)*mm>2.1):break
            indices.append(j);last=r
        if len(indices)<3:continue
        for j in [*reversed(indices),deg]:
            o=drawings[j];pen=o['width']*mm/2
            glyph=np.array([[list(x[1]),list(x[2])]for x in o['items']])*mm
            lo=glyph.min(axis=(0,1))-.6;hi=glyph.max(axis=(0,1))+.6
            near_curves=[]
            for k,items,half,box in curved:
                if (box[2:]<lo).any() or (box[:2]>hi).any():continue
                if k not in arc_cache:arc_cache[k]=_paper_beziers(items,mm)
                near_curves.append((k,arc_cache[k],half,box))
            for k,chain,half,box in outlines+near_curves:
                if (box[2:]<lo).any() or (box[:2]>hi).any():continue
                near=chain[((chain.max(axis=1)>=lo)&(chain.min(axis=1)<=hi)).all(axis=1)]
                if not len(near):continue
                gap=_gap(glyph,near)-half-pen
                if gap>0:continue
                # A white native dimension background really hides the earlier
                # path only if its printed triangles cover the full glyph.
                mask=drawings[min(indices)-1] if min(indices)>0 else {}
                if (k<min(indices)-1 and mask.get('fill') and min(mask['fill'])>.999 and
                    mask.get('fill_opacity')==1 and len(mask['items'])==6 and all(x[0]=='l' for x in mask['items'])):
                    pts=np.array([list(x[1]) for x in mask['items']])*mm
                    def inside(tri):
                        v=np.roll(tri,-1,axis=0)-tri
                        delta=glyph.reshape(-1,1,2)-tri[None,:,:]
                        z=delta[:,:,0]*v[:,1]-delta[:,:,1]*v[:,0]
                        return (z.min(axis=1)>=-1e-6)|(z.max(axis=1)<=1e-6)
                    if (inside(pts[:3])|inside(pts[3:])).all():continue
                runs.append(dict(glyph=j,outline=k,edge_type='curve' if k in arc_cache else 'polyline',degree=deg,gap_mm=round(float(gap),3),
                    paper_xy_mm=np.round((lo+hi)*.5,2).tolist()))
            for k,seg,half in finite.values():
                if (seg.min(axis=0)>hi).any() or (seg.max(axis=0)<lo).any():continue
                gap=_gap(glyph,seg[None,:,:])-half-pen
                if gap<=0:
                    runs.append(dict(glyph=j,witness=k,degree=deg,gap_mm=round(float(gap),3),
                        paper_xy_mm=np.round((lo+hi)*.5,2).tolist()))
    return runs
