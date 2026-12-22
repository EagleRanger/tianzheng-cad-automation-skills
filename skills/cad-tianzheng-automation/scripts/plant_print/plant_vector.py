"""Vector planting layout. All groups are recomputed in sheet mm. No project-specific points."""
import math, json, sys, hashlib
from pathlib import Path
import numpy as np
import shapely as sh
from shapely.geometry import Polygon, LineString, Point, box
from shapely.strtree import STRtree
from shapely.ops import unary_union
from fit_source_edges import dense
from visible_groundcover import pockets
from planting_inline import one_line
from tree_turns import turn_check
def check(value,reason):
    if not value: raise ValueError(reason)
def body(t):
    return ''.join(q['s'] for q in t['tt']).replace(' ','')
def points(r):
    return np.array([v['p'][:2] for v in r['v']])
def curve(row):
    vs=[]
    for v in row['v']:
        if not vs or math.dist(vs[-1][:2],v['p'][:2])>1e-7:vs.append([*v['p'][:2],v['b']])
    if len(vs)<2:raise ValueError('degenerate curve '+row['h'])
    if row['Closed'] and math.dist(vs[-1][:2],vs[0][:2])>1e-7:vs.append(vs[0])
    return dense(vs,.065)
def support(g):
    return np.asarray(g)[:,:2]
def R(angle):
    c,s=math.cos(angle),math.sin(angle)
    return np.array([[c,s],[-s,c]])
def to3(p):return [float(p[0]),float(p[1]),0.]
def narrow(t):
    # Recover extents of the native glyph run from its WCS bounding rectangle.
    c=abs(math.cos(t['Rotation']));s=abs(math.sin(t['Rotation']))
    x,y,w,h=t['b'];dx=w-x;dy=h-y
    return (dx*c-dy*s)/(c*c-s*s) if abs(c*c-s*s)>.05 else dx*c+dy*s
def sides(ob):
    return np.array([[ob[0],ob[1]],[ob[2],ob[3]]])
def fits(bb,frames):
    return [idx for idx,(a,b,c,d) in frames.items() if a<=bb[0] and b<=bb[1] and c>=bb[2] and d>=bb[3]]
class Scene:
    def __init__(self,native,job,node):
        self.node=node
        self.rows=rows={r['h']:r for r in native['rows']}
        vs=[next(v for v in native['views'] if v['h']==h)for h in node['views']]
        v=vs[0]
        self.scale=v['CustomScale'];self.tw=v['TwistAngle']
        self.origin=np.array(v['target'][:2])+np.asarray(v['view'])@R(-self.tw)
        self.mat=R(self.tw)*self.scale
        self.frames={}
        for w in vs:
            check(w['TwistAngle']==self.tw and abs(w['CustomScale']-self.scale)<1e-5,'Mix of unrelated view scales')
            t=self.P(w['target'][:2])+np.array(w['view'])*self.scale
            span=np.array([w['Width'],w['Height']])*.5-1.1
            self.frames[w['h']]=[*list(t-span),*list(t+span)]
        self.forest={};self.ctr={}
        for h,z in node['trees'].items():
            ob=rows[h];check(math.dist(ob['pt'][:2],z['base'])<1e-6,h+' tree moved')
            cr=self.P(z['center']);self.ctr[h]=cr
            if 'crown'in z:poly=Polygon(self.P(z['crown']))
            else:
                lo,hi=sides(ob['b']);poly=Point(cr).buffer(min(hi-lo)*.5*self.scale,quad_segs=24)
            check(poly.is_valid and poly.contains(Point(cr)),h+' crown')
            self.forest[h]=poly
        self.cids=list(self.forest)
        self.canopy=STRtree(list(self.forest.values()))
        self.chains={}
        for g in node['groups']:
            expected=np.array([self.ctr[h] for h in g['trees']])
            key=g['chain']
            if key:
                tr=self.P(points(rows[key]))
                check(len(tr)==len(expected) and min(np.max(np.abs(tr-x)) for x in (expected,expected[::-1]))<.0001,'chain/centre '+key)
                self.chains[key]=LineString(tr)
            check(len({node['trees'][h]['species']for h in g['trees']})==1,'mixed species')
            check(body(rows[g['text']]).endswith(str(len(expected))+'株'),g['text']+' count')
        ids=[h for g in node['groups']for h in g['trees']]
        check(len(set(ids))==len(ids)==len(self.forest),'duplicate tree')
        from tree_proximity import regroup
        self.combined=regroup(node,rows)
        self.groups=list(node['groups'])
        self.by_keep={item['keep']:item for item in self.combined}
        for plan in self.combined:
            originals=plan['sources'];seq=plan['order'];head=originals[0]
            members=[x for g in originals for x in g['trees']]
            check(sorted(seq)==sorted(members),'group inventory changed')
            for g in originals:
                self.groups.remove(g)
                if g['chain']:del self.chains[g['chain']]
            self.chains[head['chain'] or 'new_'+head['text']]=LineString([self.ctr[h] for h in seq])
            self.groups.append(dict(head,trees=seq))
        self.permanent=STRtree(list(self.chains.values()))
        self.surfaces={};self.plants=[]
        for a in node['areas']:
            tag=a['label'];parts=[]
            for h in a['rings']:
                r=rows[h];check(r['Closed'],h+' open boundary')
                poly=Polygon(self.P(curve(r)))
                if not poly.is_valid:poly=sh.make_valid(poly)
                parts.append(poly)
            area=parts[0]
            for x in parts[1:]:area=area.symmetric_difference(x)
            tr=rows[tag]
            check(a['plant']==tr['tt'][0]['s'] and abs(float(tr['tt'][1]['s'][:-1])-a['area'])<.51,'plant or area mismatch '+tag)
            delta=area.area/self.scale**2-a['area']
            check(abs(delta)<max(.075,a['area']*.003),tag+' area differs '+str(delta))
            self.surfaces[tag]=area
            if a['plant'] in job['grass']:self.plants.append(area)
        self.lawn=unary_union(self.plants);sh.prepare(self.lawn)
        self.land=unary_union(list(self.surfaces.values()));sh.prepare(self.land)
        self.bars=[];self.road=[]
        for r in rows.values():
            if r.get('Layer') not in job['layers'] or 'v' not in r:continue
            cr=LineString(self.P(curve(r)))
            if cr.distance(self.land)>55:continue
            self.bars.append(cr)
            if '中线'in r['Layer']:self.road.append(cr)
        for rings in job.get('paving',[]):
            face=None
            for key in rings:
                check(rows[key]['Closed'],'unclosed paving '+key)
                poly=sh.make_valid(Polygon(self.P(curve(rows[key]))))
                face=poly if face is None else face.symmetric_difference(poly)
            if face.distance(self.land)<55:self.bars.append(face)
        self.edges=STRtree(self.bars)
        self.axes=STRtree(self.road)
        self.used=[];self.bound=[];self.reserved=STRtree([])
        self.plans=[];self.marks=[];self.grass=set(job['grass'])
    def P(self,pts):return (np.array(pts)[...,:2]-self.origin)@self.mat
    def W(self,pts):return np.array(pts)@self.mat.T/self.scale**2+self.origin
    def add(self,obj):
        self.used.extend([obj['body'],obj['line']])
        self.reserved=STRtree(self.used)
        self.plans.append({k:v for k,v in obj.items() if k not in ('body','line')})
        self.marks.append(obj['mark'])
    def legal(self,foot,leg,shelf,b,head,own,grade):
        # Reject real cross-group intersections, not mere crossings of the road baseline.
        gap=(.52,.30,.13)[grade]
        if len(self.reserved.query(b,predicate='dwithin',distance=gap)) or len(self.permanent.query(b,predicate='dwithin',distance=gap)):return False
        if len(self.canopy.query(b,predicate='dwithin',distance=gap)) or len(self.edges.query(b,predicate='dwithin',distance=gap)):return False
        if len(self.canopy.query(shelf,predicate='dwithin',distance=gap*.52)) or len(self.edges.query(shelf,predicate='dwithin',distance=gap*.45)):return False
        if len(self.permanent.query(shelf,predicate='dwithin',distance=gap)) or len(self.reserved.query(shelf,predicate='dwithin',distance=gap)):return False
        if len(self.reserved.query(leg,predicate='dwithin',distance=gap*.6)):return False
        if not own and len(self.permanent.query(leg,predicate='dwithin',distance=gap*.6)):return False
        return True

    def clipping(self,body,line,view_rank=None):
        # All measurements in paper millimetres, all views of the same type stay on.
        a,b,c,d=body.bounds
        left,bottom,right,top=line.bounds
        score=0
        for view, (x,y,u,v) in self.frames.items():
            x-=1.1;y-=1.1;u+=1.1;v+=1.1
            if a<u+.30 and c>x-.30 and b<v+.30 and d>y-.30:
                if min(a-x,u-c,b-y,v-d)<.30:score+=80
                elif min(left-x,u-right,bottom-y,v-top)<.15:score+=48
                elif view_rank and view_rank[view]<max(view_rank.values()):
                    proportion=view_rank[view]/max(1,max(view_rank.values()))
                    score+=min(16,(1-proportion)*20)
            if left<u and right>x and bottom<v and top>y:
                if min(left-x,u-right,bottom-y,v-top)<.05:score+=33.0
        return score
    def tree(self,g):
        label=self.rows[g['text']];lead=self.rows[g['lead']]
        ids=g['trees'];k=g['text'];old=points(lead);orig=self.P(old)
        check(len(old)==3 and all(abs(u['b'])<1e-9 for u in lead['v']),k+' unsupported leader')
        text=label['tt'];rot=text[0]['Rotation']
        check(abs(math.remainder(rot+self.tw,2*math.pi))<.0001,'wrong native orientation '+k)
        turn=R(-rot-self.tw)
        # Compute glyph centres in the exact local frame; unrotate the true individual extents.
        def C(x):return self.P(np.mean(sides(x['b']),axis=0))@turn
        X=[C(t)[0] for t in text]
        lo=min(a-narrow(t)*self.scale/2 for a,t in zip(X,text))
        hi=max(a+narrow(t)*self.scale/2 for a,t in zip(X,text))
        mid=(lo+hi)*.5;old0=orig@turn;sect=old0[1]
        ht=max(t['Height'] for t in text)*self.scale
        gap=min(C(t)[1]-t['Height']*self.scale*.5 for t in text)-sect[1]
        check(2.3<ht<4.2,'text height '+k)
        width=hi-lo+1.6
        elbow=ht*.28
        # A tree count survives the sheet cut. Place its single label at the end
        # with the most visible centres, without editing any tree, chain, or view.
        view_rank={v:sum(x0<=self.ctr[t][0]<=x1 and y0<=self.ctr[t][1]<=y1 for t in ids)
                   for v,(x0,y0,x1,y1) in self.frames.items()}
        best_count=max(view_rank.values())
        opts=[]
        for idx in ([0,-1] if len(ids)>1 else [0]):
            tid=ids[idx];root=self.ctr[tid]@turn
            neighbor=self.ctr[ids[1 if idx==0 else -2]]@turn-root if len(ids)>1 else None
            near_old=np.linalg.norm(root-old0[0])<.001
            for side in (-1,1):
                for vert in (1,-1):
                    for ratio in (0.,.4,.75,1.,1.5,2.4,4.):
                        u=np.array([side*ratio,vert])/math.hypot(1,ratio)
                        if neighbor is not None and u@neighbor>1e-9:continue
                        for length in (5.6,6.7,7.8,9,10.5,12,14,16,19,22,25,30,36,44):
                            knee=root+u*length
                            score=length+min(4.,.32*np.linalg.norm(knee-sect))+(0 if near_old else 1.8)+(.0 if ratio==0 else 1.1 if ratio==1 else 2.2)
                            opts.append((score,idx,tid,root,knee,side))
                if near_old and np.linalg.norm(sect-root)>.1 and side*(sect[0]-root[0])>=-1e-8 and (neighbor is None or neighbor@(sect-root)<1e-7):
                    opts.append((np.linalg.norm(sect-root)-2.2,idx,tid,root,sect,side))
        best=None
        for grade in range(3):
            for score,idx,tid,root,knee,side in sorted(opts,key=lambda z:z[0]):
                if best and score>=best[0]:break
                end=knee+[side*width,0];lx=min(knee[0],end[0]);y=knee[1]
                path=np.array([root,knee,end])@turn.T
                line=LineString(path);leg=LineString(path[:2]);shelf=LineString(path[1:])
                b=Polygon(np.array([[lx+.55,y+.45],[lx+width-.55,y+.45],[lx+width-.55,y+elbow+ht+.2],[lx+.55,y+elbow+ht+.2]])@turn.T)
                windows=fits(sh.total_bounds([line,b]),self.frames)
                if not windows:continue
                if not self.legal(knee,leg,shelf,b,root,True,grade):continue
                if any(self.cids[u]!=tid for u in self.canopy.query(leg,predicate='dwithin',distance=.16)):continue
                noTip=LineString([leg.interpolate(.55),leg.coords[-1]])
                if len(self.permanent.query(noTip,predicate='dwithin',distance=.21)):continue
                inGrass=self.lawn.covers(b)
                extra=(0 if inGrass else 3.8)+len(self.axes.query(leg,predicate='intersects'))*2
                if not inGrass and self.land.intersects(b):extra+=3
                extra+=self.clipping(b,line,view_rank)
                extra+=9*(best_count-max(view_rank[v]for v in windows))
                if best and score+extra>=best[0]:continue
                shift=np.array([lx+width*.5-mid,y-sect[1]+elbow-gap])@turn.T@self.mat.T/self.scale**2
                out=self.W(path)
                target=(shift@self.mat)@turn
                check(abs(sect[1]+gap+target[1]-y-elbow)<1e-6 and abs(mid+target[0]-lx-width*.5)<1e-6,'tree text and shelf detached')
                chain=[self.node['trees'][x]['center'] for x in ids]
                ang=turn_check(chain,out.tolist(),rot,1e-5)
                if ang['errors']:continue
                mark=dict(kind='tree',key=g['lead'],text=k,chain=g['chain'],old=[to3(a)for a in old],atEnd=to3(out[0]),delta=to3(out[1]-old[1]),shelfEnd=to3(out[2]),textShift=to3(shift))
                if k in self.by_keep:
                    originals=self.by_keep[k]['sources']
                    base=text[0]['s'].strip()
                    original_rows=[]
                    for prior in originals:
                        old_label=prior['text'];name=base+' '+str(len(prior['trees']))+'株'
                        check(body(self.rows[old_label])==name.replace(' ',''),'different plant or quantity')
                        original_rows.append(dict(key=prior['lead'],chain=prior['chain'],text=old_label,oldName=name))
                    mark.update(merged=[to3(t)for t in chain],sourceGroups=original_rows,
                                newName=base+' '+str(len(ids))+'株')
                best=score+extra,dict(id=k,plant=mark.get('newName',body(label)),family='tree',head=tid,leg=leg.length,tip=out[0].tolist(),angle=ang,body=b,line=line,windows=windows,grade=grade,mark=mark)
            if best:return best[1]
        return None

    def landing(self,tag,old,height,width):
        zone=self.surfaces[tag]
        nearby=self.canopy.query(zone,predicate='intersects')
        free=zone.difference(unary_union([self.forest[self.cids[i]]for i in nearby]))
        if free.is_empty:return []
        P=Point(old)
        pts=[]
        # A readable old point is eligible, not fixed. Include local clearings and the largest interior disc.
        if free.contains(P):pts.append((free.boundary.distance(P),tuple(old)))
        for q in sh.get_parts(free):
            if q.geom_type!='Polygon' or q.area<.02:continue
            pole=sh.maximum_inscribed_circle(q,tolerance=.025)
            if pole.length>.16:pts.append((pole.length,pole.coords[0]))
        pts.extend(pockets(free,old.tolist(),height,min(12.,width)))
        ans=[]
        for rad,xy in sorted(pts,key=lambda t:math.dist(old,t[1])*.15-2*min(t[0],6)):
            if rad<.18 or any(math.dist(xy,p)<.5 for _,p in ans):continue
            if not zone.contains(Point(xy)):continue
            if len(self.permanent.query(Point(xy),predicate='dwithin',distance=.65)):continue
            if len(self.reserved.query(Point(xy),predicate='dwithin',distance=.65)):continue
            ans.append((rad,np.array(xy)))
        return ans[:10]
    def ground(self,a,opposite=False):
        tag=a['label'];row=self.rows[tag]
        tt=row['tt']; gg=row['gg']
        check(len(gg)==5 and len(tt)==3 and tt[-1]['s']=='2','unsupported area '+tag)
        rot=tt[0]['Rotation'];height=tt[0]['Height']*self.scale
        check(2.3<height<4.2 and abs(math.remainder(rot+self.tw,math.tau))<.0001,tag+' print basis')
        axis=R(-rot-self.tw)
        knee,end,old=self.P(gg[:3])@axis
        side=1 if end[0]>knee[0] else -1
        if opposite:side=-side
        name=tt[0]['s'];amount=tt[1]['s']+'^U2^U'
        text=one_line(name,amount);inline=name in self.grass
        width=sum(narrow(t)for t in tt)*self.scale+1.5*height if inline else np.linalg.norm(end-knee)
        fields=self.landing(tag,old@axis.T,height,width)
        zone=self.surfaces[tag]
        options=[]
        for radius,pt in fields:
            root=pt@axis
            offset=np.linalg.norm(root-old)
            if radius<.45 and max(r for r,p in fields)>.58:continue
            cost=.29*offset+4.0*max(0.,3.2-radius)+9.*max(0.,1.5-radius)
            for vert in (1,-1):
                for ratio in (0.,.5,1.,1.75,3.,.2,.1,.155,.164,.3):
                    u=np.array([side*ratio,vert])/math.hypot(ratio,1.)
                    for length in (4,5.25,6.5,8,10,12,14,16,18,21,24,27,28.5,29.5,31,35,40,46,52):
                        b=root+u*length
                        score=cost+length+(.0 if ratio==0 else 1.65 if ratio==1 else 2.75)
                        if length<5:score+=2
                        options.append((score,root,b,radius))
        best=None
        for grade in range(4):
            for score,root,b,radius in sorted(options,key=lambda a:a[0]):
                if best and score>=best[0]:break
                e=b+[side*width,0];left=min(b[0],e[0]);y=b[1]
                path=np.array([root,b,e])@axis.T
                line=LineString(path);leg=LineString(path[:2]);shelf=LineString(path[1:])
                low=y+(.45 if inline else -height*1.36);high=y+height*1.36
                body=Polygon(np.array([[left+.35,low],[left+width-.35,low],[left+width-.35,high],[left+.35,high]])@axis.T)
                windows=fits(sh.total_bounds([line,body]),self.frames)
                if not windows or not self.legal(b,leg,shelf,body,root,False,min(grade,2)):continue
                crowns=self.canopy.query(leg,predicate='intersects') if grade==3 else self.canopy.query(leg,predicate='dwithin',distance=.15)
                pinch=[]
                if len(crowns):
                    # Only a fully surrounded pocket may use a neck through one adjacent crown.
                    if grade<3 or len(crowns)>1 or radius>=height*.2:continue
                    tid=self.cids[crowns[0]];symbol=self.forest[tid]
                    if not zone.covers(Point(self.ctr[tid])):continue
                    if leg.distance(Point(self.ctr[tid]))<height*.63:continue
                    if symbol.intersects(LineString([leg.interpolate(height*2.6),path[1]])):continue
                    score+=leg.intersection(symbol).length*4
                    pinch=[tid]
                onGrass=self.lawn.covers(body)
                if inline and zone.covers(body):extra=0.
                elif onGrass:extra=3.8
                elif not self.land.intersects(body):extra=7
                else:extra=18.
                if not inline and zone.intersects(body):extra+=13
                extra+=len(self.axes.query(leg,predicate='intersects'))*3.5
                extra+=self.clipping(body,line)
                if best and score+extra>=best[0]:continue
                W=self.W(path)
                mark=dict(kind='lawn' if inline else 'cover',key=tag,old=gg,merged=[to3(p) for p in W],oldName=name,newName=amount)
                best=score+extra,dict(id=tag,plant=text if inline else name+' / '+amount,family=mark['kind'],pinch=pinch,leg=leg.length,radius=radius,tip=W[0].tolist(),body=body,line=line,windows=windows,grade=grade,mark=mark)
            if best:
                item=best[1]
                if inline and not opposite and self.clipping(item['body'],item['line'])>0:
                    other=self.ground(a,True)
                    if other and not other['pinch'] and self.clipping(other['body'],other['line'])==0:
                        for surface in self.node['areas']:
                            candidate=self.rows[surface['label']]
                            if surface['plant']!=name or len(candidate['gg'])!=5 or row['Layer']!=candidate['Layer']:continue
                            if candidate['height']!=row['height'] or abs(candidate['scale']-row['scale'])>1e-8:continue
                            vec=np.subtract(candidate['gg'][1],candidate['gg'][0])[:2]
                            proposed=np.subtract(other['mark']['merged'][2],other['mark']['merged'][1])[:2]
                            if vec@proposed>np.linalg.norm(vec)*np.linalg.norm(proposed)*(1-1e-10):
                                other['mark']['sourceKey']=surface['label']
                                return other
                return item
        self.note=dict(poles=len(fields),largest=max([r for r,p in fields],default=0),options=len(options))
        return None
    def reserve_exit(self,area):
        # A fully surrounded bed may have only one safe exit. Try it without
        # queued text, then repack just the tree group occupying that corridor.
        import copy
        clear=copy.copy(self)
        clear.used=[];clear.reserved=STRtree([])
        ideal=clear.ground(area)
        if not ideal:return None
        slots={int(i)//2 for shape in (ideal['body'],ideal['line'])
               for i in self.reserved.query(shape,predicate='dwithin',distance=.13)}
        if not slots or len(slots)>2:return None
        groups={g['text']:g for g in self.groups}
        if any(self.plans[i]['id'] not in groups for i in slots):return None
        trial=copy.copy(self)
        trial.used=[v for i,v in enumerate(self.used) if i//2 not in slots]
        trial.reserved=STRtree(trial.used)
        zone=trial.ground(area)
        if not zone:return None
        trial.used.extend([zone['body'],zone['line']])
        trial.reserved=STRtree(trial.used)
        updates=[]
        for idx in sorted(slots):
            item=trial.tree(groups[self.plans[idx]['id']])
            if item is None:return None
            if trial.clipping(item['body'],item['line'])>self.clipping(*self.used[idx*2:idx*2+2]):return None
            trial.used.extend([item['body'],item['line']])
            trial.reserved=STRtree(trial.used)
            updates.append((idx,item))
        for idx,item in updates:
            self.used[idx*2:idx*2+2]=[item['body'],item['line']]
            self.plans[idx]={k:v for k,v in item.items() if k not in ('body','line')}
            self.marks[idx]=item['mark']
        self.reserved=STRtree(self.used)
        zone['adjusted_neighbors']=[item['id'] for _,item in updates]
        return zone

    def solve(self):
        missing={}
        for g in sorted(self.groups,key=lambda g:-len(g['trees'])):
            ob=self.tree(g)
            if ob:self.add(ob)
            else:missing[g['text']]='tree'
        for area in sorted(self.node['areas'],key=lambda a:a['area']):
            ob=self.ground(area) or self.reserve_exit(area)
            if ob:self.add(ob)
            else:missing[area['label']]=self.note
        flips={q['id'] for q in self.plans if q['mark'].get('sourceKey')}
        if flips:
            check(not any(q['mark'].get('sourceKey') in flips for q in self.plans),'Circular shelf reference')
            self.plans.sort(key=lambda q:q['id'] not in flips)
        return dict(node=self.node['name'],items=self.plans,missing=missing,combined=self.combined) if self.combined else dict(node=self.node['name'],items=self.plans,missing=missing)
def solve(native,cfg):
    check(native['sha256']==cfg['sha256'],'source hash mismatch')
    result=[]
    for node in cfg['nodes']:
        sc=Scene(native,cfg,node)
        result.append(sc.solve())
    return result
