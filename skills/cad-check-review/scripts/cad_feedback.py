"""Shared defect -> development -> same project test -> evidence. No CAD writes or scheduler."""
import argparse, hashlib, json, os, sqlite3, sys
from contextlib import closing
from pathlib import Path
from uuid import UUID
import cad_dispatch_contract as routing

HERE=Path(__file__).resolve().parent
TOOLS=HERE.parents[1]/'cad-tianzheng-automation'/'scripts'
def read(p):return json.loads(Path(p).read_bytes())
def digest(data):return hashlib.sha256(data).hexdigest()
def encode(obj):return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf8')
def require(value,msg):
    if not value:raise ValueError(msg)
def identity(x):
    require(isinstance(x,str) and str(UUID(x))==x,'身份须为已登记的真实对话')
    return x

def load_config():
    index=read(HERE.parent/'references/cad-method-index.json')
    lib=index.get('library_root','')
    path=HERE.parents[1]/lib[len('@skills/'):] if lib.startswith('@skills/') else Path(lib)
    reg=path/'config/cad_feedback_projects.json'
    if not reg.is_file():return {}
    reg=read(reg)
    reg['developer']=read(path/'config/cad_native_task_registry.json')['tasks']['project_strategy']['thread_id']
    return reg

def current_slot(thread):
    # Only a committed swap, in the same workspace, can supersede a registered slot.
    db=Path.home()/'.codex/state_5.sqlite'
    if not db.is_file():return thread
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=3)) as conn:
        def lookup(k):
            return conn.execute('select archived,cwd,model_provider from threads where id=?',(k,)).fetchone()
        original=lookup(thread)
        if not original or not original[0]:return thread
        path=Path(os.getenv('LOCALAPPDATA',Path.home()/'AppData/Local'))/'CodexModelPicker/app-server-provider-map.json'
        info=read(path);target=info.get('committedSlotByThreadId',{}).get(thread);providers=info['providerByThreadId']
        dest=lookup(target) if target else None
        require(dest and not dest[0] and original[1]==dest[1] and thread in providers and
                providers.get(target)==dest[2],'原角色已归档，缺少同项目已生效的接续身份')
        return identity(target)

def resolve(record,bindings=None,config=None):
    record=Path(record).resolve(strict=True)
    require(record.is_file() and record.suffix.lower()=='.md','需当前项目原清单')
    cfg=load_config() if config is None else config
    registered=[r for r in cfg.get('projects',[]) if record in [Path(p).resolve()for p in r['records']]]
    require(len(registered)<=1,'清单多重归属')
    owner=cfg.get('developer');binding=None;intake=None
    if registered:
        require(not bindings,'已有项目须从原登记读取角色')
        entry=registered[0];adapter=entry['adapter'];record=Path(entry['records'][0]).resolve(strict=True)
        sys.path.insert(0,str(Path(entry['reader']).parents[1 if adapter=='fuqing' else 0]))
        if adapter=='yutangxi':
            import read_current as mod
            roles=mod.collaboration_context()['participants']
        elif adapter=='fuqing':
            from cad_runtime import project_flow as mod
            slots=mod.destinations(record.parent.parent/'当前任务状态.json')
            roles=dict(project=slots['管理'],executor=slots['执行'],reviewer=slots['校审'])
        elif adapter=='qiantingxi':
            import qtx_client as mod
            roles=mod.handoff_authority()['participants']
        else:raise ValueError('未知项目登记')
        require(Path(mod.__file__).resolve()==Path(entry['reader']).resolve(),'角色读取器与登记不符')
        name=entry['name'];intake=entry.get('technical_intake')
    else:
        sys.path.insert(0,str(TOOLS))
        from cad_collaboration import bind_roles
        if bindings:binding=Path(bindings).resolve(strict=True)
        else:
            files=[(record.parent/k).resolve() for k in ('.project-reasoning/cad-roles.json','collaboration-bindings.json','.project-reasoning/collaboration-bindings.json') if (record.parent/k).is_file()]
            require(len(set(files))==1,'需唯一的本项目协作角色绑定，沿原 --bindings 指明')
            binding=files[0]
        require(binding.is_file() and binding.is_relative_to(record.parent),'新项目先沿协作入口绑定本项目角色文件')
        roles=bind_roles(binding);obj=read(binding)
        if obj.get('shared_owner') and owner:require(obj['shared_owner']==owner,'不能覆盖本机开发角色')
        owner=owner or obj.get('shared_owner')
        name=record.parent.name
    roles={k:current_slot(identity(v)) for k,v in roles.items()}
    require(len(set(roles.values()))==len(roles),'当前角色重复')
    dev=current_slot(identity(owner))
    require(dev not in roles.values(),'开发与项目角色冲突')
    if intake:require(roles['project']==current_slot(identity(intake)),'项目管理绑定变化，停止外转')
    routing.development_route(roles,dev)
    return dict(project=name,record=str(record),bindings=str(binding) if binding else None,
        roles=roles,developer=dev,via_project=bool(intake),intake=roles['project'] if intake else dev,queue=cfg.get('queue'),action='ready',sent=False)

def writers(roles):
    return {v for k,v in roles.items() if k=='executor' or k.endswith('_executor') or k.startswith('execution-')}

def facts_of(stage,data):
    fields={'report':('request_id','version','rule','where','entry','expected','actual'),
            'fix':('change','test'),'verify':('version','result','observed')}[stage]
    require(set(data)==set(fields)|{'evidence'},'需要字段 '+','.join(fields)+',evidence')
    require(all(isinstance(data[k],str) and 0<len(data[k].strip())<=900 for k in fields),'字段为空或过长')
    if stage=='verify':require(data['result']in ('pass','fail','blocked'),'实测结论应为 pass、fail 或 blocked')
    f=Path(data['evidence']).resolve(strict=True)
    require(f.is_file() and f.stat().st_size>0,'缺少可读实证')
    with f.open('rb') as stream:sha=hashlib.file_digest(stream,'sha256').hexdigest()
    return {**data,'evidence':str(f),'sha256':sha}

def envelope(packet,path):
    step=packet['stage']
    if packet.get('via_project') and not packet.get('management_interface'):
        instruction={
          'report':'先在本项目核实。工程问题交原校审或执行；确认共用缺陷才转开发。',
          'forward':'只修共用程序和回归，不接手工程。修复结果交项目管理。',
          'fix':'管理核收方法；在原任务安全点按需交原作者实测，避免重复派工。',
          'retest':'只核当前版本。在有空档的原步骤实测，结论仅交本项目管理。',
          'verify':'管理核同版实测。通过只结本项，受阻在原项目保留。失败且属于共用问题时才转开发。'}[step]
        cmd={'report':'forward','forward':'fix','fix':'retest','retest':'verify','verify':'forward'}[step]
        if step!='verify' or packet['facts']['result']=='fail':
            data=' --input <证据JSON>' if cmd in ('fix','verify') else ''
            instruction+=f' 用 cad.py feedback {cmd} --reply "{path}"{data} --queue。'
        if step=='verify' and packet['facts']['result']=='blocked':
            instruction+=' 解阻后仍由原执行沿此回执再次 verify。'
        ticket=digest(encode([packet['source_thread_id'],packet['target_thread_id'],'cad-packet:'+packet['delivery_id']]))[:40]
        return dict(handoff_packet=packet,action=f'原队列 {ticket}，按原号领取和收口。'+instruction,record=str(path))
    command={'report':'fix','fix':'verify','verify':'fix'}[step]
    note={'report':'共用缺陷。复现、修共用入口、正反例回归，再沿原号回原项目。工程改图留原项目。',
          'fix':'原项目用当前有效版本沿原入口实测。保留已通过项，原独审按职责核对，实测证据回开发。不得恢复暂停或已取消业务。',
          'verify':'核原回执。pass 只结本缺陷。fail 继续修，blocked 保留未决，不得按通过结案。'}[step]
    if packet.get('management_interface') and step=='fix':
        note='原管理只在原单复测收发和等待接续。勿重派已送票或改工程图。'
    if step=='verify' and packet['facts']['result']=='blocked':note+=' 解阻后原执行用本回执继续 verify。'
    if step=='report':note+=' 修复JSON填写 change、test、evidence。'
    if step!='verify' or packet['facts']['result']=='fail':
        note+=f' 用 cad.py feedback {command} --reply "{path}" --input <证据JSON> --queue，按首次返回的原生参数直发。'
    if packet.get('receipt_protocol')==2:
        key=digest(encode([packet['source_thread_id'],packet['target_thread_id'],'cad-packet:'+packet['delivery_id']]))[:40]
        note=f'原队列 {key}，先按本号 take 或安全点插办，已领取则继续。验后 done 并按返回点接续。'+note
    return {'handoff_packet':packet,'action':note,'record':str(path)}

def returned_to_project(ctx,prior):
    # The original record is immutable. A routing return is not a PASS.
    if not ctx.get('queue'):return False
    db=Path(ctx['queue']).resolve().parents[1]/'work/backlog-pilot/runtime/handoff-queue.sqlite'
    if not db.is_file():return False
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=1)) as con:
        row=con.execute("SELECT state,result FROM handoffs WHERE source=? AND target=? AND request_key=?",
            (prior['source_thread_id'],ctx['developer'],'cad-packet:'+prior['delivery_id'])).fetchone()
    return bool(row and row[0]=='done' and (row[1] or '').startswith(
        'RETURN_TO_PROJECT '+ctx['roles']['project']+' '+prior['delivery_id']+' '))

def make(stage,ctx,actor,data,prior=None,*,management_interface=False):
    roles=ctx['roles'];dev=ctx['developer'];manager=roles['project']
    via=bool(ctx.get('via_project'))
    if stage in ('forward','retest'):
        legacy=(stage=='forward' and prior and not prior.get('via_project') and prior['target_thread_id']==dev and
                prior['source_thread_id'] in writers(roles)|{roles['reviewer']} and (returned_to_project(ctx,prior) or any(
                    item.get('stage')=='legacy_intake' and item.get('reply')==str(address(prior))
                    for item in routing.pending_method_replies(ctx.get('queue'),ctx['record'],manager,dev))))
        require(via and prior and actor==manager and (prior['target_thread_id']==manager or legacy)
                and not prior.get('management_interface'),'只能由收到原件的本项目管理中转')
        require(not data,'中转只沿原始证据，不得改写')
        require((stage=='forward' and (prior['stage']=='report' or prior['stage']=='verify' and prior['facts']['result']=='fail')) or (stage=='retest' and prior['stage']=='fix'),'只转初报或失败实测，或传递原修复')
        facts=prior['facts']
        require(digest(Path(facts['evidence']).read_bytes())==facts['sha256'],'原证据已变化')
    else:facts=facts_of(stage,data)
    eligible=writers(roles)|{roles['reviewer']}
    if stage=='report':
        if management_interface:
            require(actor==roles['project'],'管理接口故障须由原项目管理上报')
            import re
            require(re.search(r'management_wait|background_wait|handoff|queue|dispatch|收发|接回|等待登记|管理接口',facts['entry'],re.I),
                    '该入口只用于管理自身的收发、登记或接回程序故障')
        else:require(actor in eligible,'执行或独审报共用缺陷，管理自身收发故障加 --management-interface')
        case=digest(encode([ctx['record'],facts['request_id'],facts['version'],facts['rule'],facts['where']]))
        writer=actor if management_interface or actor in writers(roles) else roles['executor']
        info=dict(case=case,request_id=facts['request_id'],version=facts['version'],rule=facts['rule'],where=facts['where'],
                  reporter=actor,executor=writer,round=0,previous=None)
    else:
        require(prior and prior['record']==ctx['record'] and prior['roles']==roles and prior['developer']==dev,'受理后角色或工程发生变化，核原工单接续')
        info={k:prior[k]for k in ('case','request_id','version','rule','where','reporter','executor','round')}
        info['previous']=prior['delivery_id']
        management_interface=bool(prior.get('management_interface'))
        if management_interface:
            require(info['executor']==roles['project'] and info['reporter']==roles['project'],'原管理自测身份已变')
        if stage in ('forward','retest'):pass
        elif stage=='fix':
            require(not via or management_interface or prior['stage']=='forward' and prior['source_thread_id']==manager,'先由项目管理核实并中转')
            require(actor==dev and (prior['stage']=='report' or (via and prior['stage']=='forward') or prior['stage']=='verify' and prior['facts']['result']=='fail'),'仅开发可对原问题或失败实测回修')
            info['round']+=1
        else:
            if prior['stage']=='verify' and prior['facts']['result']=='blocked':
                info['round']+=1
            else:
                allowed=prior['stage']=='fix' or (via and prior['stage']=='retest' and prior['source_thread_id']==manager)
                if via and not management_interface and prior['stage']=='fix' and prior.get('via_project'):
                    allowed=False
                require(allowed,'须由管理转交实测，不能跳过修复或重复签结')
            if management_interface:require(actor==roles['project'],'管理自身接口修复由原管理复测')
            else:require(actor in (info['executor'],roles['reviewer']),'仅原执行或原独审提交实测')
            require(facts['sha256']!=prior['facts']['sha256'],'开发回归不能当项目实测')
    dst=info['executor'] if stage=='fix' else dev
    if via and not management_interface:
        dst={'report':manager,'forward':dev,'fix':manager,'retest':info['executor'],'verify':manager}[stage]
        require(actor!=dst,'不能向自身重复投递')
    packet=dict(**info,record=ctx['record'],bindings=ctx['bindings'],roles=roles,developer=dev,
                stage=stage,source_thread_id=actor,target_thread_id=dst,facts=facts,input_version=info['version'],
                event={'forward':'shared_interface_failure','retest':'shared_method_retest','report':'shared_interface_failure','fix':'shared_method_retest','verify':'shared_method_result'}[stage])
    if via and not management_interface:packet['via_project']=True
    if management_interface:packet['management_interface']=True
    if stage=='report' or prior.get('receipt_protocol')==2:packet['receipt_protocol']=2
    packet['delivery_id']='cad-method-'+digest(encode(packet))
    return packet

address=routing.method_address
load_original=routing.method_original


def save_once(path,packet):
    path.parent.mkdir(parents=True,exist_ok=True)
    require(path.resolve().is_relative_to(Path(packet['record']).parent),'回执路径越出项目')
    try:
        with path.open('xb')as stream:stream.write(encode(packet))
    except FileExistsError:
        old=load_original(path)
        require(old==packet,'同一问题同轮已登记；请沿原回执接续 '+str(path))

def deliver(packet,ctx,*,sender=None):
    address0=address(packet)
    require(load_original(address0)==packet,'原件未登记')
    if ctx.get('via_project'):
        sender_role,dest=packet['source_thread_id'],packet['target_thread_id']
        require(ctx['roles']['project'] in (sender_role,dest),'本项目技术升级须经管理，不能执行与开发直连')
    require(ctx['queue'],'当前主机未绑定交接队列')
    folder=Path(ctx['queue']).resolve(strict=True).parent
    sys.path.insert(0,str(folder))
    import cad_queue_bridge as bridge
    require(bridge.ENTRY.resolve()==Path(ctx['queue']).resolve(),'队列归属不符')
    args={'threadId':packet['target_thread_id'],'hostId':'local','prompt':encode(envelope(packet,address0)).decode()}
    return bridge.submit(dict(packet=packet,native_send_args=args),scope=ctx['record'],
                         actor=os.environ.get('CODEX_THREAD_ID'),deliver=sender)

def original_notice(ctx,ticket,facts):
    """Adopt an already received original queue task. Do not send the report again."""
    require(ctx['queue'] and not ctx['bindings'],'仅限已登记项目原生队列')
    db=Path(ctx['queue']).resolve().parents[1]/'work/backlog-pilot/runtime/handoff-queue.sqlite'
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=3)) as con:
        row=con.execute('select source,target,notice,body,request_key from handoffs where id=?',(ticket,)).fetchone()
    require(row and row[0] in ctx['roles'].values() and row[1]==ctx['developer'] and row[2]=='received','未核到本项目原生已签收回传')
    for k in ('request_id','version','where','rule'):
        require(facts.get(k) and facts[k] in row[3],'原单不含该版本或原问题 '+k)
    return dict(stage='report',delivery_id=ticket,case=digest(encode([ctx['record'],ticket])),
                roles=ctx['roles'],developer=ctx['developer'],record=ctx['record'],round=0,
                reporter=row[0],executor=row[0] if row[0] in writers(ctx['roles']) else ctx['roles']['executor'],
                **{k:facts.pop(k) for k in ('request_id','version','where','rule')})

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage',choices=['status','report','forward','fix','retest','verify'])
    p.add_argument('--input',type=Path)
    p.add_argument('--record',type=Path)
    p.add_argument('--bindings',type=Path)
    p.add_argument('--reply',type=Path)
    p.add_argument('--received',help='已签收的旧格式队列原号，仅开发首次回修')
    p.add_argument('--queue',action='store_true')
    p.add_argument('--management-interface',action='store_true',help='仅管理自身的收发、等待或接续故障')
    a=p.parse_args(argv)
    try:
        data=read(a.input) if a.input else {}
        require(not a.management_interface or a.stage=='report','仅首次由管理反馈自身接口故障时指定')
        if a.received:
            require(a.stage=='fix' and a.record and not a.reply and not a.bindings,'原生已收单只用于开发首次回修')
            ctx=resolve(a.record)
            prior=original_notice(ctx,a.received,data)
        elif a.stage in ('status','report'):
            require(a.record and not a.reply,'请指定当前原清单 --record')
            ctx=resolve(a.record,a.bindings);prior=None
        else:
            require(a.reply and not a.record and not a.bindings,'请用 --reply 指定上一环原回执，无需填写目标')
            prior=load_original(a.reply)
            ctx=resolve(prior['record'],prior['bindings'])
        if a.stage=='status':
            require(not a.queue and not a.input,'状态只读')
            history=[]
            result={**ctx, 'pending':routing.pending_method_replies(ctx['queue'],ctx['record'],os.environ.get('CODEX_THREAD_ID'),ctx['developer'],history=history),
                    'answered_rounds':history}
        else:
            require((a.stage in ('forward','retest')) == (not a.input),'转交仅用 --reply，初报、修复、实测须有 --input 证据')
            actor=os.environ.get('CODEX_THREAD_ID')
            packet=make(a.stage,ctx,actor,data,prior,management_interface=a.management_interface)
            path=address(packet)
            result=dict(stage=a.stage,case=packet['case'],packet=str(path),target=packet['target_thread_id'],sent=False)
            if a.queue:
                save_once(path,packet)
                result.update(deliver(packet,ctx))
            else:result['status']='preview_only'
        print(json.dumps(result,ensure_ascii=False))
        return 0
    except (ValueError,KeyError,OSError,RuntimeError,ImportError,TypeError,sqlite3.Error) as exc:
        print(json.dumps(dict(status='check_input_or_original_receipt',reason=str(exc)[:480],sent=False),ensure_ascii=False))
        return 2

if __name__=='__main__':raise SystemExit(main())
