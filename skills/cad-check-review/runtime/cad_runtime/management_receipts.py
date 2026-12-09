"""Admission for native manager-bound sends; no CAD work or message dispatch."""
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .common import check
from .project_flow import destinations, packet

SEND_TOOL='mcp__codex_app__send_message_to_thread'


def receipt_key(event, payload):
    if event=='用户补充':
        payload={k:payload[k] for k in ('source_thread_id','source_message_id')}
    if event=='结论撤回':
        payload={k:payload[k] for k in ('node','withdrawn_evidence','candidate','sha256')}
    return hashlib.sha256(json.dumps([event,payload],ensure_ascii=False,sort_keys=True,
                                    separators=(',',':')).encode('utf-8')).hexdigest()


def was_sent(path, key):
    if not Path(path).is_file():return False
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        if not line.strip():continue
        row=json.loads(line)
        if row.get('status')=='SENT' and row.get('key')==key:return True
    return False


def send_check(checklist, state, sender_id, args, receipts):
    """Same gate for CLI preflight and native PreToolUse. Identity is runtime-owned."""
    roles=destinations(state)
    sender=next((r for r in ('执行','校审','管理') if roles[r]==sender_id),None)
    if not sender or args.get('threadId') not in roles.values():
        return {'decision':'OUT_OF_SCOPE'}
    check(args.get('hostId','local')=='local','MANAGER_HOST_MISMATCH')
    check(not (set(args)-{'threadId','hostId','prompt'}),'SEND_OVERRIDE_NOT_ALLOWED')
    try:body=json.loads(args.get('prompt',''))
    except (ValueError,TypeError):
        if args.get('threadId')!=roles['管理']:return {'decision':'OUT_OF_SCOPE'}
        raise ValueError('RAW_MANAGER_SEND_BLOCKED: 先用任务流程.py packet生成回执；普通进度、图面返修直接交执行/校审，不发管理。')
    check(isinstance(body,dict),'MANAGER_PACKET_REQUIRED')
    event=body.get('事项');payload=body.get('内容')
    if args.get('threadId')==roles['管理']:
        check(event in ('程序故障','整项结论','结论撤回','用户取舍','用户补充'),'MANAGER_EVENT_BLOCKED')
    elif event is None:return {'decision':'OUT_OF_SCOPE'}
    expected=packet(checklist,state,event,sender,payload)
    check(expected.get('threadId')==args.get('threadId') and expected.get('send') is not False,
          'NO_MANAGER_ACTION: 普通回执留原证据，不发送。')
    check(body==json.loads(expected['prompt']),
          'MANAGER_PACKET_CHANGED: 请发送packet原样生成的prompt，不夹带工程正文或旧批次。')
    key=receipt_key(event,payload)
    check(not was_sent(receipts,key),'DUPLICATE_MANAGER_RECEIPT: 此事项已有原生发送成功回执，不重复唤醒；有新事实再报。')
    return {'decision':'ALLOW','event':event,'key':key,'sender':sender,
            'threadId':expected['threadId'],'effect':'validated_not_sent',
            'delivery_id':expected.get('delivery_id'),'handoff_identity':expected.get('handoff_identity')}


def native_send_succeeded(value, target):
    """Accept only an explicit native acknowledgement, never a generated packet."""
    if isinstance(value,str):
        try:return native_send_succeeded(json.loads(value),target)
        except ValueError:return False
    if not isinstance(value,dict) or value.get('isError') is True:return False
    if value.get('threadId')==target and value.get('status') in ('sent','queued','delivered','steered'):
        return True
    # Live Codex app receipt: isError=false, text JSON containing threadId only.
    # Require the native success wrapper; a packet with a threadId is not a receipt.
    if value.get('isError') is False:
        for block in value.get('content',[]):
            if not isinstance(block,dict) or block.get('type')!='text':continue
            try:ack=json.loads(block.get('text',''))
            except (ValueError,TypeError):continue
            if isinstance(ack,dict) and ack=={'threadId':target}:return True
    if 'structuredContent' in value and native_send_succeeded(value['structuredContent'],target):return True
    return any(native_send_succeeded(c.get('text'),target) for c in value.get('content',[])
               if isinstance(c,dict) and c.get('type')=='text')


def append_receipt(path, row):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    data=(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n').encode('utf-8')
    fd=os.open(path,os.O_APPEND|os.O_CREAT|os.O_WRONLY|getattr(os,'O_BINARY',0),0o600)
    try:os.write(fd,data)
    finally:os.close(fd)


def hook(event, checklist, state, receipts):
    """Return the documented native hook output; never marks workflow complete."""
    if not str(event.get('tool_name','')).endswith('__send_message_to_thread'):return {}
    args=event.get('tool_input')
    if not isinstance(args,dict):return {}
    phase=event.get('hook_event_name')
    if phase not in ('PreToolUse','PostToolUse'):return {}
    try:
        decision=send_check(checklist,state,event.get('session_id'),args,receipts)
    except (ValueError,KeyError,OSError,TypeError) as exc:
        if phase=='PostToolUse':return {}
        return {'hookSpecificOutput':{'hookEventName':'PreToolUse',
                'permissionDecision':'deny','permissionDecisionReason':str(exc)}}
    if decision['decision']=='OUT_OF_SCOPE':return {}
    now=datetime.now(timezone.utc).isoformat()
    row={'key':decision['key'],'event':decision['event'],'sender':event.get('session_id'),
         'target':decision['threadId'],'tool_use_id':event.get('tool_use_id'),'time':now,
         'delivery_id':decision.get('delivery_id'),'handoff_identity':decision.get('handoff_identity'),
         'business_replay_on_delivery_failure':False}
    if phase=='PreToolUse':
        row.update(status='DELIVERY_ATTEMPT',issued_utc=now,
                   time_basis='native_tool_pre_hook__not_a_CAD_start')
    else:
        ack=native_send_succeeded(event.get('tool_response'),decision['threadId'])
        row.update(status='SENT' if ack else 'DELIVERY_UNCONFIRMED',caller_observed_utc=now,
                   transport_acknowledged=ack,native_started_utc=None,native_finished_utc=None,
                   recovery='none' if ack else 'reconcile_same_delivery_only__never_replay_business')
    # Observation failure cannot veto a previously accepted business action.
    try:append_receipt(receipts,row)
    except OSError:return {}
    return {}
