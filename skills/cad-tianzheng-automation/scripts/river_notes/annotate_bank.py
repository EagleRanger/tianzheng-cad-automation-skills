"""Paper-space river labels after tiling. Source data and labels remain separate."""
import math,re
from pathlib import Path
import numpy as np
import fitz,shapely as sh
from shapely.geometry import Point,LineString,box
from plan_river import project,arrow,validate,axes
MM=72/25.4
# Named rivers have a dedicated paper-height standard. An arrow-only reach has no text.
RIVER_MM=4.0
def river_height(r,basis):
    h=float(r.get('height',0))
    validate(math.isfinite(h),'invalid river height')
    return max(RIVER_MM,h,basis['minimum'])
def frame(data,proof,code,floor=3.5):
    page=next(p for p in proof['pages'] if p['code']==code)
    x,y,u,v=map(float,re.findall(r'-?\d+(?:\.\d+)?',page['window']))
    vs=[q for q in data['views'] if q['w']>50 and x<q['pc'][0]<u and y<q['pc'][1]<v]
    validate(len(vs)==1,'ambiguous print window '+code)
    vp=vs[0];project(vp,vp['target'])
    dates=[d for d in data['dates'] if x<d['pos'][0]<u and y<d['pos'][1]<v and re.fullmatch(r'20\d\d[.年/-]\d\d?月?',d['text'].strip()) and d['pos'][0]>x+(u-x)*.7 and d['pos'][1]<y+(v-y)*.2]
    validate(len(dates)==1,'date value missing or ambiguous '+code)
    d=dates[0]
    return vp, page, np.array([x,v]), dict(date=d['text'],date_handle=d['h'],height=d['ht'],visible=d['hi'][1]-d['lo'][1],minimum=max(3.5,floor,d['ht']))
def channel(data,r):
    entities={q['h']:q for q in data['rows'] if 'h'in q and q.get('parent')==r['reference']}
    def read(spec):
        pts=[]
        for part in spec:
            if isinstance(part,str):part=dict(h=part)
            item=entities[part['h']]
            validate(item['kind']=='line','missing bank')
            seq=item['v'][part.get('first',0):part.get('stop',None)]
            if part.get('reverse'):seq=seq[::-1]
            if pts:validate(math.dist(pts[-1],seq[0])<.6,'bank discontinuity')
            pts.extend(seq)
        return LineString(pts)
    banks=[read(part) for part in r['banks']]
    sources=[(h,*arrow(entities[h]))for h in r['symbols']]
    validate(sources and len(banks)==2 and r['basis'],'need a named reach and evidence')
    return banks,sources
def print_ink(page):
    with fitz.open(page['file'])as doc:
        p=doc[0]; paths=p.get_drawings()
        ink=[];soft=[];weak=[];grid=[]
        for it in paths:
            color=it.get('color')or it.get('fill')
            if not color:continue
            shade=color[0];bb=it['rect']
            if bb.width>415*MM or bb.height>289*MM:continue
            if bb.width<9*MM and bb.height<8*MM:
                g=box(*(np.asarray(tuple(bb))/MM))
                (ink if shade<.54 else soft if shade<.81 else weak).append(g);continue
            for t in it['items']:
                if t[0]=='l':
                    k=LineString([np.asarray(tuple(q))/MM for q in t[1:3]])
                    if .45<=shade<.8 and k.length>75:grid.append(k)
                    elif shade<.54:ink.append(k)
                    elif k.length>80:grid.append(k)
                    else: weak.append(k)
                elif t[0]=='c' and shade<.54:
                    ink.append(LineString([np.asarray(tuple(q))/MM for q in t[1:]]))
        for t in p.get_text('words'):
            g=box(*(np.asarray(t[:4])/MM));ink.append(g)
        return tuple(sh.STRtree(T)for T in (ink,soft,weak,grid))
def tangent(bank,p,reach=6):
    st=bank.project(Point(p))
    a=bank.interpolate(max(0,st-reach));b=bank.interpolate(min(bank.length,st+reach))
    u=np.subtract(b.coords[0],a.coords[0])
    return u/max(np.linalg.norm(u),1.e-9)
def grid_penalty(tc,unit,ht,txt,grid):
    # For a three-character Song name, use its printed glyph advance, not the whole inter-character gap.
    n=len(txt.replace(' ',''))
    if not n or len(grid.geometries)==0:return 0
    cost=0.
    for i in range(n):
        dot=Point(tc+unit*(i-(n-1)*.5)*ht*2.16)
        for ix in grid.query(dot,predicate='dwithin',distance=ht*.83):
            clearance=grid.geometries[ix].distance(dot)
            cost+=max(0,ht*.80-clearance)*2.8
    return cost

def candidates(v,page,origin,basis,r,geom,index,occupied):
    banks,sources=geom;ink,soft,weak,grid=index;z=v['z']
    txt=' '.join(r['name'].replace(' ',''))
    ht=river_height(r,basis)
    label_half=ht*(len(txt.replace(' ',''))*.76+(len(txt.split())-1)*.34+.3)
    length=ht*2.7
    pad=ht*.56
    paper=lambda x:(project(v,x)-origin)*[1,-1]
    in_model=lambda pt: np.array(v['target'])+(np.array(v['view'])+((pt-origin)*[1,-1]-v['pc'])/z)
    c0=paper(np.array(v['target'])+np.array(v['view'])@np.array([[math.cos(v['twist']),-math.sin(v['twist'])],[math.sin(v['twist']),math.cos(v['twist'])]]))
    span=np.array([v['w'],v['h']])/2
    clip=box(*(c0-span+2.5),*(c0+span-2.5)).difference(box(287,209,420,297))
    if r.get('skip'):return []
    lines=sh.STRtree([LineString(paper(np.array([u,w])))for _,u,w in sources])
    opts=[]
    for st in np.arange(0,banks[0].length,max(.25,1.55/z)):
        a=np.array(banks[0].interpolate(st).coords[0])
        b=np.array(banks[1].interpolate(banks[1].project(Point(a))).coords[0])
        mid=(a+b)*.5;at=paper(mid)
        if not clip.buffer(3).covers(Point(at)):continue
        idx,t0,t1=min(sources,key=lambda q:math.dist(q[1],mid))
        current=t1-t0;current/=np.linalg.norm(current)
        if np.linalg.norm(mid-t0)>r['max_distance']:continue
        u1=tangent(banks[0],mid);u2=tangent(banks[1],mid)
        if u1@u2<0:u2=-u2
        if u1@u2<.70:continue
        u=(u1+u2)/np.linalg.norm(u1+u2)
        if u@current<0:u=-u
        paired=r.get('confirmed_banks',False) and not r.get('overview')
        if paired:
            # The survey arrow supplies direction only. Measure the common section
            # between verified shores, not two independently nearest water features.
            from importlib.util import spec_from_file_location,module_from_spec
            global _bank_geometry
            if '_bank_geometry' not in globals():
                f=Path(__file__).resolve().parents[3]/'cad-dimension-annotation/scripts/layout_policy.py'
                spec=spec_from_file_location('cad_bank_geometry',f)
                _bank_geometry=module_from_spec(spec);spec.loader.exec_module(_bank_geometry)
            try:
                mid,u,(a,b)=_bank_geometry.mid_reach(*banks,mid,current,max(10,14/z))
            except ValueError:continue
            at=paper(mid)
        if u@current<math.cos(math.radians(r.get('max_turn',25))):continue
        az=math.atan2(u[1],u[0]);pu=np.array([math.cos(az+v['twist']),-math.sin(az+v['twist'])])
        n=np.array([-pu[1],pu[0]])
        if abs(pu@(paper(a)-paper(b)))>.78*np.linalg.norm(a-b)*z:continue
        width=abs((paper(b)-paper(a))@n)
        compact=width<ht*1.1
        if width<.2 and not r.get('overview'):continue
        if r.get('overview') and not r.get('station_limits'):continue
        if r.get('station_limits') and not r['station_limits'][0]<=st<=r['station_limits'][1]:continue
        # Use bank-normal distances at both text ends, and reject positions beyond a finite reach.
        gaps=[]
        for uoff in (-label_half-length*.47,0,label_half+length*.47):
            point=mid+uoff*u/z
            sides=[(paper(bank.interpolate(bank.project(Point(point))).coords[0])-paper(point))@n for bank in banks]
            gaps.append((min(sides),max(sides)))
        left=max(g[0] for g in gaps);right=min(g[1] for g in gaps)
        if right-left<ht*.48 and not (r.get('overview') or r.get('narrow')):continue
        shifts=[0.]
        if r.get('overview'):shifts=[-8,8,-12,12,-17,17]
        elif r.get('narrow') and (compact or right-left<ht*1.3):
            shifts=[-(width*.5+ht*.97),width*.5+ht*.97,-(width*.5+ht*1.6),width*.5+ht*1.6]
        elif not compact:
            shifts.extend([y for y in (-.65,.65,-1.6,1.6,-3.2,3.2)if y>left+ht*.59 and y<right-ht*.59])
        if paired:shifts=[0.]
        for shift in shifts:
            offset=mid+shift*np.array([u[1],-u[0]])/z
            spot=at+n*shift
            if not shift and not (left < -ht*.20 and right>ht*.20):continue
            start=spot+pu*(label_half-length/2+pad*.5)
            end=start+pu*length;tc=spot-pu*(length+pad)*.5
            def shape(o,hh,ww):return sh.Polygon([o+pu*m+n*t for m,t in ((-ww,-hh),(-ww,hh),(ww,hh),(ww,-hh))])
            zone=shape(tc,ht*.71,label_half);arr=shape((end+start)*.5,ht*.39,length*.5+.15)
            allbox=sh.union_all([zone,arr]).convex_hull
            if not clip.contains(allbox) or any(allbox.distance(o)<3 for o in occupied):continue
            if len(ink.query(allbox,predicate='dwithin',distance=.66)):continue
            # Do not place a second arrow immediately beside an existing survey symbol.
            close=bool(len(lines.query(allbox,predicate='dwithin',distance=4.0)))
            if close and not (r.get('narrow')or r.get('overview')):continue
            small=len(soft.query(zone,predicate='intersects'))
            fine=len(weak.query(zone,predicate='intersects'))
            gray=len(grid.query(zone,predicate='intersects'))
            if r.get('overview') and len(soft.query(allbox,predicate='intersects'))>0:continue
            score=.185*abs(spot[0]-c0[0])+.103*abs(spot[1]-c0[1])+small*.49+fine*.085+len(soft.query(arr,predicate='intersects'))*.52+gray*.25+abs(shift)*.46+(1-u@current)*15+float(close)*7+.009*math.dist(t0,mid)+max(0,ht*1.45-(right-left))*.9
            tail=offset+u*(label_half-length/2+pad*.5)/z
            score+=grid_penalty(tc,pu,ht,txt,grid)
            data=dict(vp=v['vp'],code=page['code'],river=txt,source=idx,space='paper',reach=r['id'],action='local',height=ht,azimuth=az,at=(offset-u*(length+pad)*.5/z).tolist(),tail=tail.tolist(),head=(tail+u*length/z).tolist(),fingerprint=axes(v))
            info=dict(score=round(score,3),date=basis,bank_width_mm=round(width,3),normal_shift=round(shift,2),bank=mid.tolist(),model_deg=round(math.degrees(az),3),paper_deg=round(math.degrees(az+v['twist']),3),hint_deg=round(math.degrees(math.atan2(current[1],current[0])),3),soft=small,fine=fine,grid=gray,screen_center=spot.tolist(),bounds=list(allbox.bounds),bank_station=st)
            opts.append((score,data,info,allbox))
    return sorted(opts,key=lambda x:x[0])
def mark_by_symbol(v,page,origin,basis,r,geom,index,occupied):
    """Retain the measured station when the existing symbol can carry a paper name."""
    banks,sources=geom;ink,soft,weak,grid=index;z=v['z']
    ht=river_height(r,basis)
    txt=' '.join(r['name'].replace(' ',''))
    half=ht*(.76*len(txt.split())+.34*(len(txt.split())-1)+.20)
    paper=lambda x:(project(v,x)-origin)*[1,-1]
    c0=(np.array(v['pc'])-origin)*[1,-1];span=np.array([v['w'],v['h']])/2
    clip=box(*(c0-span+2),*(c0+span-2)).difference(box(286,209,420,297))
    opts=[]
    for key,t0,t1 in sources:
        p0,p1=paper(t0),paper(t1)
        if not clip.covers(LineString([p0,p1])) or np.linalg.norm(p1-p0)<6:continue
        f=t1-t0;f=f/np.linalg.norm(f)
        pu=(p1-p0)/np.linalg.norm(p1-p0);n=np.array([-pu[1],pu[0]])
        at=(t0+t1)/2.
        sides=[(paper(bank.interpolate(bank.project(Point(at))).coords[0])-paper(at))@n for bank in banks]
        if max(sides)*min(sides)>=0:continue
        angles=[tangent(bank,at,4) for bank in banks]
        if min(abs(d@f)for d in angles)<math.cos(math.radians(19 if r.get('narrow')else 6)):continue
        width=max(sides)-min(sides)
        az=math.atan2(f[1],f[0]);arr=LineString([p0,p1]).buffer(1.5)
        if len(ink.query(arr,predicate='intersects')):continue
        for sg in [-1]:
            for adj in ((0,1.2,2.5,4,6,8,10,12,14) if r.get('narrow') else (0,1.2,2.5,4,6)):
                for normal in ([0] if not r.get('narrow') else [0,-1.5,1.5,-3,3,-6,6,-10,10]):
                    t=(t0 if sg==-1 else t1)+sg*f*(half+1.6+adj)/z+np.array([f[1],-f[0]])*normal/z
                    tc=paper(t)
                    if normal==0 and not r.get('narrow'):
                        ss=[(paper(bank.interpolate(bank.project(Point(t))).coords[0])-tc)@n for bank in banks]
                        if max(ss)<ht*.25 or min(ss)>-ht*.25:continue
                    zone=sh.Polygon([tc+pu*x+n*y for x,y in ((-half,-ht*.68),(half,-ht*.68),(half,ht*.68),(-half,ht*.68))])
                    merged=sh.union_all([zone,arr]).convex_hull
                    if not clip.contains(merged)or any(merged.distance(o)<2.3 for o in occupied):continue
                    if len(ink.query(zone,predicate='dwithin',distance=.55)):continue
                    ns=len(soft.query(zone,predicate='intersects'));nw=len(weak.query(zone,predicate='intersects'));ng=len(grid.query(zone,predicate='intersects'))
                    sc=abs(tc[0]-c0[0])*.105+abs(tc[1]-c0[1])*.038+ns*.42+nw*.09+adj*.41+abs(normal)*1.45+(sg>0)*6+ng*.2
                    sc+=grid_penalty(tc,pu,ht,txt,grid)
                    m=dict(vp=v['vp'],code=page['code'],river=txt,source=key,space='paper',reach=r['id'],action='reinforce',height=ht,azimuth=az,at=t.tolist(),tail=t0.tolist(),head=t1.tolist(),fingerprint=axes(v))
                    ev=dict(score=round(sc,2),date=basis,bank_width_mm=round(width,3),normal_shift=normal,bank=at.tolist(),model_deg=round(math.degrees(az),3),paper_deg=round(math.degrees(az+v['twist']),3),hint_deg=round(math.degrees(az),3),soft=ns,fine=nw,grid=ng,screen_center=tc.tolist(),bounds=list(merged.bounds))
                    opts.append((sc,m,ev,merged))
    return sorted(opts,key=lambda t:t[0])

def flow_only(v,page,origin,basis,r,geom,index,occupied):
    # Trace a verified flow symbol in place, or fit an open arrow in a narrow reach.
    z=v['z']; banks,sources=geom;ink,soft,weak,grid=index
    point=lambda w:(project(v,w)-origin)*[1,-1]
    c0=(np.array(v['pc'])-origin)*[1,-1]
    frame=box(*(c0-np.array([v['w'],v['h']])*.5+2.2),*(c0+np.array([v['w'],v['h']])*.5-2.2))
    opts=[]
    def attempt(start,end,key,t0,t1,anchor,old):
        f=(t1-t0)/np.linalg.norm(t1-t0);u=(end-start)/np.linalg.norm(end-start)
        if u@f<math.cos(math.radians(34)):return
        pu=point(end)-point(start);pu/=np.linalg.norm(pu);N=np.array([-pu[1],pu[0]])
        p=point(start);q=point(end)
        s=LineString([p,q]).buffer(max(.68,np.linalg.norm(q-p)*.084))
        if not frame.covers(s) or len(ink.query(s,predicate='dwithin',distance=.12)) or any(s.distance(h)<3 for h in occupied):return
        if not old and any(s.distance(LineString([point(g),point(h)]))<1.8 for _,g,h in sources):return
        for fraction in (.05,.5,.95):
            pt=start+(end-start)*fraction
            side=[(point(w.interpolate(w.project(Point(pt))).coords[0])-point(pt))@N for w in banks]
            if max(side)<.10 or min(side)>-.10:return
        az=math.atan2(u[1],u[0]);mid=(p+q)*.5
        narrowhits=len(soft.query(s,predicate='intersects'))
        score=abs(mid[1]-c0[1])*.18+max(0,9-np.linalg.norm(p-q))*.65+narrowhits*.6+len(grid.query(s,predicate='intersects'))*.24+(0 if old else 4)+35*(1-u@f)
        rec=dict(vp=v['vp'],code=page['code'],river='',source=key,space='paper',reach=r['id'],action='flow',height=basis['minimum'],azimuth=az,at=anchor.tolist(),tail=start.tolist(),head=end.tolist(),fingerprint=axes(v))
        ev=dict(score=round(score,2),date=basis,normal_shift=0,bank=anchor.tolist(),model_deg=round(math.degrees(az),3),paper_deg=round(math.degrees(az+v['twist']),3),hint_deg=round(math.degrees(math.atan2(f[1],f[0])),3),soft=narrowhits,screen_center=mid.tolist(),bounds=list(s.bounds),existing=old)
        opts.append((score,rec,ev,s))
    for key,a,b in sources:
        if np.linalg.norm(a-b)*z>=6.0:attempt(a,b,key,a,b,(a+b)/2,True)
    for st in np.arange(0,banks[0].length,.8/z):
        a=banks[0].interpolate(st);b=banks[1].interpolate(banks[1].project(a))
        middle=(np.array(a.coords[0])+b.coords[0])*.5
        if not frame.contains(Point(point(middle))):continue
        k,x,y=min(sources,key=lambda z:math.dist(z[1],middle))
        if math.dist(middle,x)>r['max_distance']:continue
        u=tangent(banks[0],middle,4);w=tangent(banks[1],middle,4)
        if u@w<0:w=-w
        if u@w<.63:continue
        direction=u+w;direction/=np.linalg.norm(direction)
        if (y-x)@direction<0:direction=-direction
        for h in (5.,4.,3.2):
            attempt(middle-direction*h/z,middle+direction*h/z,k,x,y,middle,False)
    return sorted(opts,key=lambda x:x[0])

def plan_sheet(data,proof,rule,source,geometries):
    v,page,o,ref=frame(data,proof,rule['code'],source.get('min_height',3.5))
    ink=print_ink(page);chosen=[];held=[];occupied=[]
    for name in rule['reaches']:
        r=source['catalog'][name]
        rr=dict(r,id=name,overview=rule.get('overview',False))
        if rr['overview']:rr['station_limits']=[0,1e6]
        if rr.get('arrow_only'):
            opts=flow_only(v,page,o,ref,rr,geometries[name],ink,occupied)
            if not opts:held.append([name,'flow_no_fit']);continue
            _,m,ev,g=opts[0];chosen.append((m,ev));occupied.append(g)
            continue
        if not rr['name'] or not rr['basis']:held.append([name,'unverified_name']);continue
        opts=candidates(v,page,o,ref,rr,geometries[name],ink,occupied)
        # Compare only confirmed open arrows and avoid two impressions on a clear shaft.
        if not rr['overview'] and not rr.get('confirmed_banks'):
            opts+=mark_by_symbol(v,page,o,ref,rr,geometries[name],ink,occupied)
            opts.sort(key=lambda opt:opt[0])
        if opts and r.get('preferred') and v['z']<=1.4 and not rr['overview']:
            fav=[opt for opt in opts if opt[1]['source']==r['preferred'] and abs(opt[2]['screen_center'][0]-200)<62]
            if fav:opts=fav
        if not opts:held.append([name,'no_fit']);continue
        _,m,ev,g=opts[0];chosen.append((m,ev));occupied.append(g)
    return dict(code=rule['code'],viewport=v['vp'],date=ref,labels=chosen,held=held)
