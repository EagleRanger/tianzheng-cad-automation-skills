"""Convert verified tree continuity into a version-bound local update, never a second drawing."""
from pathlib import Path
import math,json,copy,hashlib,sys
from preflight_tree_groups import audit_batch,validate_tree_payload,audit_external

def digest(path):
    with Path(path).open("rb")as f:return hashlib.file_digest(f,"sha256").hexdigest()

def require(condition,message):
    if not condition:raise ValueError(message)

def project_group_updates(src,grouped):
    ctx=src['write_context']
    require(len(src['tree_inventory'])==len(set(x['id'] for x in src['tree_inventory'])),'重复实物')
    require(digest(ctx['drawing'])==src['drawing_sha256'],'源版本不同')
    for r in ctx['evidence']:
        require(digest(r['path'])==r['sha256'],'读回或定量依据变化')
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'cad-dimension-annotation/scripts/grid_runtime/deps'))
    from shapely.geometry import LineString,Point,box
    from shapely.affinity import scale
    inventory={x["id"]:x for x in src["tree_inventory"]}
    old={x["id"]:x for x in src['physical_fragments']}
    require(set(inventory)==set(ctx['inventory']) and len(ctx['inventory'])==len(inventory),'独立实物与分母不一致')
    allroots=[f[k]for f in old.values() for k in ('text','chain','lead') if f[k]]
    require(len(allroots)==len(set(allroots)) and not set(allroots).intersection(inventory),'旧标注重复归属或与真实树块混用')
    require(all(f['quantity']==len(f['member_ids']) for f in old.values()),'旧独立数量与现有成员不符')
    require(all(t['center_basis']in ('transformed_native_crown_center','native_symbol_center','validated_block_basepoint')for t in inventory.values()),'未核真实树心')
    bound={v['path'] for v in ctx["evidence"]}
    def document(key):
        name=ctx[key]
        require(name in bound,'证据没有绑定 '+key)
        return json.loads(Path(name).read_bytes())
    census=document('census_file')
    require(census['sha256']==src['drawing_sha256'],'当前图和物件盘点非同一版')
    current={r['h']:r for r in census['planting'] if r['rx']=='AcDbBlockReference' and r['Layer'] in ctx['tree_layers']}
    require(set(current)==set(inventory),'源树身份与当前树图块不一致')
    blocks={r['handle']:r['block'] for r in document("block_file")['entities'] if r.get("block")}
    centres=document('local_centres_file')['center']
    writes=[]
    for member in inventory.values():
        h=member["id"];block=blocks[h];t=block["Rotation"];x,y=block["position"][:2]
        u,v=centres[member['species']];u*=block['scale'][0];v*=block['scale'][1]
        point=[x+u*math.cos(t)-v*math.sin(t),y+u*math.sin(t)+v*math.cos(t)]
        require(math.dist(point,member["center"])<=ctx['geometry_tolerance'],'块变换树心与独立树心不同 '+h)
        x0,y0,x1,y1=current[h]['bounds']
        require(x0<=point[0]<=x1 and y0<=point[1]<=y1,'真心已离开本版图例 '+h)
        writes.append(dict(id=h,center=point,species=member['species'],spec=member.get('spec'),
                          position=block['position'],rotation=t,scale=block['scale']))
    objects={x['h']:x for x in document('object_file')['rows']}
    labels={x['h']:x for x in document('text_file')['rows']}
    for fragment in old.values():
        label=labels[fragment['text']]
        require(label['rx']=='TDbText' and label['props']['Text'].replace(' ','')==fragment['label'].replace(' ',''),'源标注不符')
        lead=objects[fragment['lead']]
        require(lead['type']=='PL' and lead['Layer']==label['Layer'],'引出根不属于原标注层')
        if fragment['chain']:
            line=objects[fragment['chain']]
            require(line['type']=='PL' and line['Layer']==label['Layer'],'串线根不属于原标注层')
            verts=[p['p'][:2] for p in line['vertices']]
        else:verts=[lead['vertices'][0]['p'][:2]]
        require(len(verts)==len(fragment['member_ids']) and all(
          math.dist(v,inventory[k]['center'])<=ctx['geometry_tolerance'] for v,k in zip(verts,fragment['member_ids'])),
          '串线归属不符 '+fragment['id'])
    proposals={tuple(row['fragments']):row for row in grouped['proposals']}
    require(bool(proposals),'没有可写目标')
    touched={i for fs in proposals for i in fs}
    require(sum(map(len,proposals))==len(touched),'一组被使用两次')
    ctxviews=ctx['views'];views={t['id']:dict(t,labels=[],expected_labels=[])for t in ctxviews}
    require(len(views)==len(ctxviews)>0,'缺有效实窗')
    cent={k:t['center'][:2]for k,t in inventory.items()}
    retained=[dict(fragments=[k],member_ids=row['member_ids'],text=row['text']) for k,row in old.items()if k not in touched]
    def path(m):
        return LineString([cent[k]for k in m])if len(m)>1 else Point(cent[m[0]])
    fixed_paths=[path(r['member_ids'])for r in retained]
    updated=[];plans=[];after=[];locked=[];guard_rows=[];expected=[];scope_ids=[];adjacent={}
    for rule in src.get('continuous_bands',[]):
        fs=rule['fragments'];key=tuple(fs)
        if key not in proposals:continue
        row=proposals[key];ids=row['member_ids'];chain=path(ids)
        require(chain.is_simple and all(not chain.intersects(z)for z in fixed_paths),'串线自交或穿过另一树组')
        fixed_paths.append(chain)
        members=[h for name in fs for h in old[name]['member_ids']]
        quantity=sum(old[name]['quantity']for name in fs)
        require(len(set(ids))==len(ids)==quantity and set(members)==set(ids),'原成员归属不守恒')
        require(len({(inventory[k]['species'],inventory[k]['spec'])for k in ids})==1,'品种或规格不同')
        keep_key=rule['keep'];require(keep_key in fs and old[keep_key]['chain'],'缺可沿用的串线母件')
        keep={k:old[keep_key][k]for k in ('text','lead','chain')}
        erase=[old[f][key]for f in fs if f!=keep_key for key in ('text','lead','chain')if old[f][key]]
        require(not set(erase).intersection(keep.values()),'保留根与替换根冲突')
        mother=rule['mother'];tol=ctx['geometry_tolerance']
        require(mother['sample']==keep['text'] and abs(mother['rotation'])<1e-8,'未核同型水平母样')
        tip,knee,end0=mother['external'];side=1 if end0[0]>knee[0]else -1
        require(abs(end0[1]-knee[1])<tol and min(math.dist(tip,cent[k]) for k in (ids[0],ids[-1]))<=tol,'原引线不能沿用，须重新选择端部')
        width=mother['measured_width'];pad=mother['shelf_margin'];inset=mother['inset']
        require(0<inset<pad and width>0 and mother['height']>0,'母样文字量测不完整')
        end=[knee[0]+side*(width+pad),knee[1]]
        external=[tip,knee,end];coords=[cent[k]for k in ids]
        test=audit_external(coords,external,tol,ctx['angle_tolerance_degrees'],ctx['allowed_elbow_degrees'])
        require(not test['errors'] and not test['holds'],'引出有锐角或未绑定端部')
        name=row['species']+' '+str(quantity)+'株'
        left=min(knee[0],end[0])+(inset if side<0 else pad-inset);bottom=knee[1]+mother['vertical_gap']
        rect=box(left,bottom,left+width,bottom+mother['height'])
        insert=[left+mother['insert_from_ink'][0],bottom+mother['insert_from_ink'][1]]
        for crown in ctx['crowns']:
            a,b,x,y=crown['bounds']
            if rect.distance(box(a,b,x,y))>tol:continue
            if rect.intersects(scale(Point((a+x)/2,(b+y)/2).buffer(1),xfact=(x-a)/2,yfact=(y-b)/2)):
                raise ValueError('文字侵入树冠 '+crown['h'])
        source=keep['text']
        require(rule['required_views'],'无目标图位')
        for vid in rule['required_views']:
            view=views[vid];s=view['scale'];origin=view['origin']
            def paper(v):return [(v[i]-origin[i])*s for i in (0,1)]
            def part(kind,vertices):return dict(kind=kind,points=[paper(q)for q in vertices],stroke=.18)
            corners=list(rect.exterior.coords)[:-1]
            if not all(abs(q[0])<=view['width']/2 and abs(q[1])<=view['height']/2 for q in map(paper,corners+external+coords)):
                raise ValueError('需核跨幅完整表达，不按视口拆组')
            display=dict(part('text',corners),roles=['name','quantity'],display_text=name)
            view['labels'].append(dict(id=source,family="tree",native_text=name,
                parts=[part('chain',coords),part('leader',external),display]))
            view['expected_labels'].append(source)
        for ov in ctx.get('other_views',[]):
            x,y=ov['origin'];w=ov['width']/2/ov['scale'];h=ov['height']/2/ov['scale'];win=box(x-w,y-h,x+w,y+h)
            if any(q.intersects(win) for q in (chain,LineString(external),rect)):adjacent.setdefault(ov['id'],[]).append(source)
        plans.append(dict(source=source,source_quantity=quantity,members_in_path=ids,world_centers=coords,
             path_vertices=coords,text=name,leader=dict(points=external,text_insert=insert,rotation=0.)))
        updated.append(dict(fragments=fs,members=ids,centers=coords,keep=keep,erase=erase,name=name,tip=tip,knee=knee,end=end))
        expected.append(dict(id=source,member_ids=members,species=row['species'],basis=rule['basis']))
        guard_rows.append(dict(id=source,members=[inventory[h]for h in ids],species=row['species'],quantity=quantity,chain=coords,external=external,label_text=name,text_insert=insert,text_rotation=0.,required_views=rule['required_views']))
        after.append(dict(fragments=fs,member_ids=ids,text=source,join=test))
        scope_ids+=ids
        locked.append(dict(keep=keep,erase=erase,original=mother['external'],layer=mother['layer'],height=mother['height']))
    actual=[h for r in retained+after for h in r['member_ids']]
    require(set(actual)==set(inventory)and len(actual)==len(inventory),'树心有重复或遗失')
    guard={k:ctx[k]for k in ('geometry_tolerance','angle_tolerance_degrees','allowed_elbow_degrees')}
    guard.update(phase="write",drawing_sha256=src['drawing_sha256'],tree_inventory=[inventory[k]for k in scope_ids],
                 tree_inventory_basis=src['tree_inventory_basis'],tree_groups=guard_rows,source_groups=expected,planting_views=list(views.values()))
    payload=dict(planting_scope='regroup',input_sha256=src['drawing_sha256'],guard_input=guard,plans=plans)
    audit=audit_batch(guard)
    if audit['status']!='READY':return dict(status='BLOCKED',audit=audit)
    receipt=validate_tree_payload(payload)
    require(set(receipt['write_ids'])==set(x['source']for x in plans),'存在未验写入项')
    return dict(status="READY",input_sha256=src['drawing_sha256'],groups_before=len(old),groups_after=len(after)+len(retained),
                tree_count=len(inventory),changed_members=len(scope_ids),updated=after,retained=retained,
                held=grouped['blocked'],separations=src.get('separations',[]),adjacent_views=adjacent,
                guard_receipt=receipt,guard_job=payload,protected=locked,
                native_job=dict(plans=updated,tree_inventory=writes),
                native_executed=False)
