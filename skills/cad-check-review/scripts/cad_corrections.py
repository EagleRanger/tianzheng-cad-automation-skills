"""Project correction index. Derived views of the original plan, never a second work ledger."""
import argparse,hashlib,json,os,re,sys
from pathlib import Path
from copy import deepcopy
from collections import Counter

def sha(data):return hashlib.sha256(data).hexdigest()
def key(x):return sha(json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode())
def codes(step):
    return [v.get('code') if isinstance(v,dict) else v for v in step.get('sheets',())]
def sheets(plan):
    out={}
    for step in plan.get('steps',()):
        if step['owner']!='execution' or step.get('operation') in ('print','sheet_repair'):continue
        for row in step.get('sheets',()):
            if not isinstance(row,dict) or not row.get('code') or row.get('mode')=='引用':continue
            out.setdefault(row['code'],dict(title=row.get('title',''),family=row.get('family',step['operation']),
                model=step.get('target_model'),workstream=step.get('workstream','main')))
    return out

def evidence_rows(plan,verified):
    """Expose only authenticated steps as completed. A planned writer alone is not proof."""
    by={s['id']:s for s in plan['steps']}
    passed={v['id']:v for v in verified}
    def stamp(sid):
        s=by.get(sid,{})
        proof=s.get('result')or {}
        confirmed=passed.get(sid,{})
        return dict(step=sid,model=s.get('target_model'),stream=s.get('workstream','main'),
            assigned=s.get('writer_thread_id'),recorded_by=proof.get('recorded_by') if confirmed else None,
            version=confirmed.get('version'),receipt=confirmed.get('receipt'))
    items=[]
    for c in plan.get('sheet_interrupts',()):
        failed=by.get(c['failed'],{})
        origin=failed.get('input_from')if failed.get('owner')=='review' else c['failed']
        repairs=stamp(c['repair']);check=stamp(c['recheck'])
        status=c['state']
        if status=='cleared' and (not check['receipt'] or not repairs['receipt'] or check['version']!=repairs['version']):
            status='recheck_required'
        elif status=='open' and repairs['receipt']:status='awaiting_recheck'
        issues=c.get('findings',[])
        items.append(dict(id=c['id'],origin=c['origin'],source_case=c.get('origin_case',c['id']),
            timing=c.get('timing','merge' if c.get('after_merge') else 'local'),state=status,
            sheets=c['sheets'],model=c['model'],original_version=c.get('original_version'),
            reports=c.get('reports',[]),findings=issues,handles=c.get('handles',[]),
            checks=sorted({r['check_id'] for r in issues if r.get('check_id')}),
            producer=stamp(origin) if not c.get('source_steps') else None,
            contributors=[stamp(k)for k in c.get('source_steps',[])],
            repair=repairs,recheck=check,resume=c['resume_step']))
    return items

def source_notes(raw,task):
    """Only point at active original paragraphs for this order. Never execute a text match."""
    if not task:return []
    result=[];active=False;common=False
    for n,line in enumerate(raw.partition('<!-- HISTORY_BEGIN -->')[0].splitlines(),1):
        t=line.strip()
        if t=='<!-- CTX:common -->':common=True;continue
        if t=='<!-- /CTX -->':common=False;active=False;continue
        if not common or not t or t.startswith('<!--'):continue
        if t.startswith(('**','#')):active=task in t
        if not active and task not in t:continue
        result.append(dict(id='src-'+sha(t.encode())[:12],line=n,text=t))
    return result

def source_scope(record,task):
    f=Path(record).parent/'.project-reasoning/cad-approved-scope.json'
    if not f.is_file():return []
    doc=json.loads(f.read_bytes())
    if doc.get('task')!=task:return []
    cfg=doc.get('bindings',{});a=cfg.get('approved_changes',{})
    refs=[]
    def add(k,tag,hs,where=()):
        refs.append(dict(id=k,text=tag,handles=hs,sheets=list(where)))
    for h in a.get('polylines',{}):add('axis-'+h,'已定线形及关联实边、尺寸、闭区',[h])
    for h in a.get('fills',{}):add('fill-'+h,'已定填充及关联面积、引注和表格',[h])
    for r in a.get('elevations',[]):add(r['key'],'设计标高 '+r['text']+' '+r.get('basis',''),[],[r['sheet']])
    for h in a.get('omit',[]):add('omit-'+h,'已退项，核出图无残留',[h])
    for family,ls in cfg.get('required_annotation_layers',{}).items():
        add('layer-'+family,'同类分幅统一显隐 '+'、'.join(ls),[],[c for c,k in cfg.get('model_series',{}).items()if k.endswith('/'+family)])
    return refs

def review_refs(record,plan,notes):
    """Project pointers identify evidence, while criteria stay in the active task text."""
    base=Path(record).resolve().parent
    loop=base/'.project-reasoning/PROJECT_LOOP.md'
    if not loop.is_file():return []
    found=[]
    for line in loop.read_text(encoding='utf-8-sig').partition('<!-- HISTORY_BEGIN -->')[0].splitlines():
        if not line.startswith('<!-- CAD_CORRECTION_REF ') or not line.endswith('-->'):continue
        ref=json.loads(line[len('<!-- CAD_CORRECTION_REF '):-3])
        if ref['task']!=plan['task_id']:continue
        refs=[z for z in notes if ref['anchor'] in z['text']]
        if not refs:continue
        path=(base/ref['report']).resolve()
        data=path.read_bytes() if path.is_relative_to(base) and path.is_file() else b''
        if sha(data)!=ref['sha256']:
            found.append(dict(id=ref['anchor'],state='source_changed',text='核原意见与新版证据',sheets=[],handles=[]))
            continue
        check=json.loads(data)
        if check['drawing_sha256']!=ref['version']:raise ValueError('原图版本不匹配')
        ann=check['annotations']
        for sel in ref['selectors']:
            h=sel['handle'];label=sel['text']
            if not any(label in x['text']for x in refs):continue
            details=[r for r in ann.get('dimensions',{}).get(h,[]) if r.get('text')==label]
            instances=[x for x in ann.get('findings',[]) if h in x.get('handles',[]) and x.get('text')==label]
            pages=sorted({x['code']for x in details+instances})
            hits=sorted({v for x in instances for v in x.get('handles',[])if v!=h})
            found.append(dict(id=ref['version'][:8]+'/'+h,text=label,sheets=pages,handles=[h]+hits,
                state='compare_on_regenerated_model' if pages else 'source_changed',
                version=ref['version'],source_line=next(x['line']for x in refs if label in x['text']),
                evidence=ref['report'],source_only=True))
    return found


def technical(record,task):
    """Index original method receipts, never use a method pass to clear a drafting issue."""
    folder=Path(record).parent/'.project-reasoning'/'cad-feedback'
    if not folder.is_dir():return []
    latest={}
    for file in folder.glob('*/*.json'):
        try:
            packet=json.loads(file.read_bytes());ident=packet.pop('delivery_id')
            if (packet.get('request_id')!=task or Path(packet['record']).resolve()!=Path(record).resolve()
                    or file.parent.name!=packet['case'] or ident!='cad-method-'+key(packet)):continue
            rank=(int(packet['round']),{'report':0,'fix':1,'verify':2}[packet['stage']])
            if packet['case'] in latest and rank<=latest[packet['case']][0]:continue
            facts=packet['facts']
            latest[packet['case']]=(rank,dict(id=packet['case'],source=packet['reporter'],rule=packet['rule'],
                where=packet['where'],stage=packet['stage'],result=facts.get('result'),version=facts.get('version',packet['version']),
                proof=str(file),engineering_acceptance=False))
        except (KeyError,ValueError,TypeError,OSError):continue
    return [v[1] for k,v in sorted(latest.items())]

def clone_receipt(receipt,after):
    """Legacy native clone maps change handle identity; absence of an actor stays unknown."""
    from cad_sheet_review import verify_saved_file
    p=Path(receipt)
    def load(path):return json.loads(Path(path).read_bytes())
    m=load(p);job=load(p.with_name('job.json'));scope=load(job['plan'])
    before=load(p.with_name('scan.json'));reopen=load(after)
    if not (m['status']=='SAVED' and not m['conflicts'] and m['input_sha256']==job['sha']==scope['sha256']==before['sha256']
            and m['target_sha256']==scope['target_sha256'] and m['ancestor_sha256']==scope['ancestor_sha256']
            and reopen['sha256']==m['sha256'] and reopen['status']=='READ_ONLY' and Path(m['output']).resolve()==Path(job['output']).resolve()):
        raise ValueError('祖先、供稿、目标、结果或重开证据不一致')
    for path,sig in [(scope['ancestor'],m['ancestor_sha256']),(scope['target'],m['target_sha256']),
                     (p.with_name('private_input.dwg'),m['input_sha256']),(m['output'],m['sha256'])]:
        if not verify_saved_file(Path(path),sig):raise ValueError('原生归属版本不符 '+str(path))
    remap={x['source']:x['target'] for x in m['clone_map']}
    if len(remap)!=len(m['clone_map']) or len(set(remap.values()))!=len(remap) or set(remap)!={x['source']for x in m['operations']if x.get('source')}:
        raise ValueError('映射缺失或目标身份重复')
    def visibility(data,layer):
        cams={v['h']:v['camera']for v in data['rows'] if v.get('camera')}
        if layer not in {q['Name'] for q in data['layers']}:return None
        return sorted(q['Sheet'] for q in m['views']if layer not in cams[q['Handle']]['frozen'])
    layers={}
    for k in scope.get('dimension_only_new_layers',[]):
        left,right=visibility(before,k),visibility(reopen,k)
        layers[k]=dict(donor=left,merged=right,same=left is not None and left==right)
    roots=[]
    for op in m['operations']:
        a=op.get('source');b=remap.get(a)
        roots.append(dict(handle=b,source_handle=a,previous_target=op.get('before'),native_type=op['type'],layer=op['layer'],
            change='removed' if not a else 'added' if not op.get('before') else 'updated',
            writer=None,stream='donor' if a else 'merge',remapped=bool(a and b and a!=b)))
    return dict(ancestor=m['ancestor_sha256'],donor=m['input_sha256'],target=m['target_sha256'],final=m['sha256'],
        objects=roots,counts=dict(Counter(r['change']for r in roots)),mapped=len(remap),changed_handles=sum(r['remapped'] for r in roots),
        notes=m['notes'],views_compared=len(m['views']),layer_footprints=layers,
        judgement='仅证明对应分稿、映射及视口冻结状态。没有原生作者凭据的操作不推定个人或对话，不用图层开关推定实际印迹。')


def trace_merge(path):
    """Trace operations from corroborated branch, merge and reopen records."""
    v=json.loads(Path(path).read_bytes())
    if v.get('status')!='VERIFIED_DUAL_SOURCE_SHARED_FACE':raise ValueError('未找到带来源的原生合稿回执')
    from cad_sheet_review import verify_saved_file
    rows=[]
    def verify(file,digest):
        if not verify_saved_file(Path(file),digest):raise ValueError('保存指纹不符')
    ancestor=v['input_guards']['ancestor']
    if v['a']['source_thread_id']==v['b']['source_thread_id']:raise ValueError('两分稿作者冲突')
    end=json.loads(Path(v['final_reopen']).read_bytes())
    for k in ['merge','reconciled']:verify(v[k]['output'],v[k]['sha'])
    if end['sha']!=v['reconciled']['sha'] or end['status']!='READ':raise ValueError('未绑定最终重开')
    for side in ('a','b'):
        info=v[side];native=json.loads(Path(info['native']).read_bytes());saved=json.loads(Path(info['readback']).read_bytes())
        if not (info['ancestor_sha256']==ancestor and saved['sha']==native['sha']==info['sha256']==v['input_guards'][side]
                and info['pid']==native['pid'] and saved['pid']==info['reopen_pid'] and native['pid']!=saved['pid']):
            raise ValueError('分稿版本或进程不符')
        verify(info['output'],info['sha256'])
        for op in native['ops']:
            after=op['after'];h=after['h'];i=after['k']
            if op['before']['h']!=h or op['before']['k']!=i:raise ValueError('写入前后定位冲突')
            verts=saved['data']['polys'][h]['vertices']
            if abs(verts[i][2]-after['bulge'])>1.e-9:raise ValueError('声明与实存不符')
            merged=end['data']['polys'].get(h,{}).get('vertices')
            rows.append(dict(handle=h,segment=i,writer=info['source_thread_id'],stream=side,operation=info['request_id'],
                saved=info['sha256'],reopen_matches=merged==verts,bulge_before=op['before']['bulge'],bulge_after=after['bulge']))
    return dict(ancestor=ancestor,objects=rows,merged=v['merge']['sha'],final=end['sha'],merge_writer=v['merge'].get('source_thread_id'),
                judgement='本记录证明谁改过哪一段。质量责任须比较原稿、分稿和合稿首次出现差异的位置。')

def index(plan,state,record=None,raw='',*,query='',sheet='',handle='',stream='',status='',family='',actor='',version='',check=''):
    book=sheets(plan)
    rows=evidence_rows(plan,state.get('verified',[]))
    def keep(x):
        if status and x.get('state')!=status:return False
        if check and check not in x.get('checks',()):return False
        actors=[z for z in [x['producer'],x['repair'],x['recheck'],*x['contributors']]if z]
        if stream and all(z['stream']!=stream for z in actors):return False
        if actor and not any(actor in (z['assigned'],z['recorded_by']) for z in actors) and not any(actor==r['reporter']for r in x['reports']):return False
        if family and not any(book.get(c,{}).get('family')==family for c in x['sheets']):return False
        return True
    def hit(x):
        if version and not any(str(v).startswith(version) for v in (x.get('version',''),x.get('original_version',''),*(d.get('version','')for d in (x.get('producer'),x.get('repair'),x.get('recheck'),*x.get('contributors',[]))if d))):return False
        labels=[c for c in x.get('sheets',()) if c]
        if sheet and not any(c==sheet or c.endswith('-'+sheet) for c in labels):return False
        text=json.dumps(x,ensure_ascii=False)+' '+' '.join(book.get(c,{}).get('title','')for c in labels)
        if handle and not re.search(r'(?<![0-9A-Za-z])'+re.escape(handle)+r'(?![0-9A-Za-z])',text,re.I):return False
        return not query or query.casefold() in text.casefold()
    rows=[x for x in rows if keep(x) and hit(x)]
    sources=[]
    if record and not (stream or status or actor or check):
        notes=live_requirements(raw,plan)
        sources=notes+source_scope(record,plan['task_id'])+review_refs(record,plan,notes)
        sources=[r for r in sources if hit(r) and (not family or any(book.get(c,{}).get('family')==family for c in r.get('sheets',())))]
    updates=[v for v in current_dispatches(record,plan,history=bool(query or handle))
             if (not stream or v['stream']==stream) and (not query or query.casefold() in v['text'].casefold())
             and (not handle or re.search(r'(?<![a-fA-F0-9])'+re.escape(handle)+r'(?![a-fA-F0-9])',v['text'],re.I))
             and not any((actor,status,check,sheet,family)) and (not version or v['version'].startswith(version))]
    return dict(task=plan['task_id'],recent_management=updates,
                count_scope='仅计正式登记退项，近期管理指令、实印问题和待验项另核。',counts=dict(Counter(r['state']for r in rows)),items=rows,
                requirements=sources,method_feedback=([r for r in technical(record,plan['task_id']) if hit(r)] if record and not any((status,stream,actor,family,check)) else []),reference_only='原要求供定位，不能代替已保存或独审通过。')

def brief(rows):
    active=[x for x in rows if x['state'] in ('open','awaiting_recheck','recheck_required')]
    return dict(open=len(active),groups=dict(Counter(x['timing']for x in active)),
        items=[dict(id=x['id'],phase=x['timing'],state=x['state'],sheets=x['sheets'],stream=x['repair']['stream'],
            checks=x['checks'],handles=x['handles'],expected=list(dict.fromkeys(f['expected']for f in x['findings'])))for x in active],
        lookup='cad.py corrections --record 原清单.md --node 节点 --query 关键词，可用 --sheet / --handle / --stream / --actor / --status')

def current_dispatches(record,plan,*,history=False):
    """Supplement explicit cases with recent project decisions, without granting a verdict."""
    import sqlite3
    from contextlib import closing
    if not record:return []
    authors=set((plan.get('branch_assignment') or {}).get('authors',{}).values())
    if not authors:return []
    try:
        root=Path(record).resolve().parent
        lines=(root/'AGENTS.md').read_text(encoding='utf-8-sig')
        manager=re.findall(r'^- 管理：[\x60]([a-f0-9-]{36})[\x60]',lines,re.M)
        if len(manager)!=1:return []
        idx=json.loads((Path(__file__).resolve().parent.parent/'references/cad-method-index.json').read_bytes())
        path=idx['library_root']
        lib=Path(__file__).resolve().parents[2]/path[8:] if path.startswith('@skills/') else Path(path)
        cfg=json.loads((lib/'config/cad_feedback_projects.json').read_bytes())
        if not any(Path(ref).resolve()==Path(record).resolve() for project in cfg['projects'] for ref in project['records']):return []
        file=Path(cfg['queue']).resolve().parents[1]/'work/backlog-pilot/runtime/handoff-queue.sqlite'
        if not file.is_file():return []
        result=[];seen=Counter()
        with closing(sqlite3.connect(file.as_uri()+'?mode=ro',uri=True,timeout=.4)) as db:
            for seq,source,target,body,rel,ticket,transport in db.execute(
                    "SELECT seq,source,target,body,relation,ticket,transport_receipt FROM handoffs "
                    "WHERE source=? AND request_key LIKE 'cad-packet:%' AND state NOT IN ('cancelled','done') "
                    "AND body IS NOT NULL ORDER BY seq DESC LIMIT 120",(manager[0],)):
                if target not in authors or (not history and seen[target]>=2):continue
                try:
                    v=json.loads(body)['handoff_packet']; r=json.loads(rel);t=json.loads(transport)
                    if (v.get('event')!='business_request' or v.get('request_id')!=plan['task_id'] or
                        v.get('source_thread_id')!=source or v.get('target_thread_id')!=target or
                        r.get('work')!=plan['task_id'] or Path(r['scope']).resolve()!=Path(record).resolve() or
                        v.get('input_version')!=r.get('version') or not ticket or t.get('ticket')!=ticket or
                        not t.get('itemId') or not v.get('issue')):continue
                except (TypeError,KeyError,AttributeError,ValueError):continue
                seen[target]+=1
                result.append(dict(seq=seq,stream=v.get('workstream','main'),version=r['version'],
                                   state='received_only',text=v['issue'],latest=seen[target]==1))
        return result
    except (OSError,KeyError,TypeError,ValueError,sqlite3.Error):return []


def live_requirements(raw,plan):
    notes=source_notes(raw,plan['task_id'])
    # A single current plan can carry common user revisions without repeating
    # its technical task id in the heading. Never do this for ambiguous records.
    active=raw.partition('<!-- HISTORY_BEGIN -->')[0]
    if active.count('<!-- CAD_DRAWING_PLAN ')==1 and '<!-- CTX:common -->' in active:
        before,_,section=active.partition('<!-- CTX:common -->')
        keep=set(x['line']for x in notes)
        for n,line in enumerate(section.partition('<!-- /CTX -->')[0].splitlines(),before.count('\n')+1):
            t=line.strip()
            if n in keep or not t.startswith('**') or not any(s in t.split('**')[1] for s in ('用户','修订','撤销','暂缓','暂停')):continue
            notes.append(dict(id='src-'+sha(t.encode())[:12],line=n,text=t))
    return sorted(notes,key=lambda row:row['line'])


def hint(record,plan,state,raw):
    if not plan:return {}
    result=deepcopy(state.get('correction_index')) or brief(evidence_rows(plan,state.get('verified',[])))
    notes=live_requirements(raw,plan)
    if notes:
        result['source_lines']=[x['line'] for x in notes]
        result['topics']=[x['text'].split('**')[1]for x in notes if x['text'].startswith(('- **','**')) and x['text'].count('**')>=2]
    references=source_scope(record,plan['task_id'])
    if references:result['approved_ids']=[x['id']for x in references]
    old=review_refs(record,plan,notes)
    if old:result['compare_only']=[{k:t[k]for k in ('id','text','sheets','handles','state','source_line') if k in t} for t in old]
    tech=technical(record,plan['task_id'])
    if tech:result['technical']=[dict(case=t['id'][:12],rule=t['rule'],stage=t['stage'],result=t['result'])for t in tech]
    orders=current_dispatches(record,plan)
    if orders:
        result['recent_management']=[dict(seq=x['seq'],stream=x['stream'],latest=x['latest'],
            excerpt=x['text'][:205]) for x in orders]
        result['scope_note']='open 仅计正式登记退项。管理已送达要求另列，同一事项取最新有效要求，暂停优先，旧范围和草稿不能判通过。'
    result['register']='已有计划的原执行或独审用 corrections --input 登记。整批退回可用 --from-review。先核范围，--commit 写回同一计划。公共下游标 merge，局部标 local。'
    import importlib.util
    spec=importlib.util.spec_from_file_location('drawing_review_basis',Path(__file__).with_name('drawing_review_basis.py'))
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    result['review_basis']=mod.from_record(record,raw,plan['task_id'])
    result={"visual_first":mod.first_look(result["review_basis"],None,plan),**result}
    result['index_key']=key([result,notes,references])
    return result

def add(plan,root,state,issue,actor,roles):
    import cad_sheet_review as sr
    if actor not in roles.values():raise ValueError('仅本项目登记角色可登记问题')
    if issue.get('task_id')!=plan['task_id']:raise ValueError('原任务不符')
    for k in ('request_id','check_id','issue','expected','evidence','timing'):
        if not isinstance(issue.get(k),str) or not issue[k].strip():raise ValueError('缺 '+k)
    book=sheets(plan);pages=issue.get('sheets')
    if not isinstance(pages,list) or not pages or not all(isinstance(k,str) and k in book for k in pages):
        raise ValueError('需本次自绘图号')
    pages=sorted(set(pages));models={book[c]['model']for c in pages}
    handles=issue.get('handles',[])
    if not isinstance(handles,list) or not all(isinstance(h,str) and h.strip() for h in handles):raise ValueError('需真实对象标识')
    handles=sorted(set(h.strip().upper()for h in handles))
    timing=issue['timing']
    if timing not in ('local','merge'):raise ValueError('单稿修用local，共同下游用merge。改变设计源时沿原计划修上游')
    version=issue.get('version','')
    if not re.fullmatch('[0-9a-f]{64}',version):raise ValueError('缺发现问题的原保存版本')
    ev=Path(issue['evidence'])
    ev=(Path(root)/ev).resolve(strict=True)
    if not ev.is_file() or not ev.stat().st_size:raise ValueError('证据文件为空或无效')
    observed={plan['base_version']}|{v.get('version')for v in state.get('verified',[])}
    if version not in observed:
        if ev.suffix.lower()!='.json':raise ValueError('发现版本未绑定原计划或同版回执')
        doc=json.loads(ev.read_bytes())
        if version not in (doc.get('drawing_sha256'),doc.get('sha256'),doc.get('input_version')):raise ValueError('回执版本与问题不符')
    with ev.open('rb') as src:stamp=hashlib.file_digest(src,'sha256').hexdigest()
    report=dict(request_id=issue['request_id'],reporter=actor,observed=version,issue=issue['issue'],
                evidence=str(ev),sha256=stamp,input_digest=key(issue))
    ident=key([issue['check_id'],timing,pages,handles,version])
    for c in plan.get('sheet_interrupts',[]):
        for r in c.get('reports',[]):
            if r['request_id']==issue['request_id']:
                if r['input_digest']!=key(issue) or r['sha256']!=stamp:raise ValueError('同号内容或证据变化，核原要求')
                if r['reporter']==actor:return c['id']
        if c.get('scope_key')==ident:
            if c['findings'][0]['expected']!=issue['expected']:raise ValueError('同处要求冲突，沿原单明确替代')
            if c['state']=='returned_again':continue
            if c['state']!='open':raise ValueError('旧版问题已结或被替代，核新版本')
            c['reports'].append(report)
            return c['id']
    if not models or None in models:raise ValueError('图号未绑定模型')
    joint=None
    if timing=='merge':
        joint=next((r for r in plan['steps']if r.get('branch_reconcile')),None)
        if joint:
            branch=next(r for r in plan['steps'] if r.get('branch_merge'))
            if not models<=set(branch['branch_writers']):raise ValueError('跨无关统稿范围')
            model=joint['target_model']
        else:
            if len(models)!=1:raise ValueError('多模型未登记共同下游')
            model=next(iter(models))
            last=next(v for v in plan['steps']if v.get('operation')=='print' and v.get('target_model')==model)
            joint=next(v for v in plan['steps']if v['id']==last['input_from'])
    else:
        if len(models)!=1:raise ValueError('分别退原作者或登记公共项')
        model=next(iter(models))
    if not any(s.get('operation')=='print' and s.get('target_model')==model for s in plan['steps']) and joint:
        raise ValueError('缺统稿出图步骤')
    findings=[dict(code=c,issue=issue['issue'],expected=issue['expected'],check_id=issue['check_id'],handles=handles)for c in pages]
    case=sr.add_case(plan,root,state,model,pages,findings,'project',None,ident,version,after_merge=joint)
    if case.get('untracked_request'):raise ValueError('先核当前在途原命令，保留原停点')
    case.update(reports=[report],handles=handles,timing=timing,scope_key=ident,
                source_steps=[r['id']for r in plan['steps'] if r['owner']=='execution' and
                    r.get('operation') not in ('print','sheet_repair') and set(codes(r))&set(pages)])
    return case['id']

def from_review(plan,path,roles,actor):
    if actor!=roles.get('reviewer'):raise ValueError('只能由本项目原独审登记批量退修')
    path=path.resolve(strict=True);raw=path.read_bytes();doc=json.loads(raw)
    if doc.get('verdict')!='revise' or not doc.get('findings') or doc.get('task_id')!=plan['task_id']:
        raise ValueError('需原任务同一版独审退修回执和明确问题')
    if doc.get('source_thread_id',actor)!=actor:raise ValueError('退修原作者不符')
    grouped={}
    for f in doc['findings']:
        if not f.get('check_id') or not f.get('issue') or not f.get('expected'):raise ValueError('逐项给原核查点、偏差、要求')
        scope=f.get('timing','local')
        handles=sorted(set(h.upper() for h in f.get('handles',[])))
        # Collapse only an explicitly shared physical item across sheets.
        gid=key([scope,f['check_id'],handles,f['expected'],None if scope=='merge' and handles else f['code']])
        obj=grouped.setdefault(gid,dict(task_id=plan['task_id'],request_id=sha(raw)[:16]+'/'+gid[:16],
                version=doc['sha256'],check_id=f['check_id'],evidence=str(path),
                timing=scope,handles=handles,expected=f['expected'],issues=[],sheets=[]))
        if f['code'] not in obj['sheets']:obj['sheets'].append(f['code'])
        if f['issue'] not in obj['issues']:obj['issues'].append(f['issue'])
    for item in grouped.values():item['issue']=' / '.join(item.pop('issues'))
    return list(grouped.values())


def legacy(rec,args):
    """Read the original authority of projects that do not use CAD_DRAWING_PLAN."""
    import cad_feedback
    entries=[q for q in cad_feedback.load_config().get('projects',[]) if rec in [Path(x).resolve() for x in q['records']]]
    if len(entries)!=1 or args.input or args.commit:raise ValueError('需该节点的原绘图计划。旧项目新增沿原清单接口。')
    entry=entries[0];path=Path(entry['reader']);rows=[]
    if entry['adapter']=='fuqing':
        sys.path.insert(0,str(path.parents[1]))
        from cad_runtime.project_flow import read_flow
        data=read_flow(rec)[-1];task=data['scope']
        for row in data['nodes']:
            rows.append({k:row[k]for k in ('id','owner','title','state','requirement_ids','acceptance_checks','evidence','after') if k in row})
    elif entry['adapter']=='qiantingxi':
        sys.path.insert(0,str(path.parent))
        import qtx_client as qtx
        data=qtx.handoff_authority();task=data['scope_version'];rec=Path(data['checklist'])
        text=rec.read_text(encoding='utf-8-sig').splitlines()
        rows=[dict(line=n,text=text[n-1])for n in range(data['scope_line_start'],data['scope_line_end']+1) if text[n-1].strip()]
    else:raise ValueError('该节点未在当前计划登记，不能从别的节点推测')
    terms=[getattr(args,name)for name in ('query','handle','sheet','actor','status','family','stream','version','check') if getattr(args,name)]
    selected=[r for r in rows if all(v.casefold() in json.dumps(r,ensure_ascii=False).casefold()for v in terms)]
    return dict(task=task,source=str(rec),read_only=True,matched=len(selected),items=selected,
                action='只引用原项目当前范围，沿原流程新增和销项，历史结论不自动重启。')


def main(argv=None):
    import cad_drawing_plan as dp, cad_sheet_review as sr
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'cad-tianzheng-automation/scripts'))
    import cad_collaboration as collab
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--record',type=Path);ap.add_argument('--node');ap.add_argument('--merge-receipt',type=Path);ap.add_argument('--reopen',type=Path)
    for field in ('query','handle','sheet','stream','actor','status','family','version','check'):ap.add_argument('--'+field,default='')
    group=ap.add_mutually_exclusive_group()
    group.add_argument('--input',type=Path);group.add_argument('--from-review',type=Path)
    ap.add_argument('--commit',action='store_true');ap.add_argument('--bindings')
    args=ap.parse_args(argv)
    try:
        if args.from_review:args.input=args.from_review
        if args.merge_receipt:
            if args.commit or args.input or args.record:raise ValueError('合稿追溯只读，不写清单')
            result=clone_receipt(args.merge_receipt,args.reopen) if args.reopen else trace_merge(args.merge_receipt)
            result['objects']=[x for x in result['objects']if (not args.handle or args.handle.upper() in (x['handle'],x.get('source_handle'),x.get('previous_target'))) and
                    (not args.actor or args.actor==x['writer']) and (not args.stream or args.stream==x['stream'])]
            result['matched']=len(result['objects'])
            print(json.dumps(result,ensure_ascii=False));return 0
        if not args.record or not args.node:raise ValueError('请指定原清单 --record 和节点 --node')
        rec=args.record.resolve(strict=True)
        if args.commit and not args.input:raise ValueError('无输入时只读')
        from contextlib import nullcontext
        with sr.project_lock(rec.parent) if args.commit else nullcontext():
            raw=rec.read_bytes()
            plan=collab.coherent_plan(raw,args.node)
            if not plan:
                print(json.dumps(legacy(rec,args),ensure_ascii=False));return 0
            before=deepcopy(plan)
            state=dp.resume(plan,rec.parent)
            if args.input:
                import cad_feedback
                roles=cad_feedback.resolve(rec,args.bindings)['roles']
                actor=os.environ.get('CODEX_THREAD_ID')
                new_items=from_review(plan,args.from_review,roles,actor) if args.from_review else [json.loads(args.input.read_bytes())]
                ids=[]
                for issue in new_items:
                    ids.append(add(plan,rec.parent,state,issue,actor,roles))
                    state=dp.resume(plan,rec.parent)
                item=dp.plan_record(plan,rec.parent)
                state=item['context']
                if args.commit and before!=plan:
                    collab.save_record(rec,raw,before,plan,item['project_plan_line'])
                    if collab.coherent_plan(rec.read_bytes(),args.node)!=plan:raise ValueError('写回后版次不符')
            result=index(plan,state,rec,rec.read_text(encoding='utf-8-sig'),**{k:getattr(args,k)for k in ('query','handle','sheet','stream','actor','status','family','version','check')})
            if args.input:result.update(case_id=ids[0],case_ids=ids,committed=args.commit,changed=plan!=before)
            print(json.dumps(result,ensure_ascii=False))
            return 0
    except (ValueError,OSError,TypeError,KeyError,StopIteration,IndexError,AttributeError) as e:
        print(json.dumps({'error':str(e) or '原计划缺对应工序'},ensure_ascii=False));return 2
if __name__=='__main__':raise SystemExit(main())
