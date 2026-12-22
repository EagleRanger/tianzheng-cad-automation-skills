"""Join a verified native survey to the approved register and existing object graph."""
from pathlib import Path
import collections, hashlib, json, math, re, sqlite3, sys
import paving_links as paving
import linked_annotation_audit as annotations
import physical_planting_check as physical
import numpy as np
import shapely as sh
from fit_source_edges import dense
from resolve_cad_method import sheet_candidates,sheet_documents,library_root
from cad_object_relations import object_change, graph_inputs, create_graph

def verify_file(path,fingerprint):
    if paving.digest(path)!=fingerprint.lower():raise ValueError("Stale input: "+str(path))

def family(row):
    if row.get("source_kind")=="standard":return "standard"
    candidates=sheet_candidates(row["title"])
    if len(candidates)==1:return candidates[0]
    if not candidates and row['title'].endswith('详图'):return "detail"
    raise ValueError("Resolve drawing family: "+row['title'])

def frame(camera):
    if (camera["PerspectiveOn"] or camera["NonRectClipOn"] or
        not np.allclose(camera['direction'],[0,0,1]) or camera['CustomScale']<=0):
        raise ValueError('Need actual clipping or projection')
    t=camera['TwistAngle'];c,s=math.cos(t),math.sin(t)
    mat=np.array([[c,-s],[s,c]])
    paper=np.asarray(camera['paper'][:2])
    target=np.asarray(camera['target'][:2])
    center=np.asarray(camera['center'])
    scale=camera['CustomScale']
    corners=np.array([[-1,-1],[1,-1],[1,1],[-1,1]])*[camera['Width']/2,camera['Height']/2]
    return sh.Polygon((corners/scale+center)@mat+target)

def ring_chain(ring):
    if ring['poly']:
        v=np.array([[*r['p'],r['bulge']] for r in ring['vertices']],float)
        if math.dist(v[0,:2],v[-1,:2])>1.e-7:v=np.vstack([v,v[0]])
        return v
    v=[];curves=ring['curves']
    for i,u in enumerate(curves):
        p=np.array(u['first']);q=np.array(u['last']);b=0.
        if math.dist(q,curves[(i+1)%len(curves)]['first'])>1.e-6:raise ValueError('open edge chain')
        if u['kind']=='CircularArc2d':
            a=p-u['center'];z=q-u['center'];sign=-1 if u['cw'] else 1
            ang=sign*((sign*math.atan2(a[0]*z[1]-a[1]*z[0],a@z))%(2*math.pi))
            if not 1.e-11<abs(ang)<2*math.pi-1.e-11:raise ValueError('unresolved full circle')
            b=math.tan(ang/4)
        elif u['kind']!='LineSegment2d':raise ValueError('noncircular hatch edge')
        v.append([*p,b])
    return np.array(v+[v[0]])

def model_shape(o):
    if o.get('normal') and not np.allclose(o['normal'],[0,0,1]):raise ValueError("non-horizontal normal")
    if o['type']=='PL':
        v=[[ *x['p'],x['bulge']] for x in o['vertices']]
        if o['Closed'] and v[0][:2]!=v[-1][:2]:v.append(v[0])
        v=[p for p,q in zip(v,v[1:]) if math.dist(p[:2],q[:2])>1e-8]+[v[-1]]
        if len(v)<2:raise ValueError("empty finite geometry")
        return sh.LineString(dense(np.array(v),1.,.0003))
    if o['type']=='HATCH':
        poly=sh.Polygon()
        for ring in o['rings']:
            v=ring_chain(ring)
            xy=dense(v,.25,.00005)
            xy[-1]=xy[0]
            part=sh.Polygon(xy)
            if not part.is_valid:raise ValueError("check native self-contact")
            poly=poly.symmetric_difference(part)
        return poly
    if o.get('bbox'):return sh.box(*o['bbox'][0][:2],*o['bbox'][1][:2])
    raise ValueError('unresolved native range')

def bind_reference(code,target,codes):
    # If a printed short ID is duplicated in different volumes it needs disambiguation.
    if not target:return []
    discipline=code.rsplit('-',2)[0];text=str(target).strip().upper()
    if text in codes:return [text]
    if text.isdecimal():
        from index_paper import label
        same=[k for k in codes if label(k,codes,code)==text]
        if len(same)==1:return same
    return [k for k in codes if k.startswith(discipline+'-') and k.endswith('-'+text)]

def norm(s):return re.sub(r'\s+','',str(s)).replace('（','(').replace('）',')')

def join(plan,root):
    for k in ('dwg','scan','survey'):verify_file(plan[k],plan[k+'_sha256'])
    native=paving.filedata(plan['survey']);paper=paving.filedata(plan['scan'])
    ver=plan['dwg_sha256'].lower()
    if paper['sha256'].lower()!=ver or native.get('sha256',plan.get('survey_dwg_sha256','')).lower()!=ver:
        raise ValueError('native survey and layout must bind to this DWG')
    if native.get("errors"):raise ValueError("native survey incomplete: "+str(collections.Counter(x['error'] for x in native['errors'])))
    if plan['model_units']!='m':raise ValueError('check model units')
    sheets=plan['sheets'];codes={q['code'] for q in sheets};guides,recipes=sheet_documents()
    if len(sheets)!=len(codes) or len({q['page']for q in sheets})!=len(sheets):raise ValueError("duplicate page or code")
    plots={x['code']:x['window'] for x in paper['plots']}
    if set(plots)!={q['code']for q in sheets if q.get('source_kind')!='standard'}:raise ValueError('plot register mismatch')
    layers={x['Name']:x for x in paper['layers']}
    vpmap={v['h']:v for v in native['vw']}
    visible={};warnings=[];skipped=[];relations=[];objects={};places={};areas={}
    def edge(a,b,role,info=None):
        relations.append((a,b,role,info or {}))
    def node(h,kind,label,key,pointer,attr=None):
        if h in objects:raise ValueError('duplicate object '+h)
        objects[h]=[kind,label,key,pointer,attr or {}]
    def warn(code,rule):warnings.append([code,rule])
    ms=native['rows']
    for i,o in enumerate(ms):
        k=o['h']
        node(k,o['type'],o['Layer'],'survey',f'/rows/{i}',dict(layer=o['Layer'],visible=o['Visible']))
        if o['type']=='HATCH':
            areas[k]=o['area']
            for parent in o['links']:edge(parent,k,'native_boundary')
        if o['type']=='PL':
            repeated=[i for i,(a,b) in enumerate(zip(o['vertices'],o['vertices'][1:]))if math.dist(a['p'],b['p'])<=1e-8]
            if repeated:warn(k,"复核零长段及原生引用 "+str(repeated))
        if not o['Visible']:continue
        try:visible[k]=model_shape(o)
        except (ValueError,IndexError,sh.errors.GEOSException) as ex:skipped.append([k,str(ex)])
    records={}
    for i,q in enumerate(sheets):
        code=q['code'];kind=family(q);obj='sheet/'+code
        node(obj,'sheet',code,'plan',f'/sheets/{i}',dict(family=kind,page=q['page']))
        guide=guides['families'][kind]
        record=dict(title=q['title'],family=kind,page=q['page'],expected=guide['content'],accept=guide['check'],
                    process=recipes['operations'][kind]['actions'],viewports=[],paper=[],references=[],model_counts={})
        records[code]=record
        if q.get('source_kind')=='standard':
            record['separate_source']=True
            continue
        l,b,r,t=plots[code]
        elems=[]
        for j,o in enumerate(paper['rows']):
            if o['layout']!=q['layout'] or not o.get('bounds') or not o['Visible']:continue
            x,y,X,Y=o['bounds']
            if not l<=(x+X)/2<=r or not b<=(y+Y)/2<=t:continue
            key=o['h'];a=o.get('camera')
            if a and (not a['Locked'] or a['Number']==1):continue
            node(key,o['rx'],o.get('text') or o.get('title') or o['layer'],'scan',f'/rows/{j}')
            elems.append(o);edge(key,obj,'printed_window');record['paper'].append(key)
            if o['rx']=='TDbSymbIndexPointer':
                targets=bind_reference(code,o['indexDrawing'],sorted(codes))
                record['references'].append(dict(handle=key,index=o['indexNo'],drawing=o['indexDrawing'],targets=targets))
                if len(targets)!=1:warn(code,'核目标卷号 '+key)
                else:
                    from index_paper import label
                    printed=label(targets[0],sorted(codes),code)
                    if printed.isdecimal() and str(o['indexDrawing'])!=printed:
                        warn(code,'同卷索引下栏应显示 '+printed+' '+key)
                    edge('sheet/'+targets[0],key,'indexed_by')
            if not a:continue
            if key not in vpmap:raise ValueError('unregistered viewport '+key)
            measured=vpmap[key]
            if any(not np.allclose(measured[f],a[g],rtol=0,atol=1.e-6)for f,g in
              [('paper','paper'),('model','center'),('target','target'),('TwistAngle','TwistAngle'),('Width','Width'),('Height','Height'),('CustomScale','CustomScale')]):
                raise ValueError('viewport has moved '+key)
            if set(a['frozen'])!=set(measured['frozen']):raise ValueError('viewport layers changed '+key)
            # Inactive layouts may report On=False. Project to a candidate and require plotted proof.
            frame_poly=frame(a)
            if key in places:raise ValueError('duplicate viewport '+key)
            places[key]=code
            record['viewports'].append(dict(handle=key,denominator=1000/a['CustomScale'],on_flag=a['On'],outline=list(frame_poly.exterior.coords)))
            frozen=set(a['frozen']);cnt=collections.Counter()
            for h,shape in visible.items():
                role,layer=objects[h][:2];cfg=layers.get(layer)
                if not cfg or layer in frozen or cfg['IsOff'] or cfg['IsFrozen'] or not cfg['IsPlottable']:continue
                if shape.intersects(frame_poly):
                    edge(h,key,'projection_candidate',dict(full_bounds=bool(frame_poly.covers(shape))))
                    cnt[role]+=1
            record['model_counts']=dict(collections.Counter(record['model_counts'])+cnt)
        texts=[norm(e['text'])for e in elems if e.get('text')]
        titles=[e for e in elems if e['rx']=='TDbDrawingName']
        record['paper_counts']=dict(collections.Counter(z['rx']for z in elems))
        if norm(code)not in texts or norm(q['title'])not in texts:warn(code,'核图签标题与图号')
        if len(titles)!=1 or norm(titles[0]['title'])!=norm(q['title']):warn(code,'核图名对象')
        if not record['viewports'] and kind not in ('table','notes','sheet_index'):warn(code,'核视口或纸空间直接绘制')
        if len(record['viewports'])==len(titles)==1:
            scale=norm(titles[0]['scaleText']).replace('：',':')
            if scale.startswith('1:') and scale[2:].isdigit() and abs(float(scale[2:])-record['viewports'][0]['denominator'])>.001:
                warn(code,'图名比例与实际视口不一致')
        if kind=='table' and not record['paper_counts'].get('AcDbTable'):warn(code,'核纸空间表格')
        if kind=='dimensions' and '网格'in q['title']and not any('网格'in t and '备注'in t for t in texts):warn(code,'核网格备注')
        if kind=='section' and not record['model_counts'].get('TDbDimension2'):warn(code,'核断面原生总尺与分段尺')
        if kind=='division' and not record['references']:warn(code,'核分幅导航')
    if places.keys()!=vpmap.keys():raise ValueError('viewport assignment incomplete')
    for code,rec in records.items():
        if rec['family']=='section':
            inbound=[x for x in relations if x[0]=='sheet/'+code and x[2]=='indexed_by']
            if not inbound:warn(code,'核平面剖切索引')
    series=check_model_series(plan,records,paper,ms,visible,relations)
    import viewport_materials
    series['display']=viewport_materials.audit_visible(plan,records,paper,ms,visible)
    if series['display']['issues']:warn('paving_display','按图种核实际铺装可见性 /model_series/display')
    if series['divergent_layers']:
        warn('model_series','同图种逐窗限制模型标注，核 /model_series/divergent_layers')
    approved=approved_changes(plan,native,records,relations)
    if approved and approved['issues']:warn('approved_changes','已确认实物版本或退项不符，核 /approved_changes/issues')
    if plan.get('approved_changes',{}).get('elevations') and not plan.get('annotation_check'):
        warn('approved_changes','缺标高原生锚点与印迹')
    return dict(drawing_sha256=ver,pages=records,warnings=warnings,unresolved_shapes=skipped,
                model_series=series,approved_changes=approved,
                scope='投影供核查，未据此签结。标准图另核，已印内容及构造需核同版。'),objects,relations,areas

def pattern_pitch(line):
    # CAD already stores this vector in drawing units. Scaling it again double converts the pattern.
    dx,dy=line['offset'];angle=line['a']
    n=abs(dy*math.cos(angle)-dx*math.sin(angle))
    if not math.isfinite(n) or n<=0:raise ValueError('invalid hatch line offset')
    return n

def hatch_review(cfg,src,data,objects,edges):
    index={o['handle']:o for o in src.get('hatches',[])}
    checks=[]
    for group in cfg.get('matched_hatches',[]):
        base=index[group['reference']]
        for k in group['members']:
            current=index[k]
            if current['layer']!=base['layer'] or current['pat']!=base['pat'] or len(current['lines'])!=len(base['lines']) or not current['lines']:
                data['warnings'].append([k,'图案或母样角色不符']);continue
            for i,(p,q)in enumerate(zip(current['lines'],base['lines'])):
                pitch=pattern_pitch(p);ref=pattern_pitch(q)
                checks.append(dict(source=base['handle'],handle=k,line=i,pitch=pitch,reference_pitch=ref))
                objects[k][-1].setdefault('pattern_pitch',[]).append(pitch)
                if not math.isclose(pitch,ref,rel_tol=1.e-6,abs_tol=1.e-8):data['warnings'].append([k,'实际图案线距不符'])
                if abs(math.sin(p['a']-q['a']))>1.e-7:data['warnings'].append([k,'图案线向不符'])
            if k!=base['handle']:edges.append((base['handle'],k,'pattern_reference',{}))
    data['pattern_review']=checks

def legend(plan,data,objects,edges,areas):
    cfg=plan['planting']
    verify_file(cfg['path'],cfg['sha'])
    src=paving.filedata(cfg['path'])
    if src['sha'].lower()!=data['drawing_sha256']:raise ValueError("tree blocks do not belong to the saved drawing")
    hatch_review(cfg,src,data,objects,edges)
    groups=cfg['groups'];book=cfg['tables']
    outlines={k:sh.Polygon(data['pages'][code]['viewports'][0]['outline'])for k,code in groups.items()}
    for i,poly in outlines.items():
        if any(v!=i and poly.intersection(p).area>1.e-6 for v,p in outlines.items()):
            raise ValueError('overlapping quantity scopes require explicit object membership')
    totals={k:collections.defaultdict(float)for k in groups}
    trees=collections.defaultdict(list);warnings=data['warnings']
    def add(h,point,name,value):
        tags=[k for k,poly in outlines.items()if poly.covers(point)]
        if len(tags)!=1 or not name:
            warnings.append([h,'核树种或地被分区归属']);return
        k=tags[0];totals[k][name]+=value;trees[(k,name)].append(h)
        edges.append((h,'sheet/'+groups[k],'located_in',{}))
    observed_blocks={o['h'] for o in src['blocks']}
    if len(observed_blocks)!=len(src['blocks']):raise ValueError('duplicate tree block')
    paper=paving.filedata(plan['scan'])
    expected_blocks={o['h']for o in paper.get('planting',[]) if o['rx']=='AcDbBlockReference' and o['Layer'] in cfg.get('tree_layers',[])}
    for h in sorted(observed_blocks ^ expected_blocks) if cfg.get('tree_layers') else []:warnings.append([h,'图例成员与原生清单不符'])
    for i,o in enumerate(src['blocks']):
        h=o['h']
        if h in objects:raise ValueError('duplicate member '+h)
        name=cfg['species'].get(o['block'])
        objects[h]=['INSERT',o['block'],'plant',f'/blocks/{i}',dict(block=o['block'],species=name,x=o['x'],y=o['y'])]
        add(h,sh.Point(o['x'],o['y']),name,1)
    raw=paving.filedata(plan['survey'])
    for o in raw['rows']:
        if o['type']!='HATCH' or o['Layer'] not in cfg['land_layers'] or not o['Visible']:continue
        # Pattern alone is insufficient. Several species can use the same pattern.
        name=cfg['land_layers'][o['Layer']].get(o['PatternName'])
        try:point=model_shape(o).representative_point()
        except ValueError:
            warnings.append([o['h'],'需实核分区']);continue
        add(o['h'],point,name,o['area'])
    covered=set();observed=[]
    for h in sorted(set(book)-{o['h']for o in src['tables']}):warnings.append([h,'表格原生读回缺失'])
    for t in src['tables']:
        h=t['h']
        if h not in book or h not in objects:
            warnings.append([h,'核表归属']);continue
        for row in t['rows'][2:]:
            if len(row)<7 or not row[0].isdigit():continue
            name=row[1];aggregate=0
            for col,k in enumerate(book[h],6):
                expected=totals[k].get(name,0);aggregate+=expected
                written=float(row[col].strip().replace('—','0').replace('–','0')or '0')
                if abs(written-expected)>.005001:warnings.append([h,'核表值 '+k+' '+name])
                if (k,name)in covered:warnings.append([h,'重复表项 '+k+' '+name])
                covered.add((k,name))
                observed.append(dict(table=h,group=k,name=name,expected=round(expected,6),cell=written))
                for member in trees[k,name]:edges.append((member,h,'tabulated',{'item':name,'group':k}))
            if len(book[h])>1 and abs(float(row[6+len(book[h])])-aggregate)>.005001:
                warnings.append([h,'核未舍入合计 '+name])
    for k,name in trees:
        if (k,name)not in covered:warnings.append([k,'缺表项 '+name])
    data['legend']=dict(trees=len(src['blocks']),block_names=dict(collections.Counter(t['block'] for t in src['blocks'])),rows=observed)

def build_graph(root,plan,job,data,objects,links,areas,target):
    from contextlib import closing
    if target.exists():raise FileExistsError(target)
    files={'survey':Path(plan['survey']),'scan':Path(plan['scan']),'plan':job}
    if plan.get('_scope_path'):files['scope']=Path(plan['_scope_path'])
    if plan.get('planting'):files['plant']=Path(plan['planting']['path'])
    if plan.get('cross_sections'):files['stations']=Path(plan['cross_sections']['path'])
    auth={k:paving.digest(p)for k,p in files.items()}
    rev=data['drawing_sha256'];proj=plan['project_id'];dbid=proj+'-'+rev
    with closing(sqlite3.connect(target))as db,db:
        create_graph(db,root)
        db.execute('insert into projects values(?,?,?)',(proj,proj,'read-only stage comparison'))
        for k,path in files.items():db.execute('insert into sources values(?,?,?,?,?,?)',(auth[k],str(path),auth[k],'json',k,'print and engineering judgement separate'))
        db.execute('insert into revisions values(?,?,?,?,?,?,?,?)',(dbid,proj,plan['dwg'],str(Path(plan['dwg']).resolve()),'saved_native',rev,1,auth['survey']))
        for k,(typ,label,src,ptr,attr)in objects.items():
            oid=None
            if typ in ('HATCH','PL','INSERT'):
                oid=dbid+'/'+k
                db.execute('insert into engineering_objects values(?,?,?,?,?,?,?)',(oid,proj,typ,'revision_local',0,auth[src],json.dumps(attr,ensure_ascii=False)))
            db.execute('insert into nodes values(?,?,?,?,?,?,?,?,?,?)',(dbid+k,proj,dbid,typ,None if typ in ('sheet','finite_native_curve_span','wcs_vertex') else k,label,oid,auth[src],ptr,json.dumps(attr,ensure_ascii=False)))
            if k in areas:
                db.execute('insert into quantities values(?,?,?,?,?,?,?,?,?,?)',(dbid+k,dbid+k,'native_area',areas[k],'m2','reported',0,auth[src],ptr,'核对用途后计量'))
        for i,(a,b,verb,attr)in enumerate(links):
            if a not in objects or b not in objects:raise ValueError('unread dependency '+a+' '+b)
            if verb=='tabulated':attr={**attr,'review_upstream_on':['table_value']}
            evi=objects[b] if verb=='native_boundary'else objects[a]
            impacts=['reference','style']if verb=='indexed_by' else (['style'] if verb=='pattern_reference' else ['geometry','style','reference','camera'])
            db.execute('insert into edges values(?,?,?,?,?,?,?,?,?)',(dbid+'#'+str(i),dbid+a,dbid+b,verb,
                       'candidate' if verb.endswith('_candidate') or verb in ('control_at_axis','leader_in_region') else 'source_bound',json.dumps(impacts),auth[evi[2]],evi[3],json.dumps(attr,ensure_ascii=False)))
        db.execute('create index if not exists linked_from on edges(source_node)')
        db.execute('create index if not exists linked_to on edges(target_node)')
        if db.execute('pragma foreign_key_check').fetchall():raise ValueError('invalid graph')
        data['graph']={'path':str(target),'version':rev,'nodes':len(objects),'types':dict(collections.Counter(x[2]for x in links)),
                       'engineering_objects':db.execute('select count(*) from engineering_objects').fetchone()[0]}

def numbering(code,rec,labels):
    if rec['family']=='division':
        n=len(rec.get('coverage',[]))
        return n>0 and sorted(labels)==sorted('(%d/%d)'%(i,n)for i in range(1,n+1))
    return True

def check_model_series(plan,records,paper,rows,shapes,links):
    """Inspect the model before per-viewport layer rejection. Paper objects stay local."""
    groups=collections.defaultdict(list)
    by_view={r['h']:set(r['camera']['frozen']) for r in paper['rows'] if r.get('camera')}
    for code,row in records.items():
        if row.get('separate_source'):continue
        name=norm(row['title'])
        suffix=re.search(r'\(\d+/\d+\)$',name)
        series=plan.get('model_series',{}).get(code)
        if not series:
            if not suffix:continue
            series=code.rsplit('-',1)[0]+'/'+name[:suffix.start()]
        for v in row['viewports']:
            groups[row['family'],series].append((code,v['handle'],sh.Polygon(v['outline'])))
    enabled={o['Name'] for o in paper['layers'] if not o['IsFrozen'] and not o['IsOff'] and o['IsPlottable']}
    types={o['h']:o['type'] for o in rows}
    items=collections.defaultdict(list)
    for o in rows:
        if not o['Visible'] or o['Layer'] not in enabled:continue
        if (o['type'] in annotations.ROLES or o['type'].startswith('TDbSymb') or
                o['type'] in {'AcDbText','AcDbMText','AcDbMLeader','AcDbLeader'} or
                o['type'].endswith('Dimension') or o['Layer'] in plan.get('annotation_layers',[])):
            items[o['Layer']].append(o['h'])
    cases=[];coverage=[];expected=collections.defaultdict(list)
    for (family,key),views in groups.items():
        if len(views)<2:continue
        coverage.append(dict(series=key,family=family,views=[v for c,v,w in views]))
        for layer,handles in items.items():
            active=[v for c,v,w in views if layer not in by_view[v]]
            declared=layer in plan.get('required_annotation_layers',{}).get(family,[])
            excluded=set(plan.get('omitted_by_family',{}).get(family,[]))
            if excluded and all(types[h] in excluded for h in handles):
                if declared:raise ValueError('同一图种要求显隐矛盾 '+layer)
                if active and len(active)<len(views):
                    cases.extend(dict(series=key,family=family,code=c,viewport=v,layer=layer,
                        handles=[],peers=[],action='exclude_from_family') for c,v,w in views if v in active)
                continue
            if not active and not declared:continue
            for c,v,w in views:
                hidden=layer in by_view[v]
                hits=[h for h in handles if h in shapes and w.intersects(shapes[h])]
                for h in hits:
                    expected[h].append(c)
                    if hidden:links.append((h,v,'missing_in_series',dict(layer=layer)))
                if hidden:
                    cases.append(dict(series=key,family=family,code=c,viewport=v,layer=layer,
                                      handles=hits,peers=active))
    return dict(groups=coverage,divergent_layers=cases,hidden_pairs=sum(len(c['handles']) for c in cases),
                hidden_objects=len({k for c in cases for k in c['handles']}),expected=dict(expected))

def approved_changes(plan,native,records,links):
    """Require the accepted parts across branches. A well dimensioned stale base still fails."""
    cfg=plan.get('approved_changes')
    if not cfg:return None
    rows={o['h']:o for o in native['rows']}
    drawn=collections.defaultdict(set)
    for h,v,r,_ in links:
        if r=='projection_candidate':drawn[h].add(v)
    alerts=[]
    for k,ref in cfg.get('polylines',{}).items():
        o=rows.get(k,{})
        if o.get('type')!='PL' or not o.get('Visible') or o.get('Closed')!=ref['closed'] or o.get('Layer')!=ref['layer']:
            alerts.append([k,'missing_or_changed_role']);continue
        v=o['vertices'];w=ref['xyb']
        if len(w)<2 or len(w)!=len(v) or any(math.dist(a['p'][:2],b[:2])>1.e-5 or
            abs(a['bulge']-b[2])>1.e-9 for a,b in zip(v,w)):
            alerts.append([k,'approved_path_mismatch'])
    for k,ref in cfg.get('fills',{}).items():
        o=rows.get(k,{})
        if (o.get('type')!='HATCH' or not o.get('Visible') or o.get('PatternName')!=ref['pattern'] or
                o.get('Layer')!=ref['layer'] or abs(o['area']-ref['area'])>1.e-5):
            alerts.append([k,'approved_fill_mismatch'])
    for k in cfg.get('omit',[]):
        if drawn[k]:alerts.append([k,'retired_object_displayed',sorted(drawn[k])])
    return dict(source=cfg['source'],issues=alerts)

def series_keys(pages):
    # Numbering is resolved by registered order, never by the final digit of a file name.
    groups=collections.defaultdict(list)
    for code,row in pages.items():
        name=norm(row['title'])
        m=re.fullmatch(r'(.*)\((\d+)/(\d+)\)',name)
        if m:groups[(code.rsplit('-',1)[0],m[1])].append((row['page'],code,int(m[2]),int(m[3])))
    alerts=[]
    for (_,name),seq in groups.items():
        for i,(page,code,current,total)in enumerate(sorted(seq),1):
            if current!=i or total!=len(seq):alerts.append([code,'分幅次序与目录不一致'])
    return alerts

def check_layout(plan,paper,data,objects,links):
    from cad_sheet_template import render_sheet
    pages=data['pages'];warn=data['warnings'];qrows={o['code']:o for o in plan['sheets']}
    paper_by={e['h']:e for e in paper['rows']}
    warn.extend(series_keys(pages))
    for code,record in pages.items():
        row=qrows[code];family=record['family']
        # Generate proposed fields only from the register. Never use the current stamp as the reference.
        card=render_sheet(dict(id=code,family=family,title=row['title'],code=code))
        record['proposed_fields']=card['fields']
        record['proposed_fields']['page']=record['page']
        if record.get('separate_source'):continue
        ents=[paper_by[k] for k in record['paper']]
        v=record['viewports'];refs=record['references']
        if len(v)==1:record['proposed_fields']['actual_scale']=round(v[0]['denominator'],6)
        if len(set((a['index'],a['drawing']) for a in refs))!=len(refs) and family=='division':
            warn.append([code,'重复分幅索引'])
        if family in ('overview','vertical','plant','division'):
            # Model tag presence is a candidate, confirmed visually by the reviewer.
            diag=[k for k,v0,verb,x in links if verb=='projection_candidate' and v0 in {vw['handle'] for vw in v}
                  and objects[k][0] in plan.get('omitted_by_family',{}).get(family,[])]
            if diag:warn.append([code,'复核不属本图的可见对象 '+','.join(diag)])
        if family=='section':
            if not record['model_counts'].get('TDbSymbElevation'):warn.append([code,'复核断面标高'])
        if family=='dimensions':
            if not any(record['model_counts'].get(z) for z in ('TDbDimension2','AcDb3PointAngularDimension','AcDbAlignedDimension')):
                warn.append([code,'核连续尺'])
        if family=='vertical' and not record['model_counts'].get('TDbSymbElevation'):
            record['limited_role_check']='核现状段、控制角色及搭接幅，不自动新增标高'
        if family=='division' and len(v)==1 and row.get('coverage'):
            a=paper_by[v[0]['handle']]['camera']
            candidates=[t for t in ents if t['rx']=='AcDbPolyline'and t['layer']==row['coverage']['layer']]
            expected=row['coverage']['codes']
            actual=[u for r in refs for u in r['targets']]
            if sorted(expected)!=sorted(actual):warn.append([code,'应出分幅与实有索引不一致'])
            record['coverage']=[]
            for tgt in expected:
                other=pages[tgt]['viewports']
                if len(other)!=1 or not candidates:warn.append([code,'未匹配覆盖框 '+tgt]);continue
                xy=np.array(other[0]['outline']);t=a['TwistAngle'];c,s=math.cos(t),math.sin(t)
                pp=((xy-a['target'][:2])@np.array([[c,s],[-s,c]])-a['center'])*a['CustomScale']+a['paper'][:2]
                box=np.r_[pp.min(axis=0),pp.max(axis=0)]
                err,i=min((float(np.max(abs(o['bounds']-box))),j)for j,o in enumerate(candidates))
                match=candidates.pop(i)
                record['coverage'].append(dict(target=tgt,source=other[0]['handle'],frame=match['h'],expected=box.tolist(),max_mm=err))
                if err>row['coverage']['tolerance_mm']:warn.append([code,'分幅框错位 '+tgt])
                links.append((other[0]['handle'],match['h'],'coverage_frame',dict(error_mm=err)))
            if candidates:warn.append([code,'未核销分幅框'])
            if row['coverage'].get('ordinal_labels'):
                labels=[norm(o['text']) for o in ents if re.fullmatch(r'\(\d+/\d+\)',norm(o.get('text')))]
                if not numbering(code,record,labels):warn.append([code,'分幅序号缺漏或重复'])
        for ref in refs:
            if len(ref['targets'])!=1:continue
            target=ref['targets'][0];dest=pages[target]
            if dest['family']=='section':
                # A mixed target can also hold ordinary construction details.
                kept=data.get('protected_detail_indexes',{}).get(ref['handle'])
                if kept:
                    if str(ref['index'])!=kept['number'] or not target.endswith(kept['page']):
                        warn.append([code,'原构造详图号或目标页改变 '+ref['handle']])
                    continue
                detail=plan.get('section_details',{}).get(ref['handle'])
                if detail:
                    # Sheet references are detail numbers. Section marks belong to the cut.
                    if (detail['target']!=target or str(detail['number'])!=str(ref['index']) or
                            str(detail['number'])==str(detail['tag']) or
                            not detail['caption'].startswith(str(detail['tag'])+'-'+str(detail['tag']))):
                        warn.append([code,'独立剖号或承接详图不匹配 '+ref['handle']])
                    else:
                        links.append((ref['handle'],'sheet/'+target,'section_source',dict(index=ref['index'],tag=detail['tag'])))
                    if not plan.get('section_index_review'):
                        warn.append([code,'待核同版双端剖号与详图实物 '+ref['handle']])
                    continue
                cuts=[u for u in ents if u['rx']=='TDbSymbSection']
                if not cuts or str(ref['index']) not in ('-','—','－','–'):
                    warn.append([code,'剖切端或独立详图号未绑定 '+target])
                if len(cuts)==1:links.append((cuts[0]['h'],'sheet/'+target,'section_source',dict(index=ref['index'])))
            if dest['family']=='standard' and target in plan.get('detail_numbers',{}):
                if ref['index'] not in plan['detail_numbers'][target]:warn.append([code,'无此标准图大样 '+ref['handle']])
        for f in ('title','code'):
            if f not in record['proposed_fields']:warn.append([code,'生成字段缺失 '+f])
    return data

def verify_details(plan,data):
    std=plan.get('standards')
    if not std:return
    verify_file(std['dwg'],std['sha256'])
    verify_file(std['scan'],std['scan_sha256'])
    raw=paving.filedata(std['scan'])
    if raw['sha256'].lower()!=std['sha256'].lower():raise ValueError('wrong standard drawing revision')
    slots={r['code']:r['window']for r in raw['plots']}
    for code,r in data['pages'].items():
        if not r.get('separate_source'):continue
        l,b,x,y=slots[code]
        visible=[]
        for o in raw['rows']:
            if o['layout']!=std['layout'] or not o.get('bounds')or not o['Visible']:continue
            a,c,d,e=o['bounds']
            if l<=(a+d)/2<=x and b<=(c+e)/2<=y:visible.append(o)
        actual=[norm(o['text']) for o in visible if o.get('text')]
        if norm(code)not in actual or norm(r['title'])not in actual:data['warnings'].append([code,'标准图图签或图号不符'])
        vps=[dict(handle=o['h'],plot_factor=o['camera']['CustomScale'])for o in visible if o.get('camera') and o['camera']['Number']!=1 and o['camera']['Locked']]
        if len(vps)!=len(plan['detail_numbers'][code]):data['warnings'].append([code,'核大样序号与实际图位'])
        r['standard_viewports']=vps
        r['source_sha']=std['sha256']
        r['registered_numbers']=plan['detail_numbers'][code]

def recheck_curbs(plan,data,objects,edges):
    if not plan.get('boundary_bindings'):return
    by={o['h']:o for o in paving.filedata(plan['survey'])['rows']}
    for h,config in plan['boundary_bindings'].items():
        try:
            ring=by[h]['rings']
            if len(ring)!=1 or by[h]['Associative']:raise ValueError('need native support')
            curves={}
            for role,handle in config['links']:
                o=by[handle]
                v=np.array([[*p['p'],p['bulge']] for p in o['vertices']])
                if o['Closed'] and math.dist(v[0,:2],v[-1,:2])>1.e-7:v=np.vstack([v,v[0]])
                curves[handle]=v
            snapped,loop=paving.reconnect(config['links'],curves,config['max_change_m'])
            coverage=paving.compare_fill(loop,ring_chain(ring[0]))
            if not coverage['equal']or any(not paving.equal(snapped[k],v)for k,v in curves.items()):
                data['warnings'].append([h,'实边或填充未随动'])
            data.setdefault('curb_matches',{})[h]=coverage
            for role,handle in config['links']:
                edges.append((handle,h,'bounds_pavement',dict(role=role,match=coverage['equal'])))
        except (KeyError,ValueError)as exc:
            data['warnings'].append([h,'共边需核实 '+str(exc)])

def connect_model_controls(plan,data,links,objs):
    """Derive relations from current, signed objects; proximity never authorizes an edit."""
    report=data.get('annotations')
    if not report:return
    cfg=plan['annotation_check']
    sources={q['h']:q for q in paving.filedata(plan['survey'])['rows']}
    roots={q['h']:q for q in paving.filedata(cfg['anchors'])['rows'] if q['model'] and annotations.visible(q)}
    bykey={};spans=[];names=[];segments=collections.defaultdict(list)
    for rec in report['source']['forward']:
        axis,i=rec['segment'].split(':');i=int(i)
        segkey='span/'+rec['segment']
        bykey[axis,i]=segkey
        o=sources[axis];v=o['vertices'];j=(i+1)%len(v)
        src,ptr=objs[axis][2:4]
        curve=sh.LineString(dense([[*v[u]['p'][:2],v[u]['bulge']]for u in (i,j)],.25,.00005))
        names.append(segkey);spans.append(curve);segments[axis].append((segkey,curve))
        objs[segkey]=['finite_native_curve_span',rec['segment'],src,ptr+'/vertices/'+str(i),dict(source_handle=axis,index=i)]
        links.append((axis,segkey,'defines_span',dict(review_upstream_on=['annotation_text'])))
        for idx in (i,j):
            vertex=f'vertex/{axis}:{idx}'
            if vertex not in objs:
                objs[vertex]=['wcs_vertex',axis+':'+str(idx),src,ptr+'/vertices/'+str(idx),dict(source_handle=axis,index=idx)]
                links.append((axis,vertex,'defines_world_control_vertex',{}))
            links.append((vertex,segkey,'terminates_span',{}))
        for field in ('measure','radius'):
            for h in rec[field]:
                links.append((segkey,h,'controls_'+field,dict(segment=i,review_upstream_on=['annotation_text'])))
    paths=sorted(segments)
    def spatial(keys):
        return sh.STRtree([model_shape(sources[h]) for h in keys])
    curves=sh.STRtree(spans)
    for h,o in roots.items():
        if o['rx'] not in (annotations.COORD,'TDbSymbElevation'):continue
        tip=sh.Point(o['grips'][0][:2])
        for ix in curves.query(tip,predicate='dwithin',distance=.0002):
            links.append((names[ix],h,'control_at_axis',dict(tip=list(tip.coords[0]),review_upstream_on=['annotation_text'])))
    areas=sorted(k for k,x in sources.items() if x.get('Visible') and x['type']=='HATCH')
    footprints=spatial(areas)
    for h,o in roots.items():
        if o['rx']!='TDbSymbMultiLeader':continue
        for p in o['parts']:
            if p['type']!='poly' or not p['Closed'] or len(p['vertices'])!=2:continue
            end=sh.Point(np.mean([v['p'][:2]for v in p['vertices']],axis=0))
            hits=footprints.query(end,predicate='within')
            if len(hits)==1:
                links.append((areas[hits[0]],h,'leader_in_region',dict(tip=list(end.coords[0]),review_upstream_on=['annotation_text'])))
    branch={}
    if plan.get('_station_proof'):
        import branch_station_binding
        raw,branch=branch_station_binding.validate(plan,plan['_station_proof'],sources,paths,roots)
        data['warnings'].append(['branch_station_check',branch['remaining']])
    elif plan.get('cross_sections'):
        controls=plan['cross_sections']
        verify_file(controls['path'],controls['sha256'])
        raw=paving.filedata(controls['path'])
    elif plan.get('road_binding'):
        from finite_edge_sections import rebuild
        binding=plan['road_binding']
        absent=sorted(set(binding['redlines'])-sources.keys())
        unmapped=sorted(set(paths)^set(binding['widths_m']))
        if plan.get('_subset_of_scope') and (absent or unmapped):
            # Keep the measured local spans and annotation links. An ancestor handle
            # cannot identify a station in a re-created branch.
            data['station_check']=dict(status='REQUIRES_BRANCH_BINDINGS',missing_redlines=absent,
                unmatched_axes=unmapped,count=None,missing_sides=None)
            data['warnings'].append(['road_binding','分稿须重绑红线与宽度角色，法向测站未核，不得签结'])
            return
        if absent:raise ValueError('范围线未绑定本稿 '+','.join(absent))
        raw=rebuild(plan,sources,paths,roots)
    else:return
    if raw['drawing_sha256']!=plan['dwg_sha256']:raise ValueError('法向测站不同版')
    edges=collections.defaultdict(set);boundary=collections.defaultdict(list)
    used=set()
    data['station_check']=dict(count=len(raw['stations']),turns=raw.get('turns',[]),
        missing_sides=sum(1 for row in raw['stations'] if not row['left'] or not row['right']),**branch)
    for s in raw['stations']:
        a,i=s['axis'],s['segment']
        if (a,i) not in bykey:raise ValueError('法向测站不属本次轴线')
        used.add((a,i))
        if s.get('red'):
            _,_,redline,index=s['red']
            if redline not in sources:raise ValueError('范围线不同版')
            edges[redline,bykey[a,i],'limit'].add((index,i))
        for side in ('left','right'):
            if not s.get(side):continue
            d,(b,j)=s[side]
            if b not in sources or sources[b]['type']!='PL' or not sources[b]['Visible']:raise ValueError('缺同版实边 '+b)
            edges[bykey[a,i],b,side].add((i,j))
            sign=1 if side=='left' else -1
            boundary[b].append(np.asarray(s['xy'])+sign*d*np.asarray(s['normal']))
    if used!=bykey.keys():raise ValueError('法向测站缺源段')
    for (a,b,side),pairs in edges.items():
        links.append((a,b,'profile_candidate',dict(side=side,indices=sorted(pairs))))
    # A sampled contact triggers review only. Do not convert a nearby patch into an associative hatch.
    for b,pts in boundary.items():
        pts=sh.points(np.asarray(pts))
        if np.max(sh.distance(pts,model_shape(sources[b])))>.0005:raise ValueError('测站未落本实边 '+b)
        count=collections.Counter()
        for j in footprints.query(model_shape(sources[b]),predicate='dwithin',distance=.002):
            n=int(np.count_nonzero(sh.distance(pts,footprints.geometries[j].boundary)<.002))
            if n>1:count[areas[j]]+=n
        for h,n in count.items():
            links.append((b,h,'common_edge_candidate',dict(stations=n)))
    for ref in raw.get('width_controls',[]):
        axis=ref['axis'];w=ref['handle']
        if w not in roots or roots[w]['rx']!=annotations.DIM or axis not in paths:raise ValueError('横断尺来源不明')
        g=roots[w]['grips']
        seg=sh.LineString([p[:2] for p in g[2:4]])
        if seg.distance(model_shape(sources[axis]))>.0005:raise ValueError('横断尺未跨本中线')
        for skey,g0 in segments[axis]:
            if seg.distance(g0)<.0005:links.append((skey,w,'width_candidate',dict(review_upstream_on=['annotation_text'])))

def current_scope(job,plan,*,branch_bindings=None):
    """Binding comes from the actual work tree, not the calling model's memory."""
    for internal in ('_station_proof','_subset_of_scope','_scope_path'):
        plan.pop(internal,None)
    candidates=set()
    for field in ('survey','scan','dwg'):
        for parent in Path(plan[field]).resolve().parents:
            path=parent/'.project-reasoning'/'cad-approved-scope.json'
            if path.is_file():
                candidates.add(path);break
    if not candidates:return None
    if len(candidates)!=1:raise ValueError('同一任务有多个工程改稿基准')
    path=candidates.pop()
    cfg=paving.filedata(path)
    if cfg['project_id']!=plan['project_id']:raise ValueError('改稿基准不属本工程')
    codes={r['code']for r in plan['sheets']}
    if not codes.intersection(cfg['sheets']):return None
    if not set(cfg['sheets'])<=codes:
        # Local checks are still permitted, but never stand in for the book.
        plan['_subset_of_scope']=True
    options=cfg['bindings']
    for key in ('approved_changes','required_annotation_layers','model_series','road_binding'):
        if key in options:
            if key in plan and plan[key]!=options[key]:
                raise ValueError('送审基准不同于当前确认范围 '+key)
            plan[key]=options[key]
    if 'planting_controls' in options:plan['planting_controls']=options['planting_controls']
    if not plan.get('previous_register') and options.get('previous_register'):
        plan['previous_register']=options['previous_register']
    if 'road_binding' in options and 'cross_sections'in plan and branch_bindings is None:
        # Profiles from another generation must not override a live survey.
        plan.pop('cross_sections')
    plan['_scope_path']=str(path)
    live=dict(path=str(path),sha256=paving.digest(path),task=cfg['task'],scope=len(cfg['sheets']))
    if branch_bindings is not None:
        import branch_station_binding
        plan['_station_proof']=branch_station_binding.prepare(job,plan,live,branch_bindings)
    return live

def signature(plan,job,root=None):
    directory=Path(__file__).resolve().parent
    inputs=[Path(job),Path(__file__),directory/'paving_links.py',directory/'paving_shared_boundary.py',
         directory/'resolve_cad_method.py',directory/'cad_sheet_template.py',directory/'fit_source_edges.py',
         directory/'road_endpoint_contacts.py',directory/'round_native_road_joins.py',
         directory.parent/'references/cad-project-assembly.json',directory.parents[1]/'cad-layout-sheet/references/sheet-frame-templates.json']
    inputs.extend([directory/'linked_annotation_audit.py',directory/'finite_edge_sections.py'])
    inputs.extend(graph_inputs(root))
    if plan.get('_scope_path'):inputs.append(Path(plan['_scope_path']))
    inputs.extend(annotations.bound_files(plan))
    if plan.get("presentation_controls"):
        controls_path=Path(plan["presentation_controls"])
        controls_data=paving.filedata(controls_path)
        inputs.extend([directory/"sheet_presentation_checks.py",controls_path,Path(controls_data['readback'])/'input.bak'])
        inputs.extend(Path(controls_data['readback'])/s['file'] for s in controls_data['files'].values())
        for p in controls_data.get('prints',[]):inputs.extend([Path(p['pdf']),Path(p['proof'])])
    inputs.extend([directory/'physical_planting_check.py',physical.READER])
    if plan.get('planting_controls') and physical.library().exists():inputs.append(physical.library())
    if plan.get('planting_reference'):inputs.append(Path(plan['planting_reference']['path']))
    if plan.get('previous_register'):
        prev=Path(plan['previous_register']['path']);old=paving.filedata(prev)
        inputs.extend([prev,Path(old['survey']),Path(old['scan'])])
        if 'assembly' in old.get('annotation_check',{}):inputs.append(Path(old['annotation_check']['assembly']))
    if plan.get('cross_sections'):inputs.append(Path(plan['cross_sections']['path']))
    if plan.get('_station_proof'):
        inputs.append(directory/'branch_station_binding.py')
        inputs.extend(p for p in plan['_station_proof']['files'] if p not in inputs)
    inputs.extend(Path(plan[k])for k in ('dwg','scan','survey'))
    if plan.get('planting'):inputs.append(Path(plan['planting']['path']))
    if plan.get('standards'):inputs.extend(Path(plan['standards'][k])for k in ('dwg','scan'))
    checked={}
    for path in inputs:
        if path not in checked:checked[path]=paving.digest(path)
    return hashlib.sha256(''.join(checked[p] for p in inputs).encode()).hexdigest()

def reconcile_scope(plan,data):
    """Account for missing inputs before looking at what happened to print."""
    report=data.get('annotations') or {}
    actual=paving.filedata(plan['survey'])['rows']
    roles=(plan.get('annotation_check') or {}).get('road_layers',annotations.ROAD_LAYERS)
    axes={o['h']:o for o in actual if o.get('type')=='PL' and o['Visible'] and roles.get(o['Layer'])=='axis'}
    universe={f"{k}:{i}" for k,o in axes.items() for i in range(len(o['vertices'])-1+int(o['Closed']))}
    inspected={r['segment']:r for r in report.get('source',{}).get('forward',[])}
    accepted=plan.get('approved_changes') or {}
    omissions=set(accepted.get('omit',[]))
    findings=report.get('findings',[])
    partial=bool(plan.get('_subset_of_scope') or report.get('unprinted'))
    locks={}
    def block(k,values):
        if values:locks[k]=values
    if not accepted:block('missing_approved_baseline',['no_approved_changes'])
    if not report:block('missing_native_check',['no_annotation_check'])
    if partial:block('partial_only',report.get('unprinted') or ['partial_register'])
    if plan.get('_station_proof'):
        block('branch_station_evidence_only',['法向测站仅核当前分稿，不替代全册'])
    block('missing_source_segments',sorted(universe-inspected.keys()))
    if data.get('regenerated_vs_old'):
        block('unresolved_control_paths',[r for r in data['regenerated_vs_old']['generated_paths'] if len(r['matches'])!=1])
    block('revision_mismatch',(data.get('approved_changes')or {}).get('issues',[]))
    block('hidden_or_inconsistent_views',data.get('model_series',{}).get('divergent_layers',[]))
    block('missing_elevations',[r['key'] for r in findings if r['rule']=='approved_elevation_not_verified'])
    block('unresolved_shapes',data.get('unresolved_shapes',[]))
    physical_result=data.get('physical_planting',{})
    for k in ('bad_trees','unresolved_trees','missing_codes'):
        block(k,physical_result.get(k,[]))
    if physical_result.get('incomplete'):block('planting_unverified',[physical_result['incomplete']])
    block('stale_reuse',data.get('print_delta',{}).get('stale_reuse',[]))
    block('no_complete_view',[r['handles'] for r in findings if r['rule']=='no_complete_window'])
    unseen=sorted(set(report.get('unprojected',[]))-omissions)
    gaps=collections.defaultdict(list)
    for key,r in inspected.items():
        h,i=key.split(':')
        if h not in axes:continue
        if not r['measure']:gaps[h,'measure',r['role_hint']].append(int(i))
        if axes[h]['vertices'][int(i)]['bulge'] and not r['radius']:
            gaps[h,'radius',r['role_hint']].append(int(i))
    # A purpose such as existing dike is a review hint, never an automatic waiver.
    pending=[dict(handle=h,role=role,purpose_hint=hint,segments=sorted(ids)) for (h,role,hint),ids in sorted(gaps.items())]
    result=dict(coverage='needs_correction' if locks else 'needs_independent_review',
        register=len(data['pages']),axis_count=len(axes),segments=len(universe),reviewed_segments=len(universe&inspected.keys()),
        scope_blocks=locks,unmatched_by_purpose=pending,unprojected_to_classify=unseen,
        omitted_confirmed=sorted(omissions&set(report.get('unprojected',[]))),
        findings_by_type=dict(collections.Counter(r['rule'] for r in findings)),
        full_acceptance=False,
        next='先修范围、源版或已确认项的差异' if locks else '按对象与用途核未匹配段、实印疑点和复用范围；只沿用同版同范围独审结论')
    data['scope_review']=result
    if locks:data['warnings'].insert(0,['scope_review','不能按全量结清 '+','.join(locks)])
    return result


def brief(data,path,reused=False):
    summary=data.get('scope_review',{})
    summary_station=data.get('station_check') or {}
    return dict(status=data['status'],pages=len(data['pages']),warnings=len(data['warnings']),
        **({'station_check':{k:summary_station.get(k) for k in ('status','axis_count','segment_count','count','missing_sides','full_acceptance')}} if summary_station.get('status') else {}),
        must_reprint=data.get('print_delta',{}).get('stale_reuse',[]),
        comparison=data.get('regenerated_vs_old',{}).get('counts'),
        scope_review=dict(scope=summary.get('coverage'),blocks={k:len(v) for k,v in summary.get('scope_blocks',{}).items()},
            unmatched_groups=len(summary.get('unmatched_by_purpose',[])),full_acceptance=False,next=summary.get('next')),
        issues=data['warnings'][:8],unresolved_shapes=data['unresolved_shapes'][:5],
        drawing=data['drawing_sha256'],report=str(path),reused=reused,
        annotation_counts=data.get('annotations',{}).get('counts'),annotation_status=data.get('annotation_status'))

def run(job,out,*,against=None,branch_bindings=None):
    plan=paving.filedata(job)
    root=library_root(paving.filedata(Path(__file__).resolve().parents[1]/'references/cad-method-index.json'))
    active=current_scope(job,plan,branch_bindings=branch_bindings)
    if branch_bindings is not None and not plan.get('_station_proof'):
        raise ValueError('分稿测站找不到已登记的审批范围')
    if plan.get('_station_proof'):
        from branch_station_binding import stamps
        snapshot=stamps(plan['_station_proof']['files'])
    sig=signature(plan,job,root)
    if plan.get('section_index_review'):
        review=plan['section_index_review']
        binding=paving.filedata(review['readback'])
        paths=[review['job'],review['readback'],Path(__file__).with_name('section_index.py')]
        paths.extend(binding[k] for k in ('drawing','native','receipt','dxf'))
        sig=hashlib.sha256((sig+''.join(paving.digest(Path(x)) for x in paths)).encode()).hexdigest()
    comparison=None
    if against is not None:
        import cad_regeneration
        comparison=cad_regeneration.compare(plan,against)
        sig=hashlib.sha256((sig+paving.digest(cad_regeneration.__file__)+comparison['prior_input']).encode()).hexdigest()
    if out.exists():
        previous=paving.filedata(out)
        if (previous.get('signature')==sig and previous['graph']['path']==str(out.with_suffix('.sqlite'))
                and paving.digest(out.with_suffix('.sqlite'))==previous['graph']['sha256']):
            return brief(previous,out,True)
        raise FileExistsError('输入、方法或图谱已变，另存新的核验结果')
    data,objs,links,areas=join(plan,root)
    data['signature']=sig
    if plan.get('presentation_controls'):
        from sheet_presentation_checks import controls
        extra=controls(paving.filedata(plan['presentation_controls']),plan['dwg_sha256'])
        data['presentation']=extra
        if extra['findings']:data['warnings'].append(['presentation',extra['findings']])
    if comparison is not None:data['regenerated_vs_old']=comparison
    if active:data['live_scope']=active
    if plan.get('_subset_of_scope'):data['warnings'].append(['scope','局部核查，仅限所列图位'])
    verify_details(plan,data)
    recheck_curbs(plan,data,objs,links)
    if plan.get('section_index_review'):
        from section_index import read,native_readback,audit
        proof=plan['section_index_review']
        job_index=read(proof['job'])
        reread=native_readback(job_index,read(proof['readback']))
        if reread['sha256']!=plan['dwg_sha256']:raise ValueError('剖切索引版本不同')
        errors=audit(job_index,reread)
        if errors:data['warnings'].append(['section_index',errors])
        data['protected_detail_indexes']={h:dict(page=s['page'],number=str(s['number']))
            for s in reread['reserved'] for h in s['pointers']}
        evidence={r['pointer']:r for r in reread['cuts']}
        for h,s in plan.get('section_details',{}).items():
            fact=evidence.get(h)
            if not fact or any(str(s[k])!=str(fact[k]) for k in ('tag','number','caption')) or not s['target'].endswith(fact['page']):
                data['warnings'].append([h,'详图映射与实际回读不一致'])
    check_layout(plan,paving.filedata(plan['scan']),data,objs,links)
    if plan.get('planting'):legend(plan,data,objs,links,areas)
    if plan.get('annotation_check'):
        try:
            audit=annotations.check(plan,data)
        except (TypeError,IndexError,ArithmeticError,RuntimeError) as error:
            raise ValueError('原生或印迹证据不可用 '+str(error)[:180]) from error
        data['annotations']=audit
        connect_model_controls(plan,data,links,objs)
        data['annotation_status']=audit['status']
        if audit['host_issues']:data['warnings'].append(['annotations','宿主异常另核 /annotations/host_issues'])
        if audit['status']=='REVIEW_REQUIRED':
            data['warnings'].insert(0,['annotations','同窗标注须核，详见 /annotations/findings、role_scale_review、unprinted'])
        if not plan.get('planting') and any(p['family']=='plant' for p in data['pages'].values()):
            data['warnings'].append(['planting','本版未提供种植专项同版回执'])
    elif any(p['family'] in ('dimensions','section') for p in data['pages'].values()):
        data['annotation_status']='MISSING_NATIVE_EVIDENCE'
        data['warnings'].insert(0,['annotations','缺 annotation_check 原生锚、子件或同版实印，不能签结'])
    if plan.get('planting_controls'):
        try:
            if not plan.get('planting'):raise ValueError('缺少同版植物实物普查')
            data['physical_planting']=physical.examine(plan,data,paving.filedata(plan['survey']),paving.filedata(plan['scan']),model_shape,links)
        except (ValueError,KeyError,TypeError,OSError) as exc:
            data['physical_planting']={'incomplete':str(exc)[:250]}
    if plan.get('previous_register'):data['print_delta']=physical.compare_prints(plan,frame)
    reconcile_scope(plan,data)
    if plan.get('_station_proof') and stamps(plan['_station_proof']['files'])!=snapshot:
        raise ValueError('联查期间分稿或证据发生变化')
    if active and active['sha256']!=paving.digest(Path(active['path'])):raise ValueError('核查期间当前基准已更新')
    if out.exists():raise FileExistsError(out)
    out.parent.mkdir(exist_ok=True,parents=True)
    import tempfile
    final=out.with_suffix('.sqlite')
    if final.exists():raise FileExistsError(final)
    with tempfile.TemporaryDirectory(dir=out.parent) as scratch:
        stage=Path(scratch)/'readback.sqlite'
        build_graph(root,plan,job,data,objs,links,areas,stage)
        stage.rename(final)
        data['graph'].update(path=str(final),sha256=paving.digest(final))
    data['status']='REVIEW_REQUIRED' if data['warnings'] or data['unresolved_shapes'] else 'COMPARED_PENDING_VISUAL_REVIEW'
    out.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    return brief(data,out)
