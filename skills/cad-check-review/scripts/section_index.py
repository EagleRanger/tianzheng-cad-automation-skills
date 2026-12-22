"""Paired section end marks and separately numbered detail references. No CAD activation."""
import argparse, hashlib, json, math, re, sys
from pathlib import Path

def need(ok,msg):
    if not ok: raise ValueError(msg)

def read(p):
    return json.loads(Path(p).read_bytes(),parse_constant=lambda v:need(False,'non-finite number'))

def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def add(p,u,k):
    return [p[i]+k*u[i] for i in range(2)]

def dot(a,b):return sum(x*y for x,y in zip(a,b))
def delta(a,b):return [a[i]-b[i] for i in range(2)]
def near(a,b):return len(a)==len(b)==2 and math.dist(a,b)<1e-5
def gap(p,a,b):
    v=delta(b,a)
    t=max(0,min(1,dot(delta(p,a),v)/max(dot(v,v),1e-15)))
    return math.dist(p,add(a,v,t))

def sheet_id(s):
    return re.sub('[-－—– ]','',s.upper())

def index_ok(tag,number,actual,count):
    # A single *unnumbered* subject can use the project's dash convention.
    if str(number or '') in ('','-','—','－','–'):
        return count==1 and actual in ('-','—','－','–')
    return str(actual)==str(number) and str(number)!=str(tag) and bool(re.fullmatch('[1-9][0-9]*',str(number)))

def display_ref(job,target):
    from index_paper import label
    return label(target,job.get('index_paper',{}).get('codes',job.get('sheet_codes',[])))

def plan(job):
    need(job['cuts'] and re.fullmatch('[0-9a-f]{64}',job['sha']),'missing source')
    rows=[]; used=set(); handles=set(); tags=set()
    for b in job['reserved']:
        key=sheet_id(b['page']),str(b['number'])
        need(key not in used,'duplicate existing detail');used.add(key)
    for c in job['cuts']:
        tag=c['tag']; number=str(c['number']); page=c['page']; src=c['source']
        need(c['badge_offset_mm']>=c['badge_diameter_mm']/2+1,'badge overlaps title')
        need(c['full_title'].startswith(tag+'-'+tag+c['station']),'title mismatch')
        need(tag and src and page and c['station'] and tag not in tags,'ambiguous section')
        tags.add(tag)
        key=sheet_id(page),number
        need(index_ok(tag,number,number,2) and key not in used,'mixed or duplicate detail '+str(key))
        used.add(key)
        ids=[*c['bars'],c['east_text'],c['pointer'],c['title']]
        need(len(ids)==5 and len(set(ids))==5 and not handles.intersection(ids),'reused handles')
        handles.update(ids)
        u,n=c['axis'],c['look']; z=c['mm_per_unit']
        need(z>0 and all(abs(math.hypot(*f)-1)<1e-7 for f in (u,n)) and abs(dot(u,n))<1e-7,'axes')
        east,west=c['ends']
        need(dot(delta(east,west),u)>16/z and abs(dot(delta(east,west),n))<1e-5,'cut geometry')
        # Distances are in paper mm. Nothing here depends on the bubble or its elbow.
        pts=[add(add(p,u,sign*c['inset_mm']/z),n,c['side_mm']/z)
             for p,sign in ((east,-1),(west,1))]
        need(near(pts[0],c['keep_east']),'protected label would move')
        pts[0]=c['keep_east']
        need(abs(c['badge_diameter_mm']-14)<1e-6,'requires 14 mm detail symbol')
        badge=add(c['title_xy'],[-1,0],c['badge_offset_mm'])
        rows.append(dict(tag=tag,station=c['station'],source=src,page=page,number=number,
            bottom='-' if sheet_id(src)==sheet_id(page) else display_ref(job,page),
            pointer=c['pointer'],title=c['title'],bars=c['bars'],ends=c['ends'],axis=u,look=n,
            mm_per_unit=z,east_text=c['east_text'],rotation=c['rotation'],positions=pts,
            height=4/z,tip=west,elbow=c['elbow'],center=c['center'],diameter=10/z,
            title_xy=c['title_xy'],badge=badge,badge_diameter=c['badge_diameter_mm'],badge_width=.5))
    return rows

def audit(job,obs):
    # Compare independent readback with fixed controls, not the proposed move list.
    issues=[]
    def check(ok,why):
        if not ok:issues.append(tag+':'+why)
    tag='sheet'
    actual=obs['cuts']; claimed=set()
    check(len(actual)==len(job['cuts']),'count')
    for x in obs['reserved']+actual:
        if x.get('number'):
            k=sheet_id(x['page']),str(x['number'])
            check(k not in claimed,'duplicate_detail/'+str(k));claimed.add(k)
    check(obs['reserved']==job['reserved'],'reserved_detail')
    for c in job['cuts']:
        tag=c['tag']; matches=[x for x in actual if x['tag']==tag]
        check(len(matches)==1,'section_identity')
        if len(matches)!=1:continue
        x=matches[0];u,n,z=c['axis'],c['look'],c['mm_per_unit']
        check(x['source']==c['source'] and x['page']==c['page'],'sheet')
        check(x['title']==c['title'] and x['caption']==tag+'-'+tag and x['station']==c['station'],'caption_or_station')
        check(x.get('number')==str(c['number']) and x['top']==x.get('number'),'target_badge')
        check(index_ok(tag,c['number'],x['top'],2),'section_used_as_detail' if x['top']==tag else 'detail_number')
        check(x['bottom'] in ('-','—','－','–') if sheet_id(c['page'])==sheet_id(c['source']) else x['bottom']==display_ref(job,c['page']),'target_sheet')
        if x.get('number'):
            check(x.get('badge_width') is not None and .49999<=x['badge_width']<=.55001,'badge_width')
            if obs.get('kind')=='native-dxf':
                check(bool((x.get('printed_ring') or {}).get('ok')),'printed_ring')
            check(near(x['badge'],add(c['title_xy'],[-1,0],c['badge_offset_mm'])) and
                  abs(x['badge_diameter']-c['badge_diameter_mm'])<.05,'badge_position')
        check(near(x['center'],c['center']) and near(x['elbow'],c['elbow']),'unplanned_bubble_move')
        check(x['pointer']==c['pointer'] and near(x['tip'],c['ends'][1]),'leader_tip')
        check(abs(x['diameter']*z-10)<.05 and x['horizontal'],'index_geometry')
        path=[x['tip'],x['elbow'],x['center']]
        check(all(dot(delta(b,a),n)>0 for a,b in zip(path,path[1:])),'leader_side')
        check(len(x['bars'])==2 and len(x['labels'])==2,'paired_ends')
        for i,(end,sign) in enumerate(zip(c['ends'],(-1,1))):
            side=('east','west')[i]
            bars=[b for b in x['bars'] if b['handle']==c['bars'][i]]
            check(len(bars)==1 and near(bars[0]['outer'],end) and
                  near(bars[0]['inner'],add(end,u,sign*8/z)) and abs(bars[0]['width']*z-.7)<.01,'bar_'+side)
            texts=[t for t in x['labels'] if t['bar']==c['bars'][i]]
            check(len(texts)==1,'label_'+side)
            if len(texts)!=1:continue
            t=texts[0]; p=t['point'];d=delta(p,end)
            check(t['value']==tag and abs(t['height']*z-4)<.01 and
                  abs(math.remainder(t['angle']-c['rotation'],math.tau))<1e-5,'text_'+side)
            check(dot(d,n)>0 and abs(dot(d,n)*z-c['side_mm'])<.001 and
                  abs(dot(d,u)*sign*z-c['inset_mm'])<.001,'position_'+side)
            if not i:check(near(c['keep_east'],p) and t['handle']==c['east_text'],'protected_label')
            # Check actual projected text extents where supplied. For preflight use
            # conservative one-glyph envelope samples; final ink review remains required.
            v=[math.cos(t['angle']),math.sin(t['angle'])];h=[-v[1],v[0]]
            pts=[add(add(p,v,w/z),h,y/z) for w in (0,1,2,3,4) for y in (0,1,2,3,4)]
            clear=min(min(gap(q,a,b)*z for a,b in zip(path,path[1:])) for q in pts)
            check(clear>.8 and min(math.dist(q,x['center'])*z for q in pts)>5.8,'leader_clearance_'+side)
        check(len({t['handle'] for t in x['labels']})==2,'distinct_labels')
    return issues

def expected(rows,reserved):
    result=[]
    for r in rows:
        z=r['mm_per_unit']
        bars=[dict(handle=h,outer=p,inner=add(p,r['axis'],sign*8/z),width=.7/z)
              for h,p,sign in zip(r['bars'],r['ends'],(-1,1))]
        labels=[dict(handle=h,bar=b,value=r['tag'],point=p,height=r['height'],angle=r['rotation'])
                for h,b,p in zip([r['east_text'],'new/'+r['tag']],r['bars'],r['positions'])]
        result.append(dict({k:r[k] for k in ('tag','source','page','station','title','number','badge','badge_diameter','badge_width','pointer','tip','center','elbow','diameter','bottom')},
                           caption=r['tag']+'-'+r['tag'],top=r['number'],bars=bars,labels=labels,horizontal=True))
    return dict(cuts=result,reserved=reserved)

def ring_geometry(entity):
    # A CIRCLE's geometric diameter says nothing about CTB ink width.
    if entity.dxftype()=='CIRCLE':
        return list(entity.dxf.center)[:2],2*entity.dxf.radius,None
    need(entity.dxftype()=='LWPOLYLINE' and entity.closed and len(entity)==2,'not a complete ring')
    a,b=entity.get_points('xyseb')
    need(abs(abs(a[4])-1)<1e-7 and abs(a[4]-b[4])<1e-7,'not two matching semicircles')
    width=entity.dxf.get('const_width',0)
    if not width:
        widths=[float(t) for p in (a,b) for t in p[2:4]]
        need(max(widths)-min(widths)<1e-6,'variable badge width')
        width=widths[0]
    return [(a[i]+b[i])/2 for i in (0,1)],math.dist(a[:2],b[:2]),float(width)

def printed_ring(drawings,center):
    # Paper coordinates in mm from the PDF upper left. Require a single, complete
    # circular path. The spread of extreme radii includes plotter quantization.
    from statistics import median
    mm=25.4/72
    matches=[]
    for path in drawings:
        box=path['rect']
        if not (13.7<box.width*mm<14.9 and abs(box.width-box.height)*mm<.12):continue
        p=[(box.x0+box.x1)/2,(box.y0+box.y1)/2]
        if math.dist([x*mm for x in p],center)>.35:continue
        if path.get('fill') is not None:
            pts=[pt for op in path['items'] if op[0]=='l' for pt in op[1:]]
            if not pts:continue
            rs=[math.dist(pt,p)*mm for pt in pts]
            groups=[[i for i,r in enumerate(rs) if (r<7)==inside] for inside in (True,False)]
            if any(len(g)<12 for g in groups):continue
            radii=[median(rs[i] for i in g) for g in groups]
            if any(any(abs(rs[i]-r)>.07 for i in g) or
                   len({int((math.atan2(pts[i][1]-p[1],pts[i][0]-p[0])%math.tau)*12/math.tau) for i in g})<12
                   for g,r in zip(groups,radii)):continue
            matches.append((sum(radii),radii[1]-radii[0]))
        elif path.get('color') is not None:
            arcs=[op for op in path['items'] if op[0]=='c']
            if len(arcs)<4 or any(abs(math.dist(t,p)*mm-7)>.08 for op in arcs for t in (op[1],op[-1])):continue
            if any(math.dist(arcs[i-1][-1],arc[1])>.2 for i,arc in enumerate(arcs)):continue
            matches.append((box.width*mm,path['width']*mm))
    if len(matches)!=1:return None
    diameter,width=matches[0]
    return dict(diameter_mm=round(diameter,4),width_mm=round(width,4),
                ok=abs(diameter-14)<=.08 and .48<=width<=.57)

def ring_prints(files,rows):
    import fitz
    if not files.get('plot_receipt'):return
    receipt=read(files['plot_receipt'])
    need(receipt['source_sha256']==files['sha256'] and receipt['status']=='PLOTTED'
         and receipt['saved_source_unchanged'],'wrong plot version')
    for row in rows:
        candidates=[r for r in receipt['rows'] if r['code']==row['page'] or r['code'].endswith('-'+row['page'])]
        need(len(candidates)==1,'ambiguous target page')
        record=candidates[0]; path=Path(record['output'])
        x,y,w,h=record['window']
        need(record['paper_scale']=='1:1' and path.stat().st_size==record['bytes'],'wrong print scale or file')
        with fitz.open(path) as pdf:
            need(len(pdf)==1 and abs(pdf[0].rect.height*25.4/72-h)<.5 and abs(pdf[0].rect.width*25.4/72-w)<.5,'wrong print size')
            center=[row['badge'][0]-x,y+h-row['badge'][1]]
            row['printed_ring']=printed_ring(pdf[0].get_drawings(),center)
            row['pdf_sha256']=digest(path)

def repair_rows(job,files,rows):
    obs=native_readback(job,files)
    errors=audit(job,obs)
    allowed={'badge_width','printed_ring'}
    need(not [err for err in errors if err.split(':',1)[-1] not in allowed],'other section or number changed')
    source={r['tag']:r for r in read(files['receipt'])['changes']['items']}
    for row in rows:
        prior=source[row['tag']]
        need(all(prior[k]==row[k] for k in ('pointer','bars','east_text','title','number','bottom')),'different placement')
        actual=next(x for x in obs['cuts'] if x['tag']==row['tag'])
        need(actual['badge_width'] is None,'not an original CIRCLE')
        row.update({k:prior[k] for k in ('west_text','circle','number_text')})
    return rows

def order_map(job):
    """Resolve owner identity + full target page. Never use the displayed digit as identity."""
    spec=job['reorder']; items=spec['symbols'];source=read(spec['original_job'])
    need(digest(spec['original_job'])==spec['original_job_sha256'],'changed source assignment')
    need([r['id'] for r in items]==spec['reading_order'],'reading order mismatch')
    current={c['title']:c for c in job['cuts']}
    original={c['title']:c for c in source['cuts']}
    need(set(current)==set(original) and len(current)==len(job['cuts']),'changed section scope')
    need(len(items)==len(original)+len(source['reserved']) and len(items)>0,'missing target')
    check_ids=set(); handles=set(); targets=set()
    for rank,row in enumerate(items,1):
        key=row['id'];old=row['old'];new=row['new']
        need(row['page']==spec['page'] and old.isdecimal() and new==str(rank) and old not in targets,'wrong target or reading order')
        targets.add(old)
        refs=row['pointers']
        need(key not in check_ids and refs and len(refs)==len(set(refs)) and
             not handles.intersection(refs),'duplicate identity or reference')
        handles.update(refs);check_ids.add(key)
        if key in current:
            a=original[key];b=current[key]
            need(a['page']==row['page'] and a['number']==old and b==dict(a,number=new) and
                 refs==[a['pointer']] and row['title']==a['tag']+'-'+a['tag'],'wrong section binding')
        else:
            need(row['caption'] and row['caption'][0]['handle']==key and
                 ''.join(w['value'] for w in row['caption'])==row['title'],'wrong detail title')
            for book,label in ((source,old),(job,new)):
                need(any(q['page']==row['page'] and q['number']==label and sorted(q['pointers'])==sorted(refs)
                         for q in book['reserved']),'lost or misdirected construction index')
    need(set(original)<=check_ids and set(spec['pointers'])==handles,'incomplete reference set')
    return items

def order_evidence(job,files,db,records,before):
    spec=job['reorder']
    for row in order_map(job):
        digit=db[row['number_text']];ring=db[row['circle']]
        label=row['old' if before else 'new']
        need(digit.dxftype()=='TEXT' and digit.dxf.text==label and digit.dxf.owner==ring.dxf.owner,'wrong detail number '+row['id'])
        need(near(list(digit.dxf.align_point)[:2],row['align']) and abs(digit.dxf.height-row['height'])<1e-5,'number shifted')
        center,diameter,width=ring_geometry(ring); z=row['mm_per_unit']
        need(near(center,row['center']) and abs(diameter*z-14)<1e-5 and width is not None and abs(width*z-.5)<1e-5,'changed ring')
        for w in row['caption']:
            need(db[w['handle']].dxf.text==w['value'],'protected construction title')
        for h in row['pointers']:
            a=records[h];expected=spec['pointers'][h]
            parts=a['display']['pieces'][0]['pieces']
            need(a['type']=='TDbSymbIndexPointer' and parts[2]['text']==label and
                 parts[3]['text']==(row['page'] if before else display_ref(job,row['page'])),'wrong target or number '+h)
            need(a['properties']['UpText']==expected['description'] and len(a['grips'])>=3 and
                 all(near(g[:2],p) for g,p in zip(a['grips'][:3],job.get('index_paper',{}).get('positions',{}).get(h,expected['grips']) if not before else expected['grips'])),'moved pointer '+h)

def reassign(job):
    import ezdxf
    spec=job['reorder']; files=read(spec['source_readback'])
    need(files['sha256']==job['sha']==digest(job['original']),'different reorder baseline')
    source=read(spec['original_job'])
    obs=native_readback(source,files)
    need(not audit(source,obs),'check pre-existing geometry and ink')
    records={x['handle']:x for x in read(files['native'])['entities']}
    order_evidence(job,files,ezdxf.readfile(files['dxf']).entitydb,records,True)
    prior={r['title']:r for r in read(files['receipt'])['changes']['items']}
    rows=plan(job)
    for row in rows:
        old=prior[row['title']]
        row.update({key:old[key] for key in ('circle','number_text','west_text')})
    symbols=order_map(job)
    for s in symbols:
        if s['id'] in prior:
            old=prior[s['id']]
            need(s['circle']==old['circle'] and s['number_text']==old['number_text'],'swapped identity')
    return dict(status='PLAN',mode='reading_order',sha=job['sha'],symbols=symbols,
                items=rows,pointers=spec['pointers'],reserved=job['reserved'])

def native_readback(job,files):
    """Use the project's separately re-opened Tianzheng objects and ordinary DXF entities."""
    import ezdxf
    receipt=read(files['receipt']); native=read(files['native'])
    sha=digest(files['drawing'])
    need(receipt['sha256']==native['source_sha256']==sha==files['sha256'],'wrong saved version')
    need(digest(files['dxf'])==files['dxf_sha256'],'changed DXF')
    db=ezdxf.readfile(files['dxf']).entitydb
    records={x['handle']:x for x in native['entities']}
    if job.get('index_paper'):
        from index_paper import check_inventory
        check_inventory(job,records)
    if job.get('reorder'):order_evidence(job,files,db,records,False)
    changes={x['tag']:x for x in receipt['changes']['items']}
    def xy(p):return [float(p[0]),float(p[1])]
    def idx(h):
        obj=records[h]
        need(obj['type']=='TDbSymbIndexPointer','wrong pointer class')
        piece=obj['display']['pieces'][0]
        need(piece['type']=='TDbSymbDrawingIndex','missing native split index')
        circle,divider,top,lower=piece['pieces']
        return obj,circle['geometry'],divider['geometry'],top['text'],lower['text']
    def text(h,bar):
        z=db[h];need(z.dxftype()=='TEXT','end label is not a text entity')
        return dict(handle=h,bar=bar,point=xy(z.dxf.insert),height=z.dxf.height,
                    value=z.dxf.text,angle=math.radians(z.dxf.rotation))
    observed=[]
    for c in job['cuts']:
        row=changes[c['tag']]; bars=[]
        for h in row['bars']:
            p=db[h];need(p.dxftype()=='LWPOLYLINE' and len(p)==2 and not p.closed,'invalid end mark')
            a,b=p.get_points('xyseb')
            width=p.dxf.get('const_width',0) or a[2]
            need(abs(a[4])<1e-8 and (p.dxf.get('const_width',0) or a[2]==a[3]),'crooked mark')
            bars.append(dict(handle=h,outer=xy(a),inner=xy(b),width=width))
        obj,circle,divider,top,bottom=idx(row['pointer'])
        g=obj['grips']; angle=c['rotation'];u=[math.cos(angle),math.sin(angle)]
        need(len(g)==5 and abs(math.remainder(math.radians(obj['properties']['LayoutRotation'])-angle,math.tau))<1e-6,'index rotation')
        d=delta(divider['end'],divider['start'])
        horizontal=abs(dot(d,u))>0 and abs(abs(dot(d,u))-circle['radius']*2)<1e-5 and near(add(divider['start'],d,.5),xy(circle['center']))
        title=records[row['title']]
        need(title['type']=='TDbDrawingName','target title missing')
        ts=title['display']['pieces'][0]['pieces']
        need(near(xy(ts[0]['position']),c['title_xy']),'title moved')
        need(''.join(s.get('text','') for s in ts)==c['full_title'],'changed station span')
        badge=db[row['circle']]; number=db[row['number_text']]
        center,diameter,width=ring_geometry(badge)
        need(number.dxftype()=='TEXT' and
             badge.dxf.owner==number.dxf.owner==db[row['title']].dxf.owner,'badge owner')
        need(near(xy(number.dxf.align_point),center) and number.dxf.height>=3.5 and
             abs(number.dxf.rotation)<1e-6,'off-center or rotated detail number')
        observed.append(dict(tag=c['tag'],page=c['page'],source=c['source'],title=row['title'],
            caption=ts[0]['text'],station=ts[1]['text'],pointer=row['pointer'],top=top,bottom=bottom,
            tip=xy(g[2]),elbow=xy(g[1]),center=xy(circle['center']),diameter=2*circle['radius'],horizontal=horizontal,
            number=number.dxf.text,badge=center,badge_diameter=diameter,badge_width=width,
            labels=[text(row['east_text'],row['bars'][0]),text(row['west_text'],row['bars'][1])],bars=bars))
    for locked in job['reserved']:
        for h in locked['pointers']:
            need(idx(h)[-2:]==(str(locked['number']),display_ref(job,locked['page'])),'protected pointer changed '+h)
    ring_prints(files,observed)
    return dict(kind='native-dxf',sha256=sha,baseline=job['sha'],reserved=job['reserved'],cuts=observed)

def main(argv=None,review=False):
    ap=argparse.ArgumentParser(description='两端断面号与独立详图号。只生成参数或检查回读，不启动 CAD。')
    ap.add_argument('--section-index' if review else '--job',dest='job',required=True,type=Path)
    ap.add_argument('--out',type=Path,required=True)
    if review:
        ap.add_argument('--readback',type=Path,required=True)
    else:
        ap.add_argument('--input-copy',type=Path)
        ap.add_argument('--rings-from',type=Path,help='independent native-dxf result of the previous saved version')
    a=ap.parse_args(argv);job=read(a.job)
    need(not a.out.exists(),'choose a new output')
    if review:
        obs=read(a.readback)
        if obs['kind']=='native-dxf':
            try:
                obs=native_readback(job,obs)
            except (KeyError,ValueError,IndexError) as exc:
                if not job.get('reorder'):raise
                failed=dict(status='REJECT',approved=False,evidence='native-dxf',issues=[str(exc)])
                a.out.parent.mkdir(exist_ok=True,parents=True)
                with a.out.open('x',encoding='utf8') as stream:json.dump(failed,stream,ensure_ascii=False,indent=2)
                print('REJECT',str(exc));return 2
        need(obs['baseline']==job['sha'],'wrong baseline')
        findings=audit(job,obs)
        result=dict(status='REJECT' if findings else 'GEOMETRY_ONLY',issues=findings,
                    evidence=obs['kind'],baseline=job['sha'],approved=False,
                    rings=[{k:x.get(k) for k in ('tag','number','badge_width','printed_ring','pdf_sha256')} for x in obs['cuts']])
    else:
        rows=plan(job);findings=audit(job,expected(rows,job['reserved']))
        need(not findings,str(findings))
        result=dict(status='PLAN',mode='paired_ends',sha=job['sha'],items=rows,reserved=job['reserved'])
        original=job['original']
        if job.get('index_paper'):
            from index_paper import paper_plan
            need(not a.rings_from,'conflicting operations')
            data=job['index_paper']
            receipt=read(data['receipt'])
            need(receipt['sha256']==job['sha'],'wrong original save')
            edits=paper_plan(job)
            result.update(mode='index_paper',edits=edits)
            for row in rows:
                source=next(r for r in receipt['changes']['items'] if r['title']==row['title'])
                for k in ('west_text','circle','number_text'):row[k]=source[k]
        elif job.get('reorder'):
            need(not a.rings_from,'select only one operation')
            result=reassign(job)
        if a.rings_from:
            files=read(a.rings_from)
            repair_rows(job,files,rows)
            original=files['drawing']
            result.update(mode='rings_only',sha=files['sha256'])
        if a.input_copy:
            src=a.input_copy.resolve()
            need(src.is_file() and digest(src)==result['sha'] and not src.samefile(original),'isolated copy required')
            need(a.out.resolve().parent==src.parent,'write config alongside session copy')
            result.update(input=str(src),output=str(src.with_name(src.stem+('_paper.dwg' if job.get('index_paper') else '_ordered.dwg' if job.get('reorder') else '_rings.dwg' if a.rings_from else '_indices.dwg'))),
                          receipt=str(a.out.with_suffix('.receipt.json')))
            need(not any(Path(result[k]).exists() for k in ('output','receipt')),'occupied output')
    a.out.parent.mkdir(exist_ok=True,parents=True)
    with a.out.open('x',encoding='utf8') as stream:json.dump(result,stream,ensure_ascii=False,indent=2,allow_nan=False)
    print(result['status'],str(a.out))
    return 2 if findings else 0

if __name__=='__main__':sys.exit(main())
