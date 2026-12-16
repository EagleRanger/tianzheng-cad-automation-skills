"""Repair an existing native chain and label together, retaining its measured anchor."""
import copy
import math
import re
import json
from pathlib import Path
from shapely.geometry import LineString, Polygon, box, Point
from shapely.strtree import STRtree
from tree_turns import scene_audit, turn_check
from fit_source_edges import dense


def require(value, reason):
    if not value:
        raise ValueError(reason)


def points(row):
    return [v['p'][:2] for v in row['v']]


def read_scene(scene, native, prior=None):
    """Bind each member, root, and chain to this native export. Reject ambiguous lookalikes."""
    result = copy.deepcopy(scene)
    tol = result['geometry_tolerance']
    require(0 < tol <= .001, '无效实测精度')
    by_start = {}
    for h,r in native.items():
        if not r.get('v') or r.get('Closed'):
            continue
        for p in (r['v'][0]['p'], r['v'][-1]['p']):
            by_start.setdefault((round(p[0]),round(p[1])),set()).add(h)
    def match(pts, reverse=False):
        x,y=map(round,pts[0])
        candidates=set().union(*(by_start.get((x+i,y+k),set()) for i in (-1,0,1) for k in (-1,0,1)))
        hits=[]
        for h in candidates:
            line=points(native[h])
            if len(line)!=len(pts):continue
            if any(all(math.dist(a,b[:2])<=tol for a,b in zip(path,pts))
                   for path in ([line,line[::-1]] if reverse else [line])):
                hits.append(h)
        require(len(hits)==1,'原生线未唯一定位 '+str(hits))
        return hits[0]
    for h,t in result['trees'].items():
        n=native[h];a,b,c,d=n['b'];x,y=t['center']
        require(n.get('rx')=='AcDbBlockReference' and a-tol<=x<=c+tol and b-tol<=y<=d+tol,'树心与块不符 '+h)
    bindings={}
    for obj in result['groups']:
        h=obj['id']
        note=native[h];texts=note['tt']
        require(texts and all(t.get('b') for t in texts),'文字缺实际范围 '+h)
        obj['body']=[list(box(*t['b']).exterior.coords) for t in texts]
        if obj['family']=='tree':
            require(note['rx']=='TDbText','树名对象类型变化 '+h)
            line=''.join(str(t['s']) for t in texts).replace(' ','')
            num=re.search(r'(\d+)株',line)
            require(num and int(num.group(1))==obj['quantity'],'文字株数与独立树组不一致 '+h)
            if prior is None:
                leader=match(obj['leader'])
                chain=match(obj['chain'],True) if len(obj['members'])>1 else None
            else:
                leader,chain=prior[h]
            bindings[h]=(leader,chain)
            obj['leader']=points(native[leader])
            if chain:obj['chain']=points(native[chain])
            obj['rotation']=texts[0]['Rotation']
        else:
            require(note['rx']=='TDbSymbMultiLeader' and len(note['gg']) in (4,5),'邻注类型待核 '+h)
            obj['leader']=[note['gg'][i][:2]for i in (2,0,1)]
    require(len({x[0] for x in bindings.values()})==len(bindings),'两组共用同一引线')
    return result,bindings


def shift(pts,delta):
    return [[p[0]+delta[0],p[1]+delta[1]] for p in pts]


def hard_geometry(native,layers):
    data=[]
    for r in native.values():
        if r['Layer'] not in layers or not r.get('v'):continue
        vertices=[[*v['p'][:2],v['b']] for v in r['v']]
        if r['Closed'] and math.dist(vertices[0][:2],vertices[-1][:2])>1e-8:vertices.append(vertices[0])
        unique=[]
        for vertex in vertices:
            if unique and math.dist(vertex[:2],unique[-1][:2])<1e-9:
                require(abs(unique[-1][2])<1e-9,'非零凸度零段待核')
                unique[-1]=vertex
            else:unique.append(vertex)
        if len(unique)>1:data.append(LineString(dense(unique,step=.25,sag=.002)))
    require(data and set(layers)<={r['Layer'] for r in native.values() if r.get('v')},'未找到指定障碍实边')
    return data


def conflicts(audit):
    return {(r['issue'],*sorted([r['owner'],r.get('other','')])) for r in audit['issues']+audit['crown_review']}


def choose(group,scene,roads,height,tol):
    """Search locally in the text axes. Body, shelf and bend move as one."""
    key=group['id'];anchor,knee,end=group['leader'];rot=group['rotation']
    co,si=math.cos(rot),math.sin(rot)
    sides=[]; crowns=[]
    for other in scene['groups']:
        if other['id']==key or not set(group['views']).intersection(other['views']): continue
        if len(other.get('chain',[]))>=2:sides.append(LineString(other['chain']))
        sides.append(LineString(other['leader']))
        sides.extend(Polygon(o)for o in other['body'])
    for ident,t in scene['trees'].items():
        if t.get('crown') and set(t['views']).intersection(group['views']):
            crowns.append((ident,Polygon(t['crown'])))
    fixed=STRtree(sides)
    barrier=STRtree(roads)
    crown=STRtree([p for h,p in crowns])
    own=LineString(group['chain']) if len(group['chain'])>1 else None
    dot=Point(anchor).buffer(tol*2)
    def hit(index,item,dist):
        return len(index.query(item,predicate='dwithin',distance=dist))>0
    def safe(delta):
        path=[anchor]+shift([knee,end],delta)
        t=turn_check(group['chain'],path,rot,tol,group.get('allowed_elbows'),group.get('angle_tolerance',1e-6))
        if t['errors'] or t['holds']:return False
        chain=LineString(path);shelf=LineString(path[1:])
        if not chain.is_simple or hit(barrier,chain,height*.40) or hit(fixed,chain,height*.12):return False
        if own is not None and not chain.intersection(own).difference(dot).is_empty:return False
        if hit(crown,shelf,height*.16):return False
        for idx in crown.query(chain,predicate="intersects"):
            if crowns[idx][0] not in group['members']:return False
        for raw in group['body']:
            text=Polygon(shift(raw,delta))
            if hit(barrier,text,height*.4) or any(hit(index,text,height*.15) for index in (fixed,crown)):return False
            if own is not None and text.intersects(own):return False
        return True
    def delta(u,v):return (u*co-v*si,u*si+v*co)
    # Preserve a healthy item exactly. Try the true vertical knee as well as nearby shifts.
    if safe((0.,0.)):return (0.,0.)
    snap=(anchor[0]-knee[0])*co+(anchor[1]-knee[1])*si
    step=height*.2
    choices={delta(i*step,k*step)for k in range(-20,21) for i in range(-20,21)}
    if abs(snap)<=4*height:choices.update(delta(snap,k*step)for k in range(-20,21))
    def rank(v):
        return (round(math.hypot(*v)+.12*math.dist(anchor,shift([knee],v)[0]),9),round(abs(v[0]),9),v)
    for v in sorted(choices,key=rank):
        if safe(v):return v
    raise ValueError('保持原锚与邻注时未找到安全位置 '+key)



def grouped_edges(native,fields):
    edges={}
    for h,row in native.items():
        if not row.get('v') or row['Layer']not in fields:continue
        pts=[]
        for v in row['v']:
            xy=v['p'][:2]
            if pts and xy==pts[-1][:2]:
                require(abs(pts[-1][2])<1e-9,'未核的闭边')
                pts.pop()
            pts.append(xy+[v['b']])
        if row['Closed'] and pts[0][:2]!=pts[-1][:2]:pts.append(pts[0])
        if len(pts)>1:edges[h]=(fields[row['Layer']],LineString(dense(pts,step=.2)))
    require(set(fields)<={r['Layer'] for r in native.values()if r.get('v')},'缺跨路实物图层')
    return edges

def rebind_groups(scene,marks):
    for m in marks:
        if 'merged' not in m:continue
        row=next(g for g in scene['groups'] if g['id']==m['text'])
        row.update(quantity=len(m['order']),members=m['order'],chain=m['merged'])
        scene['groups']=[g for g in scene['groups'] if g['id']!=m['retiredText']]
        scene['all_text_ids'].remove(m['retiredText'])
    return scene


def plan_trees(inp,native,scope):
    scene,bindings=read_scene(inp,native)
    before=scene_audit(scene)
    labels={r['id']:r for r in scene['groups'] if r['family']=='tree'}
    policy=Path(__file__).resolve().parents[2]/'cad-dimension-annotation/scripts/grid_runtime/policy.json'
    defaults=json.loads(policy.read_bytes())
    supplied=set(scope['barrier_layers'])
    automatic=set(defaults['axis']+defaults['edges']+defaults.get('platforms',[]))
    active={r['Layer']for r in native.values() if r.get('v')}
    roads=hard_geometry(native,supplied|(automatic & active))
    marks=[]
    from tree_count_links import join_path
    merges={m['keep']:m for m in scope.get('combine',[])}
    for h in scope['labels']:
        row=labels[h];leader,chain=bindings[h]
        require(leader not in scope['protect'] and h not in scope['protect'],'保护项不能改写 '+h)
        require(len(row['leader'])==3 and all(abs(v['b'])<1e-9 for v in native[leader]['v']),'仅支持原生三点直段引出 '+leader)
        require(len(row['body'])>0 and row['views'],'缺同窗证据 '+h)
        height=max(p['Height'] for p in native[h]['tt'])
        require(height>0 and math.isfinite(height),'无有效字高 '+h)
        mark=dict(kind='tree',key=leader,text=h,chain=chain,old=copy.deepcopy(row['leader']))
        if h in merges:
            rec=merges[h];drop=rec['remove'];other=labels[drop]
            require(set(row['views'])&set(other['views']),'两组需共同可读图幅或独立跨幅定位依据')
            line2,chain2=bindings[drop]
            require(chain and chain2 and not set([chain,chain2,drop,line2])&set(scope['protect']),'旧组需有独立串线并在范围内')
            path=join_path(scene,h,drop,{},rec['max_span'],rec['clearance'])
            def label(obj):
                p=native[obj['id']]['tt']
                word=''.join(v['s'] for v in p)
                return word[:-len(str(obj['quantity'])+'株')].strip()
            species=label(row)
            require(species and species==label(other),'品名不符')
            count=len(path['order'])
            require(len(str(count))==len(str(row['quantity'])),'数量位数改变，需重算承托宽度')
            mark.update(merged=path['points'],order=path['order'],crossing=path['road'],pair=path['pair'],
                        oldName=species+' '+str(row['quantity'])+'株',newName=species+' '+str(count)+'株',
                        retiredName=species+' '+str(other['quantity'])+'株',retiredText=drop,retiredLine=line2,retiredChain=chain2)
            rebind_groups(scene,[mark])
        tip,knee,end=row['leader']
        u=[math.cos(row['rotation']),math.sin(row['rotation'])]
        direction='right' if sum((y-x)*v for x,y,v in zip(knee,end,u))>0 else 'left'
        target=scope.get('sides',{}).get(h,'auto')
        candidates=[]
        for side in [direction,'right'if direction=='left'else 'left']:
            if target not in ('auto',side):continue
            test=copy.deepcopy(row)
            offset=[0.,0.]
            if side!=direction:
                # Flip the shelf about its bend. Move the text, never reflect it.
                offset=[a-b for a,b in zip(knee,end)]
                test['leader'][2]=[a+d for a,d in zip(knee,offset)]
                test['body']=[shift(p,offset) for p in row['body']]
            try:delta=choose(test,scene,roads,height,scene['geometry_tolerance'])
            except ValueError:continue
            score=math.hypot(*delta)+(.45*height if side!=direction else 0)
            candidates.append((score,side,delta,offset,test))
            if side==direction and score==0:break
        require(candidates,'本组当前两侧无安全位置 '+h)
        _,side,delta,offset,test=min(candidates,key=lambda a:a[0])
        if not mark.get('merged') and math.hypot(*delta)<1e-8 and not any(offset):continue
        row['leader']=[tip]+shift(test['leader'][1:],delta)
        row['body']=[shift(p,delta) for p in test['body']]
        mark.update(side=side,delta=list(delta),textShift=[v+w for v,w in zip(delta,offset)],shelfEnd=row['leader'][-1])
        marks.append(mark)
    after=scene_audit(scene)
    validate_diff(before,after,scope['labels'])
    return marks,bindings,before,after


def validate_diff(before,after,labels):
    require(not after['missing'],'缺全组证据')
    require(not(conflicts(after)-conflicts(before)),'引入了新碰撞或折角')
    for row in after['checks']:
        if row['id'] in labels:
            require(not(row['holds'] or row['errors']),'目标未通过角检 '+row['id'])
    for issue in after['issues']:
        require(not set(labels).intersection((issue['owner'],issue.get('other'))),'修后仍有目标碰撞 '+str(issue))
