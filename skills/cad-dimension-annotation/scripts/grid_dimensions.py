"""One local job for native grid dimensions. A solver owns candidates; reports stay bound to each saved version."""
import argparse,json,math,os,sys,time,shutil,hashlib
from pathlib import Path
HERE=Path(__file__).resolve().parent
BIN=HERE/'grid_runtime'
sys.path[:0]=[str(BIN),str(BIN/'deps'),str(HERE),str(HERE.parents[1]/'cad-check-review'/'scripts')]
from grid_host import run_stage,load,write,sha
import grid_references
from grid_plan import Plan, angular_binding
from road_ink_screen import linear_binding
from dimension_line_support import screen
from dimension_repair import native_overlap_check
from dimension_coverage import audit_axis_marks
from road_endpoint_contacts import inspect_terminal_links

def angular_text_valid(text,radians):
    """Measure in decimal degrees. Zero suppression and text overrides are not a substitute for precision."""
    import re
    return bool(re.fullmatch(r"[0-9]+\.[0-9]{2}°",text or "")) and abs(
        float(text[:-1])-math.degrees(radians))<=.00500001


def orphan_guides(report):
    # The two joints of a reversed middle dimension describe one defect.
    return [dict(sheet=code,source=q['source'],segment=q['vertex'],handle=q['trial']['handle'],
                 signed_offset_mm=q['signed_offset_mm'],gap_mm=q['gap_mm'])
            for code,view in report.get('guide_joints',{}).items() for q in view['review']
            if q.get('trial') and q.get('opposite_sides')]


def blocked_return(plan, report, row, anchors):
    """A reversal stays a visual review item if BOTH return slots hit actual geometry.
    Use only the re-opened sheet, never a prediction from the placer.
    """
    if (report.get('line_status')!='LINE_SCREEN_CLEAR' or report.get('pending') or
            report.get('affected_contacts') or report.get('missing_complete_view')):
        return None
    import numpy as np
    from grid_plan import rect, left
    from shapely.geometry import LineString
    code=row['sheet'];h=row['handle']
    ink=report.get('ink_review',{}).get(code,{})
    handles=set(ink.get('text_handles',[]))
    views=[v for v,p in zip(plan.data['view'],plan.data['plots']) if p['code']==code]
    if len(views)!=1 or not views[0].get('On') or ink.get('needs_ink'):return None
    frozen=set(views[0]['frozen'])
    on_sheet={o["h"] for o in plan.data["model"] if o.get("Layer") not in frozen and o.get('Visible',True)
              and o.get('IsPlottable',True) and not o.get('IsOff') and not o.get('IsFrozen')}
    visible={obj['h']:obj for obj in plan.active if obj['h'] in handles}
    if h not in visible or not anchors.get(h,{}).get('inside'):return None
    obj=visible[h]; a=obj.get('angle')
    if not a or not a.get("tickProof",{}).get("measured") or len(obj.get('tt',[]))!=1:return None
    proposals=[p['trial'] for p in report['guide_joints'][code]['review']
               if p.get('trial',{}).get('handle')==h]
    if len(proposals)!=1:return None
    trial=proposals[0]
    if abs(abs(trial['signed_offset_mm'])-abs(row['signed_offset_mm'][1]))>1e-4:return None
    dest=plan.xy(trial['guide_xy'])
    center=plan.xy(a['center']);current=plan.xy(a['text'])
    radial=dest-center
    if np.linalg.norm(radial)<1e-5:return None
    radial=radial/np.linalg.norm(radial)
    rx=np.linalg.norm(plan.xy(a['arc'])-center)
    offset=abs(np.linalg.norm(current-center)-rx)
    text=obj['tt'][0]
    height=text['height']*plan.mm
    if not (.7*height<=offset<=1.7*height):return None
    x,y,X,Y=text['b']
    c,s=abs(math.cos(text['Rotation'])),abs(math.sin(text['Rotation']))
    width=((X-x)*c+(Y-y)*s)*plan.mm-2*height*c*s
    if not (height<width<12*height):return None
    direction=left(radial)
    obstacles=[]
    for edge in plan.edges:
        if edge.src not in on_sheet:continue
        obstacles.append((edge.src,'road',edge.path()))
    for other,j in visible.items():
        if other==h or not j.get('angle') or not anchors.get(other,{}).get('inside'):continue
        g=j['angle']
        if not g.get('tickProof',{}).get('measured'):continue
        o=plan.xy(g['center']);u=plan.xy(g['first'])-o;v=plan.xy(g['last'])-o
        sweep=math.atan2(u[0]*v[1]-u[1]*v[0],float(u@v))
        r=np.linalg.norm(plan.xy(g['arc'])-o)
        if r<=0 or abs(sweep)<1e-7:continue
        t=np.linspace(0,sweep,max(3,math.ceil(abs(sweep)*math.sqrt(r/.008))+1))+math.atan2(u[1],u[0])
        obstacles.append((other,'dimension_arc',LineString(o+r*np.column_stack((np.cos(t),np.sin(t))))))
    collisions=[]
    for sign in (-1,1):
        body=rect(dest+sign*offset*radial,direction,width,height)
        hits=[dict(handle=k,role=kind,inside_mm=round(line.intersection(body).length,4))
              for k,kind,line in obstacles if line.intersection(body).length>.10]
        if not hits or not plan.fits(body):return None
        collisions.append(dict(slot=sign,hits=hits))
    old=rect(current,direction,width,height)
    if not plan.fits(old):return None
    if any(old.intersection(line).length>.10 for _,_,line in obstacles):return None
    if not any(v['role']=='dimension_arc' for c in collisions for v in c['hits']):return None
    return dict(**row,alternatives=collisions,reason='同距回原侧的两个字位均与同幅实线相交，保留单件换侧并交实印复核',visual_acceptance=False)


def verify(data,folder,plan,prior,level,*,drawing=None):
    proof=load(folder/'proof.json')
    if proof["sha256"]!=data["sha256"] or not proof["status"].startswith("PLOTTED"):
        raise ValueError('异版或未出图')
    expected={rec['new_handle'] for batch in prior for rec in batch['rows']}
    actual={x['h'] for x in plan.active}
    if expected!=actual:raise ValueError('重开对象与实写集合不一致')
    report=screen(data,proof,folder,spacing=plan.options['spacing'])
    check=native_overlap_check(data,["*"])
    network=inspect_terminal_links(data,dict(joins=[],axis_handles=[a[0].src for a in plan.axes]))
    coverage=audit_axis_marks(data,network,report['ink_review'],1000)
    misses=[x for x in coverage['unresolved'] if level>1 or x['role']!='radius']
    widths=[x for x in plan.active if x.get('tlinear')]
    coords=[x for x in plan.active if x.get('ncoord')]
    problems=[]
    for row in coords:
        grips=row['g']
        if len(grips)!=3 or len(row['tt'])!=2 or abs(row['ncoord']['x']-grips[0][1])>1e-5 or abs(row['ncoord']['y']-grips[0][0])>1e-5:
            problems.append(row['h'])
    if level>=3 and not coords:problems.append('missing_coordinates')
    for item in widths:
        if len(item['g'])!=5 or min(abs(math.dist(item['g'][2],item['g'][3])-w) for w in plan.spots)>.003:
            problems.append(item['h'])
    bound={r['src'] for r in prior[0]['rows'] if r['kind']=='width'}
    if plan.width_pending or set(plan.widths)!=bound:problems.append('width_coverage')
    from width_ink import width_ink
    legacy=not any(w['tlinear'].get('childHeight') for w in widths)
    measured=plan.dimension_reference['paper'] if legacy else plan.H
    width_rows=width_ink(data,proof,measured)
    for row in width_rows:
        if row['H']<plan.H-1e-5:
            problems.append(row['handle']+' below current paper height')
        if row.get('height_source')=='legacy_donor' and not legacy:
            problems.append(row['handle']+' missing current native height')
    for w in width_rows:
        if w['pass_check']:
            plan.measured_widths.setdefault(w['handle'],[]).append(w['advance_mm'])
    if set(x['handle'] for x in width_rows)!={x['h'] for x in widths}:problems.append('missing_width_display')
    problems.extend(row['handle']+' width' for row in width_rows if not row['pass_check'])
    if level>=3:
        for chain in plan.axes:
            for pt in (chain[0].a,chain[-1].b):
                if not any(math.dist(plan.xy(x['g'][0]),pt)<1e-4 for x in coords):
                    problems.append("missing_control_"+chain[0].src)
    from dimension_tick_contact import audit as audit_tick_contact
    tips_report=audit_tick_contact({'annotations':plan.active})
    problems.extend(h+" angular tick retreat" for h in tips_report['open_handles'])
    # A legacy readback can lack exploded terminals. Hold acceptance without
    # labelling a missing observation as a geometrical defect.
    pending_ticks=tips_report['review_handles']
    anchors={}
    for note in plan.active:
        m=note.get('angle')
        if not m and note.get("linear"):
            m=note["linear"]
            if not note.get("tt"):
                problems.append(note["h"]);continue
            x,y,X,Y=note["tt"][0]["b"]
            rec=linear_binding(m["first"],m["last"],m["guide"],[(x+X)*.5,(y+Y)*.5],plan.H*plan.sc,label=note["tt"][0]["s"],reference=m.get("reference_normal"))
            if not rec["inside"]:problems.append(note["h"]+" linear text off midpoint")
            continue
        if not m:continue
        if not note.get('tt'):
            problems.append(note['h']);continue
        mark=note["tt"][0]
        if not angular_text_valid(mark.get("s"),m["Measurement"]):
            problems.append(note['h']+' angular precision '+mark["s"])
        l,b,r,t=mark["b"]
        rec=angular_binding(m["first"],m["last"],m["center"],m["arc"],[(l+r)/2,(b+t)/2],plan.H*plan.sc,label=mark["s"],reference=m.get("reference_normal"))
        theta=math.atan2((b+t)/2-m['center'][1],(l+r)/2-m['center'][0])
        rec['tangent_error_degrees']=abs(math.degrees(math.remainder(mark['Rotation']-theta-math.pi/2,math.pi)))
        if rec['tangent_error_degrees']>.1:problems.append(note['h']+' tangent')
        anchors[note['h']]=rec
        if not rec["inside"]:problems.append(note['h'])
    tips=plan.coordinate_tips(proof) if level>=2 else {}
    conflicts=plan.coordinate_conflicts([(x['h'],x['g']) for x in coords if len(x['g'])==3]) if level>=3 else []
    if tips.get('missing'):problems.extend(h+' missing_end_mark' for h in tips['missing'])
    if conflicts:problems.extend(x['key']+' '+x['kind'] for x in conflicts)
    reversals=[];blocked=[]
    for row in orphan_guides(report):
        review=blocked_return(plan,report,row,anchors)
        if review is None:reversals.append(row)
        else:blocked.append(review)
    routes=plan.radius_routes(prior[1]['rows']) if level>=2 else []
    all_checks=dict(radius_routes=routes,isolated_reversals=reversals,blocked_return_review=blocked,coordinate_tips=tips,leader_conflicts=conflicts,coordinate_crossings=getattr(plan,"coordinate_crossings",[]),coverage=coverage,paper=report,native=check,geometry_issues=problems,stage=level,angle_binding=anchors,tick_contact=tips_report,width_ink=width_rows)
    if report.get('affected_contacts'):
        # Offer local recovery without clearing, accepting, or replaying a failed stage.
        from isolated_angle_layout import suggest
        report['drawing_sha256']=data['sha256']
        recovery=suggest(data,proof,folder,report)
        if recovery:
            all_checks['isolated_angle_repair']=recovery
            if drawing and recovery['commands'] and (folder/'references.json').is_file():
                from isolated_angle_layout import repair_job
                job=repair_job(data,proof,folder,report,recovery,drawing,plan.options['area'])
                if job:
                    write(folder/'isolated-angle-job.json',job)
                    recovery['job']=str(folder/'isolated-angle-job.json')
    write(folder/'checks.json',all_checks)
    reasons=dict(isolated_reversals=reversals,missing=misses,duplicate=coverage['ambiguous'],stale=coverage['other_scope_or_stale'],
        contacts=report['affected_contacts'],crossed=report['text_across_source'],missing_ink=report['missing_text_ink'],
        under_text=report["gaps"],no_full_view=report['missing_complete_view'],unsupported=report['pending'],
        coordinates=check['coordinate_conflicts'],pending_tick_evidence=pending_ticks,invalid=problems)
    return {k:v for k,v in reasons.items() if v}

STEPS=('continuous','radii','coordinates','verify')

def runtime_manifest():
    """Resolve the grid execution chain, independent of unrelated installed commands."""
    import continuous_height_bands, isolated_angle_layout
    import width_ink  # also loads road_ink_screen before the first checkpoint
    continuous_height_bands.rules()
    index=HERE.parents[1]/'cad-check-review'/'references'/'cad-method-index.json'
    library=load(index)['library_root']
    root=(index.parents[2]/library.removeprefix('@skills/') if library.startswith('@skills/') else Path(library)).resolve()
    cfg=load(BIN/'host.json')
    # Include transitive helpers, even if the interpreter imported them before this job.
    names=(
        'grid_host','private_cad','grid_windows','grid_plan','grid_projection','width_ink',
        'continuous_height_bands','road_chain_layout','radius_text_spacing','isolated_angle_layout','layout_policy',
        'dimension_coverage','dimension_line_support','dimension_repair',
        'native_annotation_execution','annotation_clearance','local_dimension_layout',
        'fit_source_edges','round_native_road_joins','road_endpoint_contacts','road_ink_screen',
        'annotation_layout_formula','annotation_vector_geometry',
    )
    files=[Path(__file__),HERE/'dimension_tick_contact.py',Path(grid_references.__file__),grid_references.READER,*(Path(sys.modules[n].__file__) for n in names)]
    if grid_references.library().is_file():files.append(grid_references.library())
    files.extend(BIN/n for n in ('policy.json','host.json','GridNative.dll','PlotHost.dll'))
    files.extend(root/'config'/n for n in ('annotation_vector_layout_formula_v2.json',
                                         'annotation_quantized_layout_formula_v5.json'))
    files.append(Path(cfg['acad']))
    files.extend(Path(cfg['arx'])/name for name in cfg['modules'])
    return dict(schema='grid-deps-v2',library_root=str(root),
                packages={n:sys.modules[n].__version__ for n in ('numpy','shapely','pymupdf')},
                files={str(p.resolve(strict=True)):sha(p) for p in files})

def runtime_key(manifest):
    return hashlib.sha256(json.dumps(manifest,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def check_runtime(saved,identity):
    if saved.get('schema')!='grid-deps-v2' or not isinstance(saved.get('files'),dict):
        raise ValueError('旧保存点缺少依赖明细，只能核验历史回执，请从底板重新生成')
    if saved!=identity['dependencies']:
        changed=sorted(k for k in saved['files'].keys() | identity['dependencies']['files'].keys()
                       if saved['files'].get(k)!=identity['dependencies']['files'].get(k))
        raise ValueError('运行依赖不同 '+str(changed[:4]))

def evidence(folder,index):
    paths=[folder/n for n in ('host.json','native.json','write.json','scope.json','job.json','references.json')]
    if index:
        paths.extend([folder/'checks.json',folder/'proof.json'])
        paths.extend(Path(page['file']) for page in load(folder/'proof.json')['pages'])
    return [sha(path) for path in paths]

def saved_prefix(folder,index,area,expected,geometry):
    native=load(folder/'native.json')
    host=load(folder/'host.json')
    rec=load(folder/'write.json')
    scope=load(folder/'scope.json')
    if (host['result']['timed_out'] or host['result']['private_cad_observed_foreground']
        or host.get('error') or scope.get('unresolved') or (folder/'issues.json').exists() or (folder/'stop').exists()):
        raise ValueError('异常阶段不可复用')
    if not native['plots'] or not all(area in sheet['title'] for sheet in native['plots']):
        raise ValueError('恢复图幅不同')
    sig={k:native[k] for k in ('plots','model','view')}
    if geometry and geometry[0]!=sig:raise ValueError('恢复前序与底板不符')
    if not geometry:geometry.append(sig)
    if (native['status']!='READ' or rec['status']!='SAVED' or not rec['rows']
        or scope['role']!=STEPS[index] or scope['targets']!=len(rec['rows'])
        or {host['input_sha256'],scope['source'],rec['input'],native['sha256']}!={expected}
        or sha(folder/'saved.dwg')!=rec['sha256']):
        raise ValueError('恢复版本不连续或中间稿已变更')
    if index:
        proof=load(folder/'proof.json')
        if (proof['sha256']!=expected or not proof['status'].startswith('PLOTTED')
            or [x['code'] for x in proof['pages']]!=[x['code'] for x in native['plots']]
            or load(folder/'checks.json')['stage']!=index):
            raise ValueError('前序实印或检查不符')
    return rec

def host_summary(job,result):
    rows=[]
    planned=[f'{i:02d}_{name}' for i,name in enumerate(STEPS) if i>=result['reused']]
    if result.get("status")=="NATIVE_FIRST_CHECK_ONLY":planned=["00_continuous","01_native_check"]
    folders=sorted({p.parent for pattern in ('*/started.json','*/host.json') for p in job.glob(pattern)})
    for folder in folders:
        row=dict(stage=folder.name,exited=None,foreground_seen=None)
        try:
            start=load(folder/'started.json')
            info=load(folder/'host.json')['result']
            if any(start[k]!=info[k] for k in ('pid','desktop')):raise ValueError('启动与退出记录不匹配')
            # Older run_private returned only after a signalled process handle.
            row.update(pid=info['pid'],exited=info.get('exited',True),
                       exit_hex='0x%08X'%(info['exit_code'] & 0xffffffff),
                       timed_out=info['timed_out'],foreground_seen=info['private_cad_observed_foreground'])
        except (OSError,KeyError,TypeError,ValueError) as exc:
            row['error']=str(exc)[:160]
        rows.append(row)
    complete=result['status']=='READY_FOR_VISUAL_REVIEW'
    matched=([r['stage'] for r in rows]==planned and len(rows)==result['host_starts'])
    abnormal=[r['stage'] for r in rows if r.get('exit_hex')!='0x00000000' or
              r.get('timed_out') or r['exited'] is not True or r['foreground_seen'] is not False]
    result.update(host_records=rows,host_anomalies=abnormal,
                  host_status='ABNORMAL' if abnormal else ('OK' if matched else 'INCOMPLETE'),
                  all_exited=bool(rows) and all(r['exited'] is True for r in rows),
                  foreground_observed=True if any(r['foreground_seen'] for r in rows) else
                       (False if rows and all(r['foreground_seen'] is False for r in rows) else None),
                  starts_match_plan=matched,auto_retries=0,
                  artifacts_verified=complete,review_status='PENDING_VISUAL_REVIEW' if complete else 'BLOCKED')
    if complete and result['host_status']!='OK':result['status']='HOST_CHECK_REQUIRED'

def execute(args):
    src=args.drawing.resolve(strict=True)
    if src.suffix.lower()!='.dwg' or not args.area.strip():raise ValueError('需指定原生DWG及节点名')
    output=args.out.resolve()
    output.mkdir(exist_ok=True,parents=True)
    bname=src.stem+'_网格尺寸定位'
    key=sha(src)
    for ext in ('.pdf','.dwg'):
        if (output/(bname+ext)).exists():raise ValueError('目标文件已存在，请指定新的空输出目录')
    job=output.parent/('grid-run-'+key[:10]+'-'+str(time.time_ns()))
    job.mkdir()
    print('后台执行记录 '+str(job),flush=True)
    start=time.monotonic()
    tally=[];prior=[];geometry=[]
    opts=load(BIN/'policy.json')
    opts.update(source_sha256=key,area=args.area)
    from radius_text_spacing import project_reference
    project_spacing=project_reference(src.parent)
    if project_spacing:opts['spacing']=project_spacing
    opts['road_controls_only']=bool(getattr(args,'road_controls_only',False))
    def phase(name,number):
        def prepare(data,folder):
            signature={k:data[k] for k in ['plots','model','view']}
            if not geometry:geometry.append(signature)
            if signature!=geometry[0]:raise ValueError('出图窗或底板几何变化')
            plan=Plan(data,opts)
            if number:
                issues=verify(data,folder,plan,prior,number,drawing=current)
                if issues:
                    write(folder/'issues.json',issues)
                    raise ValueError('本步未过，保留同版证据，不自动叠加下游标注 '+str({k:len(v) for k,v in issues.items()}))
            try:
                marks=plan.continuous(require_coordinates=True) if name=='continuous' else getattr(plan,name)()
            except ValueError:
                if getattr(plan,'preflight_issues',None):
                    write(folder/'issues.json',dict(source=data['sha256'],**plan.preflight_issues))
                raise
            write(folder/'scope.json',dict(role=name,source=data['sha256'],soft_ranges=plan.soft_ranges,widths=plan.widths,dimension_reference=plan.dimension_reference,
                                          radius_trials=getattr(plan,'radius_trials',[]),radius_pairs=getattr(plan,'radius_pairs',[]),
                                          detail_scopes=getattr(plan,'detail_scopes',[]),
                                          arc_reading=getattr(plan,'arc_reading',[]),
                                          band_repairs=getattr(plan,'band_repairs',[]),road_controls_only=opts['road_controls_only'],
                                          retained=getattr(plan,'retained',[]),targets=len(marks),deferred=getattr(plan,'deferred',[]),
                                          unresolved=getattr(plan,'unresolved',[])))
            if getattr(plan,'unresolved',None):
                write(folder/'issues.json',dict(source=data['sha256'],unresolved=plan.unresolved,ready=len(marks)))
                if not marks:raise ValueError('本阶段仅有待办，保留本版，不写空批')
            return marks
        return prepare
    result=dict(status="STARTED",source_sha256=key,stages=tally,work=str(job),visual_acceptance=False)
    try:
        if not opts.get('axis') or not opts.get('edges'):raise ValueError("缺图层映射")
        current=src
        manifest=getattr(args,'references',None)
        result['step']='checkpoint'
        if not (getattr(args,'check_references',False) or getattr(args,'scan_only',False)):
            dependencies=runtime_manifest()
            if project_spacing:dependencies['project_spacing']=project_spacing
            identity=dict(source_sha256=key,area=args.area,runtime=runtime_key(dependencies),dependencies=dependencies)
            identity['road_controls_only']=opts['road_controls_only']
            result['runtime']=identity['runtime']
        else:
            identity={}
        resume=getattr(args,'resume',None)
        if resume or getattr(args,'resume_radii',None):
            parent=(resume or args.resume_radii).resolve(strict=True)
            if not (parent/'checkpoint.json').is_file():
                raise ValueError('旧保存点缺少依赖明细，只能核验历史回执，请从底板重新生成')
            saved=load(parent/'checkpoint.json')
            if not isinstance(saved,dict) or not isinstance(saved.get("dependencies"),dict):
                raise ValueError('旧保存点缺少依赖明细，只能核验历史回执，请从底板重新生成')
            if any(saved.get(k)!=identity[k] for k in ('area','source_sha256')):raise ValueError('底板或节点不同')
            if saved.get('road_controls_only',False)!=identity['road_controls_only']:raise ValueError('坐标范围不同')
            check_runtime(saved.get('dependencies') or {},identity)
            if saved.get('runtime')!=identity['runtime']:raise ValueError('程序版本不同')
            if not isinstance(saved.get("relative_dependencies"),dict):
                raise ValueError('旧保存点缺少依赖明细，只能核验历史回执，请从底板重新生成')
            # Reuse only the declared list. Dependencies still reopens and hashes
            # each file and compares it with the saved fingerprint.
            if manifest is None:manifest=parent/'checkpoint.json'
        result['step']='references'
        refs=grid_references.Dependencies(src,key,manifest)
        identity['relative_dependencies']=refs.files
        write(job/'references.json',refs.record())
        result['references']=dict(count=len(refs.files),absolute_source_links=refs.absolute,warnings=refs.warn,issues=refs.issues,receipt=str(job/'references.json'))
        refs.confirm()
        if getattr(args,'check_references',False) or getattr(args,'scan_only',False):
            only=getattr(args,'check_references',False)
            trial=job/'reference_check' if only else job/'scan_only'
            receipt=run_stage(src,trial,args.area,references=refs,stage_only=only)
            if sha(src)!=key:raise ValueError('源图已变')
            status='REFERENCES_STAGED' if only else 'SCANNED_NOT_DRAWN'
            if not only and not receipt.get('plots'):raise ValueError('缺实际命名窗')
            if not only and load(trial/'host.json')['result']['exit_code']!=0:status='HOST_CHECK_REQUIRED'
            result.update(status=status,host_starts=int(not only),seconds=round(time.monotonic()-start,3),
                          plots=[p['code']for p in receipt.get('plots',[])],cad_writes=0)
            write(job/'result.json',result)
            print(json.dumps(result,ensure_ascii=False))
            return 3 if status=='HOST_CHECK_REQUIRED' else 0
        checkpoint=dict(identity,prefix=[])
        def commit(folder,i,rec,files=None):
            checkpoint['prefix'].append(dict(folder=str(folder),sha256=rec['sha256'],files=files or evidence(folder,i)))
            write(job/'checkpoint.json',checkpoint)
            result['resume_next']=STEPS[i+1]
        if resume or getattr(args,'resume_radii',None):
            if saved.get('relative_dependencies')!=refs.files:raise ValueError('相对参照或其版本变化，原保存点不可复用')
            prefix=saved['prefix'] if resume else saved['prefix'][:2]
            if not 1<=len(prefix)<=3 or (not resume and len(prefix)!=2):raise ValueError('缺有效保存点')
            for i,item in enumerate(prefix):
                previous=Path(item['folder'])
                refs.validate_prior(previous)
                rec=saved_prefix(previous,i,args.area,prior[-1]['sha256'] if prior else key,geometry)
                files=evidence(previous,i)
                if rec['sha256']!=item['sha256'] or files!=item['files']:
                    raise ValueError('保存点证据变化')
                current=previous/'saved.dwg'
                prior.append(rec)
                prior_exit=load(previous/'host.json')['result']['exit_code']
                if prior_exit:result.setdefault('reused_host_warnings',{})[STEPS[i]]='0x%08X'%(prior_exit & 0xffffffff)
                tally.append(dict(step=STEPS[i],reused=str(previous),sha256=rec['sha256'],seconds=0))
                commit(previous,i,rec,files)
        first=len(prior)
        for i,name in enumerate(STEPS):
            if i<first:continue
            folder=job/('%02d_'%i+name)
            result['step']=name
            stamp=time.monotonic()
            if i<3:
                current=run_stage(current,folder,args.area,plan=phase(name,i),plot=i>0,references=refs)
                receipt=load(folder/'write.json')
                if receipt['input']!=(prior[-1]['sha256'] if prior else key):raise ValueError('阶段输入版本变化')
                unresolved=load(folder/'scope.json').get('unresolved',[])
                if unresolved:
                    result['partial']=dict(drawing=str(current),sha256=receipt['sha256'],stage=name,
                        written=len(receipt['rows']),issues=str(folder/'issues.json'),pending=len(unresolved))
                    raise ValueError('已另存可排项，未决项须按原生实物局部补排并复验；不能充当完整保存点')
                prior.append(receipt)
                commit(folder,i,receipt)
                tally.append(dict(step=name,count=len(receipt["rows"]),sha256=receipt["sha256"],seconds=round(time.monotonic()-stamp,2)))
                print(name,len(receipt["rows"]),flush=True)
                if i==0 and getattr(args,'first_native_only',False):
                    # Explicit diagnostic. No plotting, downstream generation or approval.
                    check=job/'01_native_check'
                    data=run_stage(current,check,args.area,plot=False,references=refs)
                    if sha(src)!=key or data['sha256']!=sha(current) or data['sha256']!=receipt['sha256']:
                        raise ValueError('独立重开版本变化')
                    if any(data[k]!=v for k,v in geometry[0].items()):
                        raise ValueError('重开后窗或设计几何不符')
                    planned={m['key']:m for m in load(folder/'job.json')['marks']}
                    actual={a['h']:a for a in data['annotations']}
                    errors=[]
                    if len(receipt['rows'])!=len(planned) or len({r['new_handle'] for r in receipt['rows']})!=len(planned):
                        raise ValueError('尺寸写入数量或对象身份不符')
                    for rec in receipt['rows']:
                        obj=actual[rec['new_handle']]
                        mark=planned[rec['key']]
                        points=obj['g'][2:4] if rec['kind']=='width' else obj['g'][:2]
                        orders=[('a','b'),('b','a')] if rec['kind']=='width' else [('a','b')]
                        if len(points)!=2 or not any(all(math.dist(pt[:2],mark[which][:2])<=1e-5 for pt,which in zip(points,order)) for order in orders):
                            errors.append((rec['key'],'endpoints'))
                        if rec['kind']=='width':
                            if not obj.get('tlinear'):errors.append((rec['key'],'native width'));continue
                            txt,scale=obj['tlinear']['childHeight']
                            h=txt*scale
                            if abs(h-rec['widthEvidence']['effectiveHeight'])>1e-5:errors.append((rec['key'],'reopened child'))
                        else:
                            if not obj.get('tt'):errors.append((rec['key'],'no text'));continue
                            t=obj['tt'][0];h=t['height']
                            if rec['kind']=='angle' and t['s']!=f"{math.degrees(mark['expected']):.2f}°":
                                errors.append((rec['key'],'angle text'))
                            if math.dist(obj['g'][4][:2],mark['text'][:2])>1e-5:
                                errors.append((rec['key'],'text control'))
                        if abs(h/mark['scale']-mark['paperHeight'])>.0001:errors.append((rec['key'],'height'))
                    write(check/'native_checks.json',dict(sha256=data['sha256'],checked=len(planned),errors=errors,
                           width_height_source='independent native child on reopen',plots=0,formal_pass=False))
                    if errors:raise ValueError('原生尺寸复核 '+str(errors[:5]))
                    result.update(status='NATIVE_FIRST_CHECK_ONLY',initial_copy=str(current),checked=len(planned),
                                  source_preserved=True,print_verified=False)
                    break
            else:
                data=run_stage(current,folder,args.area,plot=True,references=refs)
                if data['sha256']!=prior[-1]['sha256']:raise ValueError('终版与坐标保存点不同版')
                if any(geometry[0][k]!=data[k] for k in geometry[0]):raise ValueError('终版几何与原始读取不符')
                issues=verify(data,folder,Plan(data,opts),prior,i,drawing=current)
                tally.append(dict(step=name,seconds=round(time.monotonic()-stamp,2)))
                if issues:
                    write(folder/'issues.json',issues)
                    raise ValueError('终版仍有问题 '+str({k:len(v) for k,v in issues.items()}))
                report=load(folder/'checks.json')
                result['review']=dict(alignment=report['paper']['unique_review_joints'],
                     arc_reading_review=report['paper'].get('arc_reading_review',[]),
                     text_boxes=report['native']['pairs'],width_checks=[x['handle'] for x in report['width_ink']if not x['pass_check']])
                result['required']=report['coverage']['required']
                result['midpoints']=sum(a['at_midpoint'] for a in report['angle_binding'].values())
                result['review']['deferred']=load(current.parent/'scope.json')['deferred']
                first_scope=load(Path(checkpoint['prefix'][0]['folder'])/'scope.json')
                result['review']['near_extensions']=[row for row in report['radius_routes'] if row.get('near_extension')]
                result['review']['cross_road_rods']=[row for row in report['radius_routes'] if row['other_axes']]
                result['review']['radius_pairs']=load(Path(checkpoint['prefix'][1]['folder'])/'scope.json').get('radius_pairs',[])
                result['review']['blocked_return_review']=load(folder/'checks.json').get('blocked_return_review',[])
                for k in ('detail_scopes','band_repairs','arc_reading'):
                    result['review'][k]=first_scope.get(k,[])
                import fitz
                with fitz.open() as dest:
                    for sheet in load(folder/'proof.json')['pages']:
                        with fitz.open(sheet['file'])as page:
                            if len(page)!=1:raise ValueError('单页文件异常')
                            dest.insert_pdf(page)
                    dest.save(job/'result.pdf',garbage=4,deflate=True)
                if sha(src)!=key or sha(current)!=data['sha256']:raise ValueError('源文件或保存版本已变化')
                assets=refs.stage(output)
                refs.postcheck(output,assets)
                for file in (current,job/'result.pdf'):
                    dest=output/(bname+file.suffix)
                    with dest.open('xb') as stream, file.open('rb')as raw:shutil.copyfileobj(raw,stream)
                    if sha(dest)!=sha(file):raise ValueError('交付副本不同版')
                    result[file.suffix[1:]]=str(dest)
                result.pop('resume_next',None)
                result['status']='READY_FOR_VISUAL_REVIEW'
    except Exception as exc:
        result.update(status='CHECK_REQUIRED',error=str(exc)[:640])
    result['seconds']=round(time.monotonic()-start,2)
    result['host_exits']=[]
    result['performance']={}
    for path in sorted(job.glob('*/host.json')):
        try:
            host=load(path)
            result['host_exits'].append(host['result']['exit_code'])
            result['performance'][path.parent.name]={k:round(host[k],3) for k in ('elapsed_s','read_s','planning_s') if k in host}
        except (OSError,KeyError,ValueError,TypeError):
            result.setdefault('unreadable_host',[]).append(str(path))
    result['host_starts']=len(list(job.glob('*/started.json')))
    result['reused']=sum('reused' in x for x in tally)
    host_summary(job,result)
    write(job/'result.json',result)
    brief={k:result[k] for k in ('status','step','work','seconds','runtime','host_exits','resume_next','error','dwg','pdf','visual_acceptance') if k in result}
    brief.update({k:result[k] for k in ('host_status','host_anomalies','all_exited','foreground_observed',
                    'starts_match_plan','auto_retries','artifacts_verified','review_status')})
    if 'partial' in result:brief['partial']=result['partial']
    if 'reused_host_warnings' in result:brief['reused_host_warnings']=result['reused_host_warnings']
    if result.get('references'):brief['reference_check']=dict(count=result['references']['count'],receipt=result['references']['receipt'])
    brief.update(reused=result['reused'],host_starts=result['host_starts'],detail=str(job/'result.json'))
    print(json.dumps(brief,ensure_ascii=False))
    if result['status']=='NATIVE_FIRST_CHECK_ONLY':return 0 if result['host_status']=='OK' else 3
    if result['status']=='HOST_CHECK_REQUIRED':return 3
    return 0 if result['status']=='READY_FOR_VISUAL_REVIEW' else 2

def review_first(args):
    """Isolated ink check on an already saved, version-bound first pass, never a release."""
    job=args.review_first.resolve(strict=True)
    receipt=load(job/'result.json')
    original=args.drawing.resolve(strict=True)
    if receipt['status']!='NATIVE_FIRST_CHECK_ONLY' or receipt['host_status']!='OK' or sha(original)!=receipt['source_sha256']:
        raise ValueError('第一轮回执未通过或输入版本不符')
    root=job/'00_continuous'
    prior=load(root/'write.json')
    src=root/'saved.dwg'
    proof=load(job/'01_native_check/native_checks.json')
    key=sha(src)
    if (key!=prior['sha256'] or key!=proof['sha256'] or proof['errors'] or
        prior['input']!=receipt['source_sha256'] or load(job/'checkpoint.json')['area']!=args.area):
        raise ValueError('首轮关联、图位或核验凭据变化')
    opts=load(BIN/'policy.json')
    opts.update(area=args.area,source_sha256=receipt['source_sha256'])
    from radius_text_spacing import project_reference
    spec=project_reference(original.parent)
    if spec:opts['spacing']=spec
    refs=grid_references.Dependencies(original,receipt['source_sha256'],args.references)
    refs.confirm()
    if load(job/'references.json').get('relative_dependencies')!=refs.record().get('relative_dependencies'):
        raise ValueError('原参照清单不符')
    out=args.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    folder=out/'screen'
    data=run_stage(src,folder,args.area,plot=True,references=refs)
    if key!=sha(src) or data['sha256']!=key or sha(original)!=receipt['source_sha256']:
        raise ValueError('输入变动')
    host=load(folder/'host.json')['result']
    checked=verify(data,folder,Plan(data,opts),[prior],1,drawing=src)
    errors={k:len(v) for k,v in checked.items()}
    healthy=host['exited'] and not host['exit_code'] and not host['timed_out'] and not host['private_cad_observed_foreground']
    result=dict(status='REVIEW_REQUIRED' if errors or not healthy else 'FIRST_INK_CHECKED',
                saved=key,host_ok=healthy,issues=errors,visual_acceptance=False,production_write=False)
    write(out/'result.json',result)
    print(json.dumps(result,ensure_ascii=False))
    return 2 if errors or not healthy else 0


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--drawing',required=True,type=Path)
    p.add_argument('--area',required=True)
    p.add_argument('--out',required=True,type=Path)
    p.add_argument('--road-controls-only',action='store_true',help='仅当题面明确限定坐标范围时，取路网端点和接路交点')
    p.add_argument('--references',type=Path,help='可选，同一原图指纹及已核 relative_dependencies 文件清单')
    group=p.add_mutually_exclusive_group()
    group.add_argument('--check-references',action='store_true',help='仅隔离复制原图与相对参照并核实，无宿主')
    group.add_argument('--first-native-only',action='store_true',help='隔离副本核首轮尺寸保存和重开，不出印，不自动生成后续半径和坐标')
    group.add_argument('--scan-only',action='store_true',help='只在独立后台隔离读原生命名图窗，不生成标注或交付图')
    group.add_argument('--resume',type=Path,help='从同版 grid-run 目录最后一个已校验保存点继续，始终独立重开终检')
    group.add_argument('--resume-radii',type=Path,help='仅原项目同版坐标返修，从已经完成的半径保存点接续')
    group.add_argument('--review-first',type=Path,help='核本版首存副本的临时印迹，不改模型或交付稿')
    args=p.parse_args()
    if args.review_first:return review_first(args)
    return execute(args)

if __name__=='__main__':
    sys.dont_write_bytecode=True
    raise SystemExit(main())
