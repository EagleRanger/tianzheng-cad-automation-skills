"""Review only. Resolve an old planting conflict from its two owners, without editing a DWG."""
from collections import defaultdict
from pathlib import Path
import json
import math
import hashlib
import re
from shapely.geometry import Point, LineString, Polygon, box
from shapely.ops import unary_union
from visible_groundcover import visible_plan
from planting_inline import inline_shelf, inline_measure
from old_tree_repair import choose, grouped_edges, read_scene, scene_audit
from tree_count_links import one_path


def check(ok,msg):
    if not ok:raise ValueError(msg)


def read(p):
    return json.loads(Path(p).read_bytes())


def point_mode(settings, known):
    check(isinstance(settings,dict) and not set(settings)-known,'仅可指定本次交叉的地被对象')
    check(all(mode in ('fixed','same_area','exit_right','exit_left','visible_auto','visible_right','visible_left','visible_right_down','visible_left_down') for mode in settings.values()),'仅接受保护原状或按可见空地比选方向')
    return settings


def assess(root, context, settings=None):
    src=read(root/'source_scene.json')
    req=read(root/'request.json')
    native=read(root/'reopen/native.json')
    info=read(root/'result.json')
    external=context.read_bytes()
    physical=json.loads(external)
    check(physical['drawing_sha256']==src['drawing_sha256']==info['input']==req['sha256'],'绿化实物底稿版本不同')
    saved=read(root/'saved_scene.json')
    check(native['sha256']==saved['drawing_sha256']==info['sha256'],'非同版重开')
    inventory={x['id']:x['center']for x in physical['tree_inventory']}
    check(len(inventory)==len(physical['tree_inventory']) and set(inventory)==set(saved['trees']) and
          all(math.dist(t['center'],inventory[h])<=1e-5 for h,t in saved['trees'].items()),'实物树心与本版不符')
    rows={r['h']:r for r in native['rows']}
    scene,_=read_scene(saved,rows,read(root/'bindings.json'))
    check(all(t.get('crown') for t in scene['trees'].values()),'缺树冠依据')
    groups={g['id']:g for g in scene['groups']}
    issues=scene_audit(scene)
    areas={}
    for item in physical['planting_context']['areas']:
        poly=Polygon(item['surface'],item.get('holes',[]))
        check(poly.is_valid and poly.area>0 and item['id'] not in areas,'填充边界或编号异常')
        areas[item['id']]=(item['kind'],poly)
    roles=req.get('road_roles',{})
    check(roles and set(roles.values())<=set(('axis','edge','curb','barrier')),'缺少已绑定实物角色')
    check(set(req['barrier_layers'])<=set(roles),'已声明障碍未赋角色')
    edges=grouped_edges(rows,roles)
    reserved=[]; chosen={}
    trees=[g for g in groups.values() if g['family']=='tree']
    conflicts=defaultdict(list)
    for issue in issues['issues']:
        if issue['issue']!='chain_leader':continue
        owners=[groups[k] for k in (issue['owner'],issue['other'])]
        if sorted(o['family']for o in owners)!=['groundcover','tree']:continue
        a,b=sorted(owners,key=lambda g:g['family'])
        conflicts[b['id']].append(a['id'])
    grass=[]
    if isinstance(settings,dict) and 'grass' in settings:
        check(set(settings)<=set(('grass','directions')),'只接受草地清单及比选方向')
        grass=settings['grass']
        check(isinstance(grass,list) and len(grass)>0 and all(isinstance(k,str) for k in grass)
              and len(set(grass))==len(grass),'草地须逐项绑定唯一句柄')
        check(all(k in groups and groups[k]['family']=='groundcover' and len(rows[k]['gg'])==5 for k in grass),
              '草地只接受本版原生双行地被，同行成品不重复修改')
        settings=settings.get('directions',{})
    modes=point_mode({} if settings is None else settings,{k for v in conflicts.values()for k in v})
    notes=[]
    for g in trees:
        h=g['id']
        path=LineString(g['leader'])
        text=unary_union([Polygon(p) for p in g['body']])
        hit=[(k,s)for k,(role,s)in edges.items()if s.intersects(path)]
        witness=one_path(path,hit,{k:r for k,(r,_)in edges.items()}) if hit else None
        occupied=[i for i,(kind,z)in areas.items() if kind=='excluded' and text.intersection(z).area>1e-8]
        covered=[i for i,(kind,z)in areas.items() if kind in ('planting','pit') and z.covers(text)]
        state='inspect'
        if occupied:state='text_on_excluded_surface'
        elif not covered:state='verify_open_ground'
        elif witness:
            # Only classify an existing path. No permission to move onto a road.
            txt_h=rows[h]['tt'][0]['Height']
            checked={k for k,_ in hit}
            guard=[s for k,(_,s)in edges.items() if k not in checked]
            if all(s.distance(text)>txt_h*.40 for _,s in hit):
                try:
                    if choose(g,scene,guard,txt_h,scene['geometry_tolerance'])==(0.,0.):state='keep_road_crossing_candidate'
                except ValueError:pass
        partners=[]
        for k in conflicts[h]:
            item=groups[k]
            inter=LineString(g['chain']).intersection(LineString(item['leader']))
            point=Point(item['leader'][0])
            found=[(t,z) for t,(kind,z)in areas.items() if kind in ('planting','pit') and z.contains(point)]
            report=dict(leader=k,point=list(inter.coords[0]) if inter.geom_type=='Point'else None)
            words=''.join(t['s'] for t in rows[k]['tt']).replace(' ','')
            area_label=re.search(r'(\d+(?:\.\d+)?)\s*(?:㎡|[mM][2²])',words)
            if (len(found)==1 and area_label and abs(float(area_label.group(1))-found[0][1].area)
                    <=.5*10**(-len(area_label.group(1).partition('.')[2]))+1e-7):
                zid,zone=found[0]
                selected=modes.get(k,'visible_auto' if settings is None or k in grass else 'fixed')
                choice={'exit_right':'visible_right','exit_left':'visible_left','same_area':'visible_auto'}.get(selected,selected)
                if k not in chosen:
                    trial=None
                    if choice!='fixed' and len(rows[k]['gg'])==5 and all(abs(x['Rotation'])<1e-7 for x in rows[k]['tt']):
                        spec=inline_measure(rows[k]['tt']) if k in grass else None
                        trial=visible_plan(item,scene,areas,zid,edges,rows[k]['tt'][0]['Height'],choice,reserved,inline=spec)
                    chosen[k]=trial
                    if trial:
                        reserved.extend((LineString([trial[q]for q in ('tip','bend','end')]),box(*trial['body_bounds'])))
                trial=chosen[k]
                report.update(zone=zid,area=zone.area,mode=selected,initial_tip=item['leader'][0],initial_length=math.dist(*item['leader'][:2]),
                              trial_tip=trial['tip'] if trial else None,placement=trial)
                if choice!='fixed' and not trial:report['hold']='no_visible_local_placement'
            else:report['hold']='verify_surface'
            partners.append(report)
        if partners:state='review_groundcover_leader'
        notes.append(dict(tree=h,decision=state,groundcover=partners,road=witness,excluded=occupied,
                          planting=covered,crossed=[k for k,_ in hit]))
    inline=[]
    involved={k for group in conflicts.values() for k in group}
    for h in grass:
        spec=inline_measure(rows[h]['tt'])
        if h in involved:
            trial=chosen.get(h)
        else:
            trial=inline_shelf(groups[h],rows[h]['tt'],scene,reserved,[s for _,s in edges.values()])
            if trial:
                reserved.extend((LineString([trial[q]for q in ('tip','bend','end')]),box(*trial['body_bounds'])))
        inline.append(dict(leader=h,format=spec,placement=trial,hold=None if trial else 'review_before_writing'))
    return dict(advisory_only=True,grass_inline=inline,source=info['input'],drawing=info['sha256'],
                context_sha256=hashlib.sha256(external).hexdigest(),groups=notes)
