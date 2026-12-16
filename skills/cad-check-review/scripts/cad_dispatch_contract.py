"""Pure CAD handoff routing and receipt timing; never sends or controls CAD.

Callers supply authoritative participants and create ONE timeline per
(request_id, input_version, owner), then reuse it for all observations.
Local evidence verification may reuse a bounded file-identity cache; routing makes no external calls.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from functools import lru_cache
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import sys
import time
import uuid

_CLOCK_INSTANCE = uuid.uuid4().hex
from collections.abc import Mapping


def _thread(participants, role):
    value = participants.get(role)
    if isinstance(value, Mapping):
        value = value.get("thread_id") or value.get("target_thread_id")
    return value if isinstance(value, str) and value.strip() else None


def _first(data, names):
    for name in names:
        if name in data and data[name] is not None:
            return data[name]
    return None


def _suggestion(finding):
    return finding.get("suggestion_only") is True or any(
        finding.get(key) == "suggestion_only" for key in ("kind", "type", "disposition")
    )


def _checks_by_id(checks):
    if isinstance(checks, Mapping):
        if "check_id" in checks:
            checks = [checks]
        else:
            return {str(key): (dict(value, check_id=key) if isinstance(value, Mapping)
                               else {"check_id": key, "expected_state": value})
                    for key, value in checks.items()}
    return {str(item["check_id"]): item for item in (checks or [])
            if isinstance(item, Mapping) and item.get("check_id") is not None}


def project_intake(manager):
    """Only registered local projects opt in. Never infer a developer from a title."""
    if not manager:return False
    from pathlib import Path
    directory=Path(__file__).resolve().parents[1]
    index=directory/'references/cad-method-index.json'
    if not index.is_file():return False
    lib=json.loads(index.read_bytes()).get('library_root','')
    root=directory.parent/lib[len('@skills/'):] if lib.startswith('@skills/') else Path(lib)
    reg=root/'config/cad_feedback_projects.json'
    if not reg.is_file():return False
    return any(r.get('technical_intake')==manager for r in json.loads(reg.read_bytes()).get('projects',[]))

def route_event(event, participants, *, findings=None, original_checks=None, scope_version=None,
                result_scope=None):
    """Return a decision only. Invalid defect items are rejected individually.

    A defect carries check_id, expected_state and actual_deviation (or actual_state).
    Its expected state must equal the original check's expected_state/required_state.
    Suggestions are recorded without a target or a user-choice request.
    """
    if not isinstance(participants, Mapping):
        raise ValueError("participants must be the caller's authoritative role mapping")
    result = {"event": event, "target_thread_id": None,
              "disposition": "record_only", "reason": ""}
    routes = {
        "business_request": ("executor",),
        "execution_result": ("reviewer", "origin"),
        "execution_question": ("reviewer",),
        "review_instruction": ("executor",),
        "review_defect": ("executor",),
        "review_complete": ("project", "origin"),
        "research_terminal": ("origin", "research"),
        "needs_user_choice": ("project",),
        "scope_change": ("project",),
        "shared_interface_failure": (("project",) if event=="shared_interface_failure" and project_intake(_thread(participants,"project")) else ("shared_owner",)),
    }
    # Older callers may already label an unresolved drafting question a user choice.
    # With separate roles, the reviewer first inspects the actual drawing.
    origin = _thread(participants, "origin")
    reviewer = _thread(participants, "reviewer")
    if event == "needs_user_choice" and origin and origin == _thread(participants, "executor") and reviewer and reviewer != origin:
        routes[event] = ("reviewer",)
    # These are management observations. An actual scope change, failure or
    # business request still uses its ordinary scoped route.
    local_actions = {
        "shared_method_update": "read_on_next_use",
        "owner_callback_pending": "await_existing_callback",
        "owner_callback_overdue": "inspect_existing_receipt_once",
    }
    if event in local_actions:
        result.update(local_action=local_actions[event], reason="No additional thread dispatch")
        return result
    if event in ("ordinary_progress", "technical_success", "suggestion_only",
                 "item_pass", "no_change", "duplicate_receipt"):
        result["reason"] = "record locally; no handoff or pending answer"
        return result
    # Legacy callers use review_complete for a whole review. Callers that distinguish
    # individual checks explicitly scope it; an item must never be escalated as a batch.
    if event == "review_complete" and result_scope is not None:
        if result_scope != "batch" or not reviewer or origin != reviewer:
            result["reason"] = "only the reviewer's consolidated batch result goes to the project"
            return result
    if event not in routes:
        result.update(disposition="rejected", reason="unsupported event; no route inferred")
        return result
    if event == "review_defect":
        checks = _checks_by_id(original_checks)
        accepted, rejected, suggestions = [], [], []
        for finding in findings or []:
            if not isinstance(finding, Mapping):
                rejected.append({"finding": finding, "reason": "finding must be an object"})
                continue
            if _suggestion(finding):
                suggestions.append(deepcopy(finding))
                continue
            check_id = finding.get("check_id")
            check = checks.get(str(check_id)) if check_id is not None else None
            expected = _first(finding, ("expected_state", "required_state", "original_expected_state"))
            baseline = _first(check or {}, ("expected_state", "required_state", "original_expected_state"))
            actual = _first(finding, ("actual_deviation", "deviation", "actual_state"))
            reason = None
            if not check:
                reason = "check_id is absent from original_checks"
            elif baseline is None or baseline == "" or expected is None or expected != baseline:
                reason = "expected state must match the existing original check"
            elif actual is None or actual == "" or actual == expected:
                reason = "actual deviation is missing or does not differ from expected state"
            elif scope_version is not None and any(
                item.get("scope_version") is not None and item["scope_version"] != scope_version
                for item in (finding, check)
            ):
                reason = "scope_version conflicts with the caller's current scope"
            if reason:
                rejected.append({"finding": deepcopy(finding), "reason": reason})
            else:
                accepted.append(deepcopy(finding))
        result.update(findings=accepted, rejected_findings=rejected, suggestions=suggestions)
        if not accepted:
            result.update(disposition="rejected" if rejected else "record_only",
                          reason="no original-check-backed defect to dispatch; no pending answer added")
            return result
    for role in routes[event]:
        target = _thread(participants, role)
        if target:
            result.update(target_thread_id=target, disposition="dispatch",
                          reason="direct handoff to caller-supplied " + role)
            return result
    result.update(disposition="unroutable", reason="required participant missing; no role or approval inferred")
    return result


DEVELOPMENT_FEEDBACK = '工程返修、成册与交付留原项目。发现共用程序、做法库或验收规则缺陷，沿原单回开发，带版本、图位/对象、实际入口、预期、实测和已有证据。开发复现修复、正反例回归，交原项目在用版复验。'
ROLE_WORK = {
    "project":"管理转达原要求、范围与版本优先级，确认送达即结束本次派单。脚本、参数、供体与改图归执行，逐图检查、返修和复验由执行与独审直接闭环，全量重查沿用同一分工。管理按回传处理原团队解决不了的问题、需要判断的事项和已独审的最终成果。",
    "executor":"执行负责范围内的方案、脚本、公式和参数。保存重开后自检同版实印、真实控制、字线归属与影响页；同页发现另列。技术失败返回本件修复，其他已核图位继续。只把确需判断的冲突交审。",
    "reviewer":"优先独立看用户原话、同址母样及当前整页，试行六成精力用于图面阅读与审美。先记录识读困难和内容偏差，后对执行自检。报图号、位置、影响和期望效果，公式、夹点、脚本和实现由执行处理。证据不足或设计冲突交管理。",
}


def method_address(p):
    from pathlib import Path
    return Path(p['record']).parent/'.project-reasoning'/'cad-feedback'/p['case']/(str(p['round'])+'-'+p['stage']+'.json')


def method_original(path):
    from pathlib import Path
    path=Path(path).resolve(strict=True)
    packet=json.loads(path.read_bytes())
    original=packet.pop('delivery_id')
    content=json.dumps(packet,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf8')
    if path!=method_address(packet).resolve() or original!='cad-method-'+hashlib.sha256(content).hexdigest():
        raise ValueError('原回执被替换或路径错配')
    packet['delivery_id']=original
    return packet


def _matched_method_result(con, fix):
    """A completed queue record drops its body. The original project receipt survives."""
    from pathlib import Path
    if not fix.get('delivery_id') or not fix.get('case'):
        return None
    try:
        # Read the original once, then look up that single return, including cleared rows.
        if method_original(method_address(fix))!=fix:return None
        trial=method_original(method_address({**fix, 'stage':'verify'}))
        target=fix['roles']['project'] if fix.get('via_project') else fix['developer']
        if (trial.get('stage')!='verify' or trial.get('previous')!=fix['delivery_id'] or
            trial.get('target_thread_id')!=target or trial.get('source_thread_id') not in
            (fix['executor'],fix['roles']['reviewer']) or
            any(trial.get(k)!=fix.get(k) for k in
                ('request_id','case','record','round','version','roles','executor','developer'))):
            return None
        row=con.execute("SELECT id,state,body FROM handoffs WHERE target=? AND source=? "
                        "AND request_key=? AND state!='cancelled'",
                        (target,trial['source_thread_id'],'cad-packet:'+trial['delivery_id'])).fetchone()
        if not row:return None
        key,state,body=row
        if body and json.loads(body).get('handoff_packet')!=trial:return None
        if not body and state not in ('done','returning'):return None
        facts=trial['facts']
        if facts['result'] not in ('pass','fail','blocked'):return None
        with Path(facts['evidence']).open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=facts['sha256']:return None
        return dict(id=key,state=state,result=facts['result'],evidence=facts['evidence'],sha256=facts['sha256'])
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def pending_method_replies(queue_path, record, actor, owner, *, history=None):
    """Only a same-project technical receipt is returned. Never consume or advance the queue."""
    import sqlite3
    from pathlib import Path
    from contextlib import closing
    if not actor or not owner or not queue_path:return []
    db=Path(queue_path).resolve().parents[1]/'work/backlog-pilot/runtime/handoff-queue.sqlite'
    if not db.is_file():return []
    pending=[]
    try:
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=.25)) as con:
            # Already delivered through the former direct route. Show to the manager
            # on normal read only. Never transfer ownership of the original queue item.
            mediated=project_intake(actor)
            if mediated:
                for key,body in con.execute("SELECT id,body FROM handoffs WHERE target=? AND state='waiting' AND request_key LIKE 'cad-packet:cad-method-%'",(owner,)):
                    try:
                        original=json.loads(body);q=original['handoff_packet']
                        if (q['roles'].get('project')!=actor or q['record']!=str(Path(record).resolve()) or
                            q.get('via_project') or q.get('management_interface') or q['target_thread_id']!=owner or
                            not (q['stage']=='report' or (q['stage']=='verify' and q['facts']['result']=='fail'))):continue
                        forwarded=Path(original['record']).with_name(str(q['round'])+'-forward.json')
                        if not forwarded.exists():
                            pending.append(dict(stage='legacy_intake',old_receipt=key,work=q['request_id'],reply=original['record'],
                              next='原单旧路由问题，项目管理先判定。仅共用程序缺陷由管理执行 cad.py feedback forward --reply "'+original['record']+'" --queue；不领取旧开发票，不重发绘图任务。'))
                    except (OSError, ValueError, TypeError, KeyError, AttributeError):
                        continue  # An unreadable unrelated developer row cannot identify this project.
            for item,state,source,body in con.execute(
                  "select id,state,source,body from handoffs where target=? and state not in ('done','cancelled') "
                  "and request_key like 'cad-packet:cad-method-%' order by seq",(actor,)):
                try:
                    env=json.loads(body);p=env['handoff_packet']
                    if (p['target_thread_id']!=actor or p['source_thread_id']!=source or
                        owner!=p.get('developer') or (owner not in (actor,source) and not (
                            p.get('via_project') and p.get('roles',{}).get('project') in (actor,source) and
                            actor in p['roles'].values() and source in p['roles'].values())) or
                        Path(p['record']).resolve()!=Path(record).resolve()):continue
                    action='同单安全点先按原号领取，已受理继续原步。'+env['action']
                    followup=None
                    if p['stage']=='retest' or (p['stage']=='fix' and not p.get('via_project')):
                        followup=_matched_method_result(con,p)
                        if followup and followup['state']=='done':
                            # Only this test round was handled. No engineering approval or auto-retry.
                            if history is not None:
                                history.append(dict(id=item,work=p['request_id'],stage=p['stage'],
                                                    round=p['round'],followup=followup))
                            continue
                        if followup:
                            action='已有同号同轮实测。按原号核回执并补登记，勿重跑、勿重发。'
                            if followup['result']=='blocked':action='已有阻塞回执，按原点等解阻，不作通过。'
                    pending.append(dict(id=item,state=state,work=p['request_id'],stage=p['stage'],
                                        reply=env['record'],next=action,**({'followup':followup} if followup else {})))
                except (OSError, ValueError, TypeError, KeyError, AttributeError):
                    pending.append(dict(id=item,state=state,next='本条原件待核，保留其余已核回执。勿重投。'))
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error):
        return [dict(next='技术回执待核，沿原队列查到件。勿重投。')]
    return pending


def feedback_hint(record,bindings=None):
    # A short, role-aware instruction, not a notification on every read.
    import json
    from pathlib import Path
    methods=Path(__file__).resolve().parents[1]
    lib=json.loads((methods/'references/cad-method-index.json').read_bytes()).get('library_root','')
    root=methods.parent/lib[len('@skills/'):] if lib.startswith('@skills/') else Path(lib)
    registry=root/'config/cad_native_task_registry.json'
    owner=None
    if registry.is_file():
        owner=json.loads(registry.read_bytes()).get('tasks',{}).get('project_strategy',{}).get('thread_id')
    if bindings and not Path(bindings).is_file():bindings=None
    registry2=root/'config/cad_feedback_projects.json'
    notices=[]; intake=None
    if registry2.is_file():
        settings=json.loads(registry2.read_bytes())
        intake=next((p.get('technical_intake') for p in settings.get('projects',[])
                     if Path(record).resolve() in [Path(n).resolve() for n in p['records']]),None)
        notices=pending_method_replies(settings.get('queue'),record,os.environ.get('CODEX_THREAD_ID'),owner)
    bind=(' --bindings "' + str(Path(bindings).resolve()) + '"') if bindings else ''
    return dict(event='shared_interface_failure',target_thread_id=intake or owner,**({'pending':notices}if notices else {}),
                correction_lookup='cad.py corrections --record "' + str(Path(record).resolve()) + '" --node <当前节点> --query <关键词>',
                report='cad.py feedback report --record "' + str(Path(record).resolve()) + '"'+bind+' --input <缺陷JSON> --queue',
                rule='执行与独审的共用缺陷和复验均交原项目管理。由管理核实后以 feedback forward 转开发。' if intake else '执行或独审发现共用缺陷直接交开发，按首次原生回执发送。普通返修留项目。修复回原执行实测，沿原号回报。')


def development_route(participants,owner):
    """Only the technical return address; creates no work and sends nothing."""
    if not owner:return None
    business={_thread(participants,k) for k in ("executor","reviewer","project")}
    if not isinstance(owner,str) or not owner.strip() or owner in business:raise ValueError("CAD_SHARED_OWNER_CONFLICT")
    receipt=route_event("shared_interface_failure",dict(participants,shared_owner=owner))
    return dict(event=receipt["event"],target_thread_id=receipt["target_thread_id"],
                when=('执行与独审先报原项目管理。工程问题在项目内处理，管理核实共用程序问题后用 feedback forward 转开发。开发修复回原管理，不直接派现场。' if receipt['target_thread_id']==participants.get('project') else DEVELOPMENT_FEEDBACK),engineering_owner=_thread(participants,"project"),
                action="report_shared_defect_only",delivery="not_sent")


def require_design_choice(question, options, reason, evidence, missing_basis=None):
    """A reviewer names the decision, alternatives, unresolved basis and original evidence."""
    if not (isinstance(question, str) and question.strip() and isinstance(reason, str)
            and reason.strip() and evidence and (
                isinstance(options, (list, tuple)) and all(isinstance(v, str) and v.strip() for v in options)
                and len({v.strip() for v in options}) >= 2
                or isinstance(missing_basis, str) and bool(missing_basis.strip()) and not options)):
        raise ValueError("REAL_USER_DESIGN_DECISION_REQUIRED: question, distinct alternatives, conflicting basis and evidence")


def route_role_event(event, participants, *, choice=None, final_owner="reviewer", review_conclusion="", remaining_work=None, **options):
    """Production routing for role-aware callers. Legacy packet replay uses route_event."""
    origin = _thread(participants, "origin")
    allowed = {"business_request": ("project",), "execution_question": ("executor",),
               "execution_result": ("executor",), "review_instruction": ("reviewer",),
               "review_defect": ("reviewer",), "review_complete": ("reviewer",),
               "needs_user_choice": ("executor", "reviewer"), "batch_delivery": ("executor",)}
    if event in allowed and (not origin or origin not in {_thread(participants, r) for r in allowed[event]}):
        raise ValueError("HANDOFF_ORIGIN_ROLE_MISMATCH")
    if event == "needs_user_choice" and origin == _thread(participants, "reviewer"):
        c = choice or {}
        require_design_choice(c.get("question"), c.get("options"), c.get("reason"), c.get("evidence"), c.get("missing_basis"))
    if final_owner not in ("executor", "reviewer"):
        raise ValueError("UNKNOWN_BATCH_DELIVERY_ROLE")
    if event == "batch_delivery":
        if final_owner != "executor":
            raise ValueError("BATCH_DELIVERY_OWNER_MISMATCH")
        return {"event":event, "target_thread_id":participants["project"], "disposition":"dispatch",
                "reason":"executor delivers consolidated independently reviewed batch"}
    if event == "review_complete" and not options.get("result_scope"):
        options["result_scope"] = "item"
    decision = route_event(event, participants, **options)
    if event == "review_complete" and options.get("result_scope") == "batch" and final_owner == "executor":
        decision.update(target_thread_id=participants["executor"], reason="return independent batch review to designated deliverer")
    if event=="review_complete" and (remaining_work is not None or review_conclusion):
        next_step=reviewed_next_step(review_conclusion,participants,remaining_work)
        if next_step:
            decision["review_continuation"]=next_step
    return decision


def reviewed_next_step(conclusion, roles, remaining=None, *, accepted_turn=None, running=False):
    """A receipt closes its reviewed scope. Only an explicit next step can be dispatched."""
    if remaining is None:
        import re
        wording=re.sub(r"(?:无|没有|不再有)(?:其他|任何|剩余)?(?:待核|待裁决)(?:事项|项)?|(?:待核|待裁决)(?:事项|项)?(?:为零|已全部销项|已清零)", "", str(conclusion))
        if not re.search(r"待核|待项目确认|仍待|尚待|尚须|仍需|待裁决|原单未完：|下一步：",wording):
            return None
        remaining={"kind":"execute","next_step":"沿原单核对校审所列未决项与当前清单，执行有依据的下一项；缺依据时将点位、已有证据、所需判断及答后动作直接送原项目管理。"}

    if not isinstance(remaining,dict) or not remaining.get("next_step"):
        raise ValueError("阶段续办缺少具体下一步")
    kind=remaining.get("kind","execute")
    if kind not in ("execute","decision"):
        raise ValueError("阶段续办类别无效")
    owner=roles["project"] if kind=="decision" else roles["executor"]
    if kind=="decision" and not (remaining.get("evidence") and remaining.get("question")):
        raise ValueError("待决事件需具体疑问与工程依据")
    action=("accepted" if accepted_turn else "merge_at_safe_point" if running else
            "send_decision" if kind=="decision" else "dispatch_original_executor")
    return {"action":action,"owner":owner,"next_step":remaining["next_step"],
            "next_event":None if accepted_turn else ("needs_user_choice" if kind=="decision" else "business_request"),
            "on_completion":remaining.get("on_completion"),"question":remaining.get("question"),
            "evidence":remaining.get("evidence"),"accepted_turn":accepted_turn,
            "whole_order_complete":False,"repeat_reviewed_scope":False}


def _utc(value=None):
    if value is None:
        parsed = datetime.now(timezone.utc)
    elif isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("timestamp must be an ISO-8601 timestamp with timezone") from exc
    else:
        raise ValueError("timestamp must be an ISO-8601 timestamp with timezone")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("naive timestamps are ambiguous; include Z or a UTC offset")
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _identity(value, name):
    if value is None or value == "" or isinstance(value, (Mapping, list, bool)):
        raise ValueError(name + " must be a nonempty scalar identity")
    return value


def new_timeline(request_id, origin_thread_id, owner, input_version, sequence=None, issued_utc=None):
    """Create once, retain the returned dict, and observe repeatedly without reissuing.

    Wall-clock fields are UTC. Elapsed values only use monotonic clocks, never
    timestamp subtraction. caller_issued_monotonic_ns must stay with this timeline
    in the same caller PID; do not invent it when reading a legacy timeline.
    """
    return {
        "request_id": _identity(request_id, "request_id"),
        "origin_thread_id": (_identity(origin_thread_id, "origin_thread_id")
                             if origin_thread_id is not None else None),
        "owner": _identity(owner, "owner"),
        "input_version": _identity(input_version, "input_version"),
        "sequence": sequence,
        "issued_utc": _utc(issued_utc),
        "native_accepted_utc": None, "native_started_utc": None,
        "native_finished_utc": None, "native_saved_utc": None,
        "caller_observed_utc": None,
        "native_elapsed_monotonic_ms": None, "caller_elapsed_monotonic_ms": None,
        "caller_issued_monotonic_ns": time.monotonic_ns(),
        "caller_clock_pid": os.getpid(),
        "caller_clock_instance": _CLOCK_INSTANCE,
        "identity_verification": "identity_unverified_by_receipt",
        "identity_unverified_by_receipt": True,
    }


_NATIVE_TIMES = {
    "native_accepted_utc": ("native_accepted_utc", "native_accepted_at_utc", "native_accepted_at", "native_accepted"),
    "native_started_utc": ("native_started_utc", "native_started_at_utc", "native_started_at", "native_started"),
    "native_finished_utc": ("native_finished_utc", "native_finished_at_utc", "native_finished_at", "native_finished", "native_completed_utc"),
    "native_saved_utc": ("native_saved_utc", "native_saved_at_utc", "native_saved_at", "native_saved"),
}


def observe_timeline(timeline, native_receipt, observed_utc=None):
    """Merge matching actual native fields; raise ValueError on explicit mismatch.

    Identity-free old receipts remain usable and visibly unverified. Missing
    native fields remain null (or retain an earlier actual observation). Generic
    finish/save/mtime/COM-return fields are deliberately not native aliases.
    """
    if not isinstance(timeline, Mapping) or not isinstance(native_receipt, Mapping):
        raise ValueError("timeline and native_receipt must be objects")
    identity_present = []
    for key in ("request_id", "input_version", "owner"):
        _identity(timeline.get(key), "timeline." + key)
        receipt_value = _first(native_receipt, (key, "native_" + key))
        if receipt_value is not None:
            if receipt_value != timeline[key]:
                raise ValueError(key + " mismatch; stale or foreign receipt was not merged")
            identity_present.append(key)
        # If both aliases exist, neither may hide a conflicting identity.
        for alias in (key, "native_" + key):
            if native_receipt.get(alias) is not None and native_receipt[alias] != timeline[key]:
                raise ValueError(alias + " mismatch; receipt was not merged")
    result = deepcopy(dict(timeline))
    result["issued_utc"] = _utc(timeline["issued_utc"]) if timeline.get("issued_utc") is not None else None
    for field, aliases in _NATIVE_TIMES.items():
        result.setdefault(field, None)
        # Legacy receipts sometimes use bare native_saved/native_started as
        # booleans. A state flag is not a timestamp and must not create one.
        timestamp_values = {key: value for key, value in native_receipt.items()
                            if key not in ("native_accepted", "native_started", "native_finished", "native_saved")
                            or isinstance(value, (str, datetime))}
        value = _first(timestamp_values, aliases)
        if value is not None:
            result[field] = _utc(value)
    native_elapsed = _first(native_receipt, ("native_elapsed_monotonic_ms", "native_elapsed_monotonic_milliseconds"))
    result.setdefault("native_elapsed_monotonic_ms", None)
    if native_elapsed is not None:
        if isinstance(native_elapsed, bool) or not isinstance(native_elapsed, (float, int)) or not math.isfinite(native_elapsed) or native_elapsed < 0:
            raise ValueError("native monotonic elapsed must be a finite nonnegative number")
        result["native_elapsed_monotonic_ms"] = native_elapsed
    result["caller_observed_utc"] = _utc(observed_utc)
    issued_mono = timeline.get("caller_issued_monotonic_ns")
    result["caller_elapsed_monotonic_ms"] = timeline.get("caller_elapsed_monotonic_ms")
    if (timeline.get("caller_clock_pid") == os.getpid()
            and timeline.get("caller_clock_instance") == _CLOCK_INSTANCE
            and isinstance(issued_mono, int) and not isinstance(issued_mono, bool)):
        elapsed_ns = time.monotonic_ns() - issued_mono
        if elapsed_ns >= 0:
            result["caller_elapsed_monotonic_ms"] = elapsed_ns / 1_000_000
    result["identity_unverified_by_receipt"] = len(identity_present) != 3
    result["identity_verification"] = ("identity_unverified_by_receipt"
                                       if len(identity_present) != 3 else "verified")
    return result


def review_intake(event, unit):
    """Classify what is being asked of the reviewer, before duplicate-wake comparison."""
    unit = unit if isinstance(unit, Mapping) else {}
    def has_text(key):
        return isinstance(unit.get(key),str) and bool(unit[key].strip())
    if event in ("execution_question", "needs_user_choice"):
        basis=unit.get("basis")
        has_basis=(isinstance(basis,str) and bool(basis.strip()) or
                   isinstance(basis,(list,tuple)) and bool(basis) and all(isinstance(p,str) and p.strip() for p in basis))
        if (has_text("question") and has_text("conflict") and has_basis and unit["conflict"].strip()!=unit["question"].strip()
                and unit.get("task")=="interpret_evidence" and not unit.get("production_step")):
            if any(phrase in unit["question"] for phrase in ("代判新剖位方向","替我定剖位","代定生产坐标","请给生产坐标","逐步确认试排")):
                return {"action":"continue_execution","next":"所求为实施方案或生产参数，由执行完成。"}
            return {"action":"technical_question","next":"仅判已核依据的具体冲突，不签认工作稿；执行继续其余工序。"}
        return {"action":"continue_execution","next":"已有依据可定的选位、参数和可写入成果由执行完成。真有依据冲突时附已查出处和具体待判点。"}
    if event=="execution_result":
        if (has_text("scope") and unit.get("open_in_scope")==[] and has_text("self_check")
                and unit.get("dwg") and (unit.get("views") or unit.get("plot_receipts"))):
            report=unit.get("execution_self_check")
            if isinstance(report,dict) and (report.get("technical_findings") or report.get("unverified")):
                return {"action":"continue_execution","next":"先修本范围自检未过项或补齐本版证据，保留其它已核图位。"}
            return {"action":"review_unit","next":"独审先看原话、原图及整页，判可读性、主次和应有内容，再查执行自检。具体排法由执行负责。其余图位继续。"}
        return {"action":"continue_execution","next":"只补本图位未完成的关联修改、原生读回、必要图面快看和保存。其他图位可独立送审。"}
    raise ValueError("Unsupported execution review intake")


def _digest_id(value):
    return isinstance(value,str) and len(value)==64 and all(c in "0123456789abcdef" for c in value.lower())


@lru_cache(maxsize=1)
def saved_files():
    # Production clients import this module from a file outside their own package.
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("_cad_saved_files",Path(__file__).with_name("cad_saved_file.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def handoff_review_stage(context, result_scope=None):
    stage=context.get("stage")
    if result_scope=="final" or (stage is None and result_scope=="batch"):
        return "final"
    if stage not in ("intermediate","final"): raise ValueError("Unknown review stage")
    return stage


def _view_input(value):
    from pathlib import Path
    if "current" in value:return value
    path=Path(value["path"])
    if not path.is_absolute() or not _digest_id(value.get("sha256")):
        raise ValueError("Expected an absolute view-context path and SHA-256")
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=value["sha256"].lower():
        raise ValueError("View context changed")
    return json.loads(raw)


def saved_batch_changes(receipts, before, after, *, source_path=None, target_path=None):
    """Read the existing SaveAs chain; native handles are leads, never proof of full viewport coverage."""
    from pathlib import Path
    import re
    handles=set()
    archives=0
    known=True
    version=before
    saved_path=Path(source_path).resolve() if source_path else None
    versions=set()
    try:
        if not _digest_id(before) or not _digest_id(after) or not isinstance(receipts,list) or not receipts:
            raise ValueError("保存链缺版本或回执")
        for pointer in receipts:
            if isinstance(pointer,dict):
                batch=_view_input(pointer)
            else:
                path=Path(pointer)
                if not path.is_absolute() or path.suffix.lower()!=".json": raise ValueError("需要原批次回执")
                batch=json.loads(path.read_bytes())
            if batch["status"]!="BATCH_RECEIPTS_COMPLETE" or batch["input_version"]!=version:
                raise ValueError("原批次未完成或父版不同")
            for row in batch["completed"]:
                if row["state"]!="RECEIPTED" or row["input_sha256"]!=version:
                    raise ValueError("原命令或输入版本不连续")
                input_path=Path(row["input"])
                if not input_path.is_absolute() or input_path.suffix.lower()!=".dwg":
                    raise ValueError("原保存稿路径不完整")
                input_path=input_path.resolve()
                if saved_path is not None and input_path!=saved_path:
                    raise ValueError("中途切换了工作稿")
                saved_path=input_path
                versions.add(input_path)
                if "saved_version" not in row: continue
                point=row["saved_version"]
                path=Path(point["path"])
                if (row.get("kind")=="switch" or not path.is_absolute() or path.suffix.lower()!=".dwg"
                        or not _digest_id(point["sha256"]) or path.resolve() in versions):
                    raise ValueError("缺独立的另存版本")
                archives+=1
                version=point["sha256"]
                saved_path=path.resolve()
                versions.add(saved_path)
                changes=row.get("changed_objects")
                if not isinstance(changes,dict) or not changes:
                    known=False
                    continue
                for role,values in changes.items():
                    if role=="handle": values=[values]
                    if role not in ("handle","handles","created","updated","erased") or not isinstance(values,list):
                        known=False
                        continue
                    for handle in values:
                        if isinstance(handle,str) and re.fullmatch(r"[0-9a-fA-F]+",handle):
                            handles.add(handle.upper())
                        else: known=False
            if (batch["saved_version"]["sha256"]!=version or
                    (saved_path is not None and Path(batch["saved_version"]["path"]).resolve()!=saved_path)):
                raise ValueError("批次末版不符")
        if version!=after or not archives or (target_path and Path(target_path).resolve()!=saved_path):
            raise ValueError("没有衔接到当前另存稿")
    except (OSError,KeyError,TypeError,ValueError) as exc:
        return {"status":"unresolved","reason":str(exc),"changed_objects":[]}
    return {"status":"linked","archives":archives,"changed_objects":sorted(handles),"handles_reported":known and bool(handles)}


def _native_vector_difference(before, after):
    """Read the visible relationships in already saved native inventories."""
    def collect(report):
        objects, membership = {}, {}
        for row in report["model"]:
            handle = row["h"]
            objects[handle] = {field: value for field, value in row.items() if field != "visible"}
            for view in row.get("visible", ()):
                membership.setdefault(view, set()).add(handle)
        for sheet in report["sheets"]:
            view = sheet["code"]
            for row in sheet.get("content", ()):
                handle = row.get("h")
                if not handle:
                    continue
                objects.setdefault(handle, row)
                membership.setdefault(view, set()).add(handle)
        return objects, membership

    older, old_views = collect(before)
    newer, new_views = collect(after)
    changed = {}
    for key in sorted(older.keys() | newer.keys()):
        old, new = older.get(key), newer.get(key)
        if old == new:
            continue
        if old is None or new is None:
            changed[key] = {"state": "appeared_in_inventory" if old is None else "absent_from_inventory"}
        else:
            changed[key] = {"state": "properties_changed",
                            "fields": sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))}
    affected, members = {}, {}
    for view in old_views.keys() | new_views.keys():
        was, is_now = old_views.get(view, set()), new_views.get(view, set())
        members[view] = was | is_now
        affected[view] = (members[view] & changed.keys()) | (was ^ is_now)
    old_scales = {(sheet["code"], view["h"]): view["scale"]
                  for sheet in before["sheets"] for view in sheet.get("viewports", ())
                  if view.get("h") and type(view.get("scale")) in (int, float)
                  and math.isfinite(view["scale"]) and view["scale"] > 0}
    new_scales = {(sheet["code"], view["h"]): view["scale"]
                  for sheet in after["sheets"] for view in sheet.get("viewports", ())
                  if view.get("h") and type(view.get("scale")) in (int, float)
                  and math.isfinite(view["scale"]) and view["scale"] > 0}
    scale_changes = []
    for (view, handle) in sorted(old_scales.keys() & new_scales.keys()):
        old_scale, new_scale = old_scales[(view, handle)], new_scales[(view, handle)]
        if not math.isclose(old_scale, new_scale, rel_tol=1e-9):
            scale_changes.append(dict(view=view, viewport=handle, before=old_scale, after=new_scale))
            affected.setdefault(view, set()).add(handle)
    return changed, affected, members, scale_changes


def _vector_impact(current, previous, now, prior, delta, archive_handles=()):
    """Use current and retired bindings, including objects entering or leaving a view."""
    def visible(sheet):
        data = sheet.get("visible")
        return data if isinstance(data, dict) else {}

    observed_changes, observed_equal = set(), set()
    view_changes = {}
    for name in now.keys() & prior.keys():
        if not isinstance(prior[name].get("visible"),dict) or not isinstance(now[name].get("visible"),dict):
            continue  # An omitted inventory is not an observed removal.
        before, after = visible(prior[name]), visible(now[name])
        shared = before.keys() & after.keys()
        modified = {key for key in shared if before[key] != after[key]}
        observed_changes.update(modified)
        observed_equal.update(shared - modified)
        if now[name].get("visible_complete") and prior[name].get("visible_complete"):
            modified |= before.keys() ^ after.keys()
        if modified:
            view_changes[name] = modified
    # Entering or leaving one camera is a local change, not a change to every
    # sheet that still shows the same object. Native/model diffs can prove more.
    changed = (observed_changes - observed_equal) | set(archive_handles)

    projected = {}
    native_members = {}
    native_changed = {}
    scale_changes = []
    status = "not_supplied"
    if delta:
        if (delta.get("before_sha256") == previous.get("drawing_sha256")
                and _digest_id(delta.get("before_sha256"))
                and delta.get("after_sha256") == current["drawing_sha256"]
                and delta.get("evidence")):
            changed.update(delta.get("changed_objects", ()))
            projected = {view: set(objects) for view, objects in delta.get("view_objects", {}).items()}
            status = "verified_projection" if delta.get("complete") is True else "partial_projection"
            if bool(delta.get("before_inventory")) != bool(delta.get("after_inventory")):
                status = "version_or_evidence_unverified"
            elif delta.get("before_inventory"):
                before = _view_input(delta["before_inventory"])
                after = _view_input(delta["after_inventory"])
                if (before.get("status") == after.get("status") == "READ_ONLY"
                        and before.get("sha256") == delta["before_sha256"]
                        and after.get("sha256") == delta["after_sha256"]):
                    native_changed, inventory_changes, native_members, scale_changes = _native_vector_difference(before, after)
                    changed.update(native_changed)
                    for view, members in inventory_changes.items():
                        if members:
                            projected.setdefault(view, set()).update(members)
                else:
                    status = "version_or_evidence_unverified"
        else:
            status = "version_or_evidence_unverified"

    old_bindings = previous.get("source_bindings", {})
    new_bindings = current.get("source_bindings", {})
    changed_bindings = set()
    if "source_bindings" in previous and "source_bindings" in current:
        changed_bindings = {source for source in old_bindings.keys() | new_bindings.keys()
                            if set(old_bindings.get(source, ())) != set(new_bindings.get(source, ()))}
    bindings = {}
    for source in old_bindings.keys() | new_bindings.keys():
        bindings[source] = set(old_bindings.get(source, ())) | set(new_bindings.get(source, ()))
    roots = changed | changed_bindings
    impacted = set(roots)
    pending = list(roots)
    while pending:
        new = bindings.get(pending.pop(), set()) - impacted
        impacted.update(new)
        pending.extend(new)

    affected = {}
    for view in now.keys() | prior.keys() | projected.keys() | native_members.keys():
        current_ids, old_ids=visible(now.get(view,{})),visible(prior.get(view,{}))
        native_ids=native_members.get(view,())
        hits={key for key in impacted if key in current_ids or key in old_ids or key in native_ids}
        hits.update(projected.get(view,()))
        hits.update(view_changes.get(view,()))
        if hits:
            affected[view] = sorted(hits)
    bindings_known = "source_bindings" in previous and "source_bindings" in current
    verified_views = set(delta.get("view_objects", {})) if status == "verified_projection" and bindings_known else set()
    return {"status": status, "changed_objects": sorted(changed), "object_details": native_changed, "viewport_scale_changes": scale_changes,
            "changed_bindings": sorted(changed_bindings),
            "dependent_objects": sorted(impacted - roots), "affected_views": affected,
            "affected_views_outside_context": sorted(affected.keys() - now.keys()),
            "verified_projection_views": sorted(verified_views)}


def plan_terrain_reads(scope):
    """Reuse saved terrain read evidence or request the relevant world windows only."""
    previous, current = scope["previous"], scope["current"]
    stamp_fields = ("size_bytes", "last_write_utc_ticks", "created_utc_ticks")
    before_hash, after_hash = previous.get("sha256"), current.get("sha256")
    same_saved_file = (bool(previous.get("path")) and bool(current.get("path"))
                       and os.path.normcase(os.path.normpath(previous["path"]))
                       == os.path.normcase(os.path.normpath(current["path"]))
                       and _digest_id(before_hash) and after_hash in (None, before_hash)
                       and all(previous.get(field) is not None and previous[field] == current.get(field)
                               for field in stamp_fields))
    delta = scope.get("delta", {})
    entries = delta.get("changes")
    complete_delta = (delta.get("complete") is True and isinstance(entries, list)
                      and _digest_id(before_hash) and _digest_id(after_hash)
                      and delta.get("before_sha256") == before_hash
                      and delta.get("after_sha256") == after_hash and bool(delta.get("evidence"))
                      and all(row.get("before_bounds") is not None or row.get("after_bounds") is not None
                              for row in entries))

    def bounds(value):
        if (len(value) != 4 or not all(math.isfinite(n) for n in value)
                or value[0] > value[2] or value[1] > value[3]):
            raise ValueError("Invalid terrain extent")
        return tuple(value)

    def overlap(a, b):
        box = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
        return box if box[0] <= box[2] and box[1] <= box[3] else None

    changes = [bounds(row[key]) for row in entries
               for key in ("before_bounds", "after_bounds") if row.get(key) is not None] if complete_delta else []
    cached = previous.get("windows", {})
    plan = {}
    for window in scope["windows"]:
        identity = window["id"]
        if not identity or identity in plan:
            raise ValueError("Distinct terrain viewport IDs required")
        box = bounds(window["bounds"])
        old = cached.get(identity, {})
        reusable = bool(old.get("evidence")) and tuple(old.get("bounds", ())) == box
        if reusable and same_saved_file:
            plan[identity] = {"action": "reuse", "evidence": old["evidence"], "read_bounds": []}
        elif reusable and complete_delta:
            patches = sorted({hit for change in changes if (hit := overlap(box, change)) is not None})
            plan[identity] = {"action": "read_delta" if patches else "reuse",
                              "evidence": old["evidence"], "read_bounds": patches}
        else:
            plan[identity] = {"action": "read_viewport", "read_bounds": [box]}

    read_bounds = sorted({box for window in plan.values() for box in window["read_bounds"]})
    sources = []
    if read_bounds:
        source_hash = before_hash if same_saved_file else after_hash
        if not current.get("path") or not _digest_id(source_hash):
            raise ValueError("Bind the current terrain source before a native read")
        sources = [{"path": current["path"], "sha256": source_hash, "boxes": read_bounds,
                    "all_layouts": False}]
    return {"windows": plan, "sources": sources}


def delivery_pages(report, drawing, version):
    """Normalize batch proof provenance for the existing independent review intake."""
    from pathlib import Path
    if (report.get("schema") != "named-a3-delivery/1" or report.get("state") != "READY_FOR_REVIEW"
            or report.get("saved_sha256") != version or Path(report["saved"]).resolve() != Path(drawing).resolve()):
        raise ValueError("批次回执与送审 DWG 或版本不符")
    if report.get("book") and not saved_files().verify(report["book"]["path"], report["book"]["sha256"])["matches"]:
        raise ValueError("换页后的图册已变更")
    if report.get("pdf_check") != "A3-interior/1":
        import importlib.util
        script = Path(__file__).resolve().parents[2] / "cad-layout-sheet/scripts/sheet_replacement.py"
        spec = importlib.util.spec_from_file_location("_cad_review_printed_sheet",script)
        checks = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(checks)
        for page in report["pages"]:
            checks.validate_pdf(page["pdf"])
    result = []
    for row in report["pages"]:
        action = row.get("action")
        if (row.get("saved_sha256") != version or action not in ("printed", "reused")
                or not _digest_id(row.get("pdf_sha256")) or (action == "reused" and row.get("affected") is not False)):
            raise ValueError("缺少该版图页的出图或沿用依据")
        result.append(dict(code=row["code"],layout=row["layout"],file=row["pdf"],pdf_sha256=row["pdf_sha256"],
                           action=action, printed_from=row.get("printed_from",version if action=="printed" else report["input_sha256"])))
    if len(result)!=len({r["code"] for r in result}):
        raise ValueError("回执出现重复图号")
    return result


def attach_delivery(context):
    """Expand a local batch receipt inside the existing execution-to-review handoff."""
    from pathlib import Path
    ref = context.get("delivery_receipt")
    if not ref:
        return context
    path = Path(ref)
    if context.get("event") != "execution_result" or not path.is_absolute():
        raise ValueError("批次交付回执只用于原执行送审")
    report = json.loads(path.read_bytes())
    unit = dict(context.get("review_unit", {}))
    version = context.get("input_version", report["saved_sha256"])
    drawing = unit.get("dwg",report["saved"])
    pages = delivery_pages(report, drawing, version)
    available = [p["code"] for p in pages]
    codes = unit.get("sheet_codes",available)
    if not set(codes) <= set(available):
        raise ValueError("送审图号不在当前交付批次")
    unit.update(dwg=drawing, sheet_codes=codes,
                plot_receipts=list(dict.fromkeys([*unit.get("plot_receipts",[]),str(path)])))
    return dict(context,input_version=version,request_id=context.get("request_id") or report["request_id"],
                review_unit=unit)


def named_a3_job(plan, spec):
    """Prepare parameters for the named A3 PDF writer from actual scope and prior PDF receipts."""
    from pathlib import Path, PureWindowsPath
    import ntpath
    version = plan["drawing_sha256"]
    if spec["sha256"] != version:
        raise ValueError("打印参数与选窗的保存版本不符")
    if not plan["scope_resolved"]:
        return {"entry":"HLCADYTXDIMENSIONSHEETPLOTV2","action":"locate_print_scope","job":None}
    if not Path(spec["input"]).is_absolute() or not Path(spec["receipt"]).is_absolute():
        raise ValueError("打印输入与本批新回执需要完整路径")
    rows = {}
    for sheet in spec["sheets"]:
        view = sheet.get("view_id", sheet["code"])
        name = sheet["code"]
        if sheet.get("paper_mm") not in (None, [420,297]):
            raise ValueError("这一路命名打印仅支持 A3 横向设置")
        if (not isinstance(name,str) or not name.strip() or view in rows or not sheet.get("layout")
                or PureWindowsPath(name).name != name or name.endswith((" ", "."))
                or any(ord(c)<32 or c in '<>:"/\\|?*' for c in name)
                or (ntpath.isreserved(name) if hasattr(ntpath,"isreserved") else PureWindowsPath(name).is_reserved())):
            raise ValueError("图位须对应明确的命名设置和布局")
        rows[view] = sheet
    required = set(plan["required_views"])
    if not required <= rows.keys() or len({rows[v]["code"] for v in required}) != len(required):
        raise ValueError("应印图位缺配置或映射到重复图号")
    inherited = {item["view"]:item["from_version"] for item in plan["reusable_intermediate"]}
    printable_prior = plan.get("unchanged_print_versions", {})
    to_print, kept = [], []
    receipt_cache, digest_cache = {}, {}
    for view, sheet in rows.items():
        if view not in required:
            continue
        proof = sheet.get("pdf_proof") or {}
        eligible_versions = {version}
        if view in inherited and plan["stage"] == "intermediate":
            eligible_versions.add(inherited[view])
        if view in printable_prior:
            eligible_versions.add(printable_prior[view])
        valid = False
        if (proof.get("source_sha256") in eligible_versions and _digest_id(sheet.get("setup_sha256"))
                and proof.get("setup_sha256") == sheet["setup_sha256"] and _digest_id(proof.get("pdf_sha256"))):
            try:
                file, receipt = Path(proof["pdf"]), Path(proof["receipt"])
                if file.is_absolute() and file.stat().st_size > 0 and receipt.is_absolute():
                    if receipt not in receipt_cache:
                        receipt_cache[receipt] = json.loads(receipt.read_bytes())
                    data = receipt_cache[receipt]
                    status = data.get("status", "")
                    observed = data.get("completed", []) if status == "PLOTTED" else (
                        data.get("pages", []) if isinstance(status,str) and status.startswith("PLOTTED_")
                        and status[8:].isdigit() else [])
                    if data.get("sha256") == proof["source_sha256"]:
                        pages = [p for p in observed if p.get("code")==sheet["code"]
                                 and p.get("layout")==sheet["layout"]
                                 and Path(p.get("output") or p.get("file") or "").resolve()==file.resolve()]
                        if len(pages)==1:
                            pair=(file,proof["pdf_sha256"])
                            if pair not in digest_cache:
                                digest_cache[pair]=saved_files().verify(*pair,fresh=plan["stage"]=="final")["matches"]
                            valid=digest_cache[pair]
            except (OSError, ValueError, KeyError, TypeError):
                valid = False
        if valid:
            kept.append({"view":view,"code":sheet["code"],"pdf_proof":proof})
        else:
            row = {"code":sheet["code"],"layout":sheet["layout"]}
            if sheet.get("ctb"):
                row["ctb"] = sheet["ctb"]
            to_print.append(row)
    job = {"input":spec["input"], "sha256":version, "receipt":spec["receipt"], "sheets":to_print}
    if to_print and Path(spec["receipt"]).exists():
        return {"entry":"HLCADYTXDIMENSIONSHEETPLOTV2","action":"inspect_existing_receipt",
                "receipt":spec["receipt"],"job":None,"retained_pdfs":kept}
    return {"entry":"HLCADYTXDIMENSIONSHEETPLOTV2","paper":"A3 landscape",
            "action":"plot" if to_print else "reuse","job":job if to_print else None,"retained_pdfs":kept}


def _relation_roots(context, old, current):
    queries = context.get("relation_changes", [])
    if not queries:
        return [], []
    from pathlib import Path
    import importlib.util
    here = Path(__file__).resolve().parent
    spec = importlib.util.spec_from_file_location("_cad_print_relations", here / "cad_object_relations.py")
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    library = json.loads((here.parent / "references/cad-method-index.json").read_bytes())["library_root"]
    ids, reports = set(), []
    for query in queries:
        matching = [s for s in (old,current) if s.get("drawing_sha256") == query["drawing_sha256"]
                    and s.get("relation_project_id") == query["project_id"]]
        if not matching:
            raise ValueError("要素库工程或版本与图幅快照不符")
        result = api.object_change(query, library)
        nodes = result["roots"] + result["related"]
        related = {str(n[k]) for n in nodes for k in ("node_id","object_id","handle") if n.get(k)}
        ids.update(related)
        reports.append({"project_id":result["project_id"],"revision_id":result["revision_id"],
                        "source":result["source"],"selected":query["selectors"],
                        "related_ids":sorted(related),"edge_count":len(result["edge_ids"])})
    return ids,reports


def review_views(context, *, revision_paper=False):
    """Plan captures before rendering; final review retains its full declared scope.
    revision_paper exposes unchanged display dependencies; the writer separately validates the prior printed page.

    Each snapshot is exported from its named saved DWG. Per-window visible includes the complete
    visible model AND paper components (also clipped neighbours), with geometry/display fingerprints.
    A selected handle list from a zoom/read request is not a visibility inventory.
    """
    context=_view_input(context)
    stage=context["stage"]
    mode=context.get("revision_paper",False)
    if type(mode) is not bool:raise ValueError("revision_paper must be boolean")
    revision_paper=revision_paper or mode
    paper=revision_paper or context.get("named_a3") is not None
    if stage not in ("intermediate","final"): raise ValueError("Unknown review stage")
    current=context["current"];old=context.get("previous") or {}
    version=current["drawing_sha256"]
    if not _digest_id(version): raise ValueError("Current saved DWG fingerprint required")
    def windows(snapshot):
        rows=snapshot.get("views",[])
        result={v["id"]:v for v in rows}
        if len(result)!=len(rows) or any(not key for key in result):raise ValueError("Invalid review window IDs")
        return result
    now,prior=windows(current),windows(old)
    if not now:raise ValueError("Current review scope has no windows")
    def inventory(v):
        data=v.get("visible")
        return isinstance(data,dict) and v.get("visible_complete") is True and all(
            isinstance(h,str) and h and _digest_id(sig) for h,sig in data.items())
    required=set(context.get("required_views",now))
    if not required:raise ValueError("Empty requested review scope")
    delta=context.get("vector_delta")
    use_save_chain = stage=="intermediate" or paper
    history=({"status":"unresolved","reason":context["save_batch_issue"],"changed_objects":[]}
             if context.get("save_batch_issue") and use_save_chain else None)
    if use_save_chain and context.get("save_batches") and old:
        history=saved_batch_changes(context["save_batches"],old.get("drawing_sha256"),version,
                                   source_path=old.get("drawing_path"),target_path=current.get("drawing_path"))
    archive_handles=history["changed_objects"] if history else ()
    relation_ids, relation_reports = _relation_roots(context, old, current)
    impact = _vector_impact(current, old, now, prior, delta, set(archive_handles) | set(relation_ids))
    if relation_reports:
        impact["relation_changes"] = relation_reports
    if history is not None: impact["save_chain"]=history
    # A saved handle list adds discoveries; only a verified projection or visibility evidence permits inheritance.
    if delta or archive_handles or current.get("source_bindings") or old.get("source_bindings"):
        required.update(impact["affected_views"].keys() & now.keys())
    missing_scope=sorted(required-now.keys())
    reasons={k:[] for k in now};unlocated=[]
    if relation_reports:
        visible_ids = {item for table in (now,prior) for v in table.values() for item in (v.get("visible") or {})}
        visible_ids.update(item for items in impact["affected_views"].values() for item in items)
        for r in relation_reports:
            if not visible_ids.intersection(r["related_ids"]):
                unlocated.append({"selectors":r["selected"],"reason":"locate_project_element_in_formal_views"})
    verified_projection = set(impact["verified_projection_views"])
    for issue in context.get("issues",[]):
        dest=issue.get("view");members=issue.get("handles",[])
        if dest not in now:
            unlocated.append({"issue":issue["id"],"reason":"bind_actual_view"});continue
        required.add(dest)
        reasons[dest].append("issue_view")
        view=now[dest]
        if not members or not inventory(view) or not set(members)<=set(view["visible"]):
            unlocated.append({"issue":issue["id"],"view":dest,"reason":"verify_co_visibility"})
    captures=[];reuse=[];printable_prior={}
    same_globals=_digest_id(current.get("display_sha256")) and current["display_sha256"]==old.get("display_sha256")
    evidence_digests = {}
    same_version=version==old.get("drawing_sha256")
    for key, v in now.items():
        if key not in required:
            continue
        prev=prior.get(key,{})
        if stage=="final" and not paper:
            reasons[key].append("final_same_version")
        elif not prev:
            reasons[key].append("new_window")
        else:
            proof=prev.get("review_evidence") or {}
            if (not _digest_id(old.get("drawing_sha256")) or proof.get("drawing_sha256")!=old["drawing_sha256"]
                    or not _digest_id(proof.get("image_sha256")) or not proof.get("source")):
                reasons[key].append("previous_evidence_unavailable")
            if not same_globals:reasons[key].append("shared_display_changed_or_unknown")
            if not _digest_id(v.get("camera_sha256")) or v["camera_sha256"]!=prev.get("camera_sha256"):
                reasons[key].append("window_or_visibility_settings_changed")
            if key in impact["affected_views"]:
                reasons[key].append("bound_vector_changed")
            same_reviewed_view=(same_version and same_globals and not delta
                                and "visible" not in v and current.get("source_bindings")==old.get("source_bindings")
                                and not reasons[key])
            if not same_reviewed_view:
                old_complete=inventory(prev)
                if old_complete and inventory(v):
                    if v["visible"] != prev["visible"]:
                        reasons[key].append("visible_geometry_or_neighbour_changed")
                elif not old_complete or key not in verified_projection:
                    reasons[key].append("incomplete_visible_inventory")
        if not reasons[key]:
            # Read the evidence only for a potential skip; no pixel comparison or CAD work here.
            from pathlib import Path
            try:
                for path_field,hash_field in (("source","image_sha256"),("review_ref","review_sha256")):
                    path=Path(proof[path_field])
                    if not path.is_absolute() or not _digest_id(proof.get(hash_field)):
                        raise ValueError("evidence not bound")
                    pair=(path,proof[hash_field].lower())
                    if pair not in evidence_digests:
                        evidence_digests[pair]=saved_files().verify(*pair)["matches"]
                    if not evidence_digests[pair]:
                        raise ValueError("evidence changed")
            except (OSError,KeyError,TypeError,ValueError):
                reasons[key].append("previous_evidence_unavailable")
        if reasons[key]:captures.append(key)
        else:reuse.append({"view":key,"from_version":old["drawing_sha256"],"evidence":prev["review_evidence"]})
        # An unchanged page can carry its independently bound PDF receipt even
        # when the earlier review used a PDF and never captured a CAD image.
        if (paper and prev and _digest_id(old.get("drawing_sha256"))
                and not (set(reasons[key]) - {"previous_evidence_unavailable"})):
            printable_prior[key]=old["drawing_sha256"]
    # Full review includes each finished page. Verified unchanged pages can be
    # assembled from the preceding edition without rendering them again in CAD.
    if stage=="final" and paper:
        captures=sorted(required & now.keys())
        reuse=[]
    result = {"stage":stage,"drawing_sha256":version,"capture_views":captures,"reusable_intermediate":reuse,
            "unchanged_print_versions":printable_prior,
            "required_views":sorted(required),"reasons":reasons,"issues_needing_location":unlocated,"missing_requested_windows":missing_scope,
            "scope_resolved":not missing_scope and not unlocated,"retired_windows":sorted(prior.keys()-now.keys()),
            "independent_reopen_required":stage=="final","visual_acceptance":False,
            "vector_review":impact}
    if revision_paper and stage=="intermediate" and "required_views" not in context:
        # An unbound dependency calls for locating the actual window, not printing the whole book.
        display_known=all(_digest_id(snapshot.get("display_sha256")) for snapshot in (old,current))
        unknown=[]
        for view in sorted(required & now.keys()):
            why=reasons[view]
            camera_known=all(_digest_id(windows.get(view,{}).get("camera_sha256")) for windows in (prior,now))
            if ("incomplete_visible_inventory" in why or ("new_window" in why and not prior)
                    or ("shared_display_changed_or_unknown" in why and not display_known)
                    or ("window_or_visibility_settings_changed" in why and not camera_known)):
                unknown.append(view)
        if unknown:
            result["scope_resolved"]=False
            result["unresolved_print_views"]=unknown
    if context.get("named_a3") is not None:
        result["named_a3"] = named_a3_job(result, context["named_a3"])
    if context.get("terrain_scope") is not None:
        result["terrain_reads"] = plan_terrain_reads(context["terrain_scope"])
    return result


def reuse_current_view_captures(plan, proofs):
    """A verified image of this exact saved view can be used for independent review."""
    ready = {}
    ambiguous = set()
    for proof in proofs:
        view = proof.get("view")
        if (view and proof.get("drawing_sha256") == plan["drawing_sha256"]
                and _digest_id(proof.get("image_sha256")) and proof.get("receipt")):
            if view in ready and ready[view] != proof:
                ambiguous.add(view)
            ready[view] = proof
    for view in ambiguous:
        del ready[view]
    reuse = [ready[view] for view in plan["capture_views"] if view in ready]
    return {**plan, "capture_views": [view for view in plan["capture_views"] if view not in ready],
            "existing_current_views": reuse}


def compare_review_images(previous_dir, current_dir, *, reviewed_views=(), issue_views=(), stage):
    """After capture, compare exact PNG bytes for the same camera. No cross-version native acceptance."""
    from pathlib import Path
    if stage not in ("intermediate","final"):raise ValueError("Unknown review stage")
    previous_dir,current_dir=Path(previous_dir),Path(current_dir)
    def info(receipt):
        raw=json.loads(receipt.read_bytes())
        name=receipt.name.removesuffix(".capture.receipt.json")
        job=json.loads((receipt.parent/(name+".job.json")).read_bytes())
        meta=json.loads(Path(raw["metadata"]).read_bytes())
        if (raw.get("status")!="ACTUAL_CAD_VIEW_CAPTURED" or not _digest_id(raw.get("source_sha256"))
                or raw["source_sha256"]!=job["input_sha256"] or raw["layout"]!=job.get("layout")
                or meta.get("status")!="PASS" or Path(meta["output_path"]).resolve()!=Path(raw["image"]).resolve()):
            raise ValueError("capture identity mismatch")
        camera=tuple(job[k] for k in ("layout","x","y","width","height"))
        return camera,meta["output_sha256"],Path(raw["image"]),raw["source_sha256"]
    def verified(record):
        with record[2].open("rb") as stream:
            return hashlib.file_digest(stream,"sha256").hexdigest()==record[1].lower()
    result={}
    for current in sorted(current_dir.glob("*.capture.receipt.json")):
        name=current.name.removesuffix(".capture.receipt.json");prev=previous_dir/current.name
        reason="review_current"
        if stage=="intermediate" and name not in issue_views and prev.is_file():
            try:
                a,b=info(prev),info(current)
                if a[:2]==b[:2] and verified(a) and verified(b):
                    reason="reuse_reviewed_pixels" if name in reviewed_views else "identical_pixels_prior_review_unverified"
            except (OSError,ValueError,KeyError,TypeError):
                pass  # An unavailable or stale proof always leaves this image in current review.
        result[name]=reason
    return {"stage":stage,"views":result,"native_acceptance":False,"visual_acceptance":False}


def receipt_fields(receipt, current_version, handles, fields):
    """Project one saved native read onto the requested handles and field paths."""
    if (not _digest_id(current_version) or receipt.get("source_sha256") != current_version
            or receipt.get("source_unchanged") is False or receipt.get("read_only") is False
            or receipt.get("status") not in {"BOUND_NATIVE_DETAILS_READ", "SCOPED_READ_ONLY_INSPECTION"}):
        raise ValueError("Expected a successful native read of the requested saved version")
    if not isinstance(handles, list) or not handles or not all(isinstance(h, str) and h.strip() for h in handles):
        raise ValueError("Explicit handles required")
    if not isinstance(fields, list) or not fields or not all(isinstance(f, str) and all(f.split(".")) for f in fields):
        raise ValueError("Explicit field paths required")
    wanted = dict.fromkeys(h.strip().upper() for h in handles)
    selected, absent_fields = {}, {}
    for entity in receipt["entities"]:
        h = entity["handle"].upper()
        if h not in wanted:
            continue
        if h in selected:
            raise ValueError("Ambiguous duplicate native handle: " + h)
        row = selected[h] = {}
        for field in dict.fromkeys(fields):
            value = entity
            for part in field.split("."):
                if not isinstance(value, dict) or part not in value:
                    absent_fields.setdefault(h, []).append(field)
                    break
                value = value[part]
            else:
                row[field] = value
    missing = [h for h in wanted if h not in selected]
    return {"source_sha256": current_version, "rows": {h: selected[h] for h in wanted if h in selected},
            "missing_from_receipt": missing, "missing_fields": absent_fields,
            "complete": not missing and not absent_fields}


def receipt_routing_facts(receipt, job, wanted):
    """Extract only requested handles from receipts already decoded by the session reader."""
    if not receipt or not wanted:return {}
    version=receipt.get("source_sha256")
    entities=receipt.get("entities",[])
    if (_digest_id(version) and version==job.get("input_sha256") and isinstance(entities,list)
            and receipt.get("status") in ("SCOPED_READ_ONLY_INSPECTION","BOUND_NATIVE_DETAILS_READ")):
        types={str(e["handle"]).upper():e["type"] for e in entities if isinstance(e,dict)
               and str(e.get("handle","")).upper() in wanted and isinstance(e.get("type"),str)}
        if types:return {"routing_facts":{"drawing_sha256":version,"objects":types}}
    if receipt.get("status")=="SAVED_STILL_OPEN" and _digest_id(receipt.get("sha256")):
        erased=(receipt.get("changes") or {}).get("erased",[]) if isinstance(receipt.get("changes"),dict) else []
        known=[h.upper() for h in erased if isinstance(h,str) and h.upper() in wanted] if isinstance(erased,list) else []
        if known:return {"routing_facts":{"drawing_sha256":receipt["sha256"],"retired":known}}
    return {}


def submission_route(kind, job, snap, supplied=None):
    version=job.get("input_sha256"); external=supplied if supplied and supplied.get("drawing_sha256")==version else {}
    facts={"drawing_sha256":version,"objects":dict(external.get("objects",{})),
           "retired":list(external.get("retired",[])),
           "complete_drawing_inventory":external.get("complete_drawing_inventory") is True}
    for rec in snap.get("requests",()):
        saved=rec.get("routing_facts") or {}
        if saved.get("drawing_sha256")==version:
            facts["objects"].update(saved.get("objects",{}))
            facts["retired"].extend(saved.get("retired",[]))
    facts["actual_layout"]=snap.get("actual_layout")
    return route_object_request(kind,job,version,facts)


def route_object_request(kind,job,current_version,facts):
    """Inspect exact-version evidence only; missing data never proves a missing handle."""
    if not _digest_id(current_version) or facts.get("drawing_sha256")!=current_version:
        return {"action":"use_bound_native_checks","reason":"no_current_snapshot"}
    handles=job.get("handles",[])
    known={str(k).upper():v for k,v in (facts.get("objects") or {}).items()}
    retired={str(k).upper() for k in facts.get("retired",[])}
    missing=[];basic=[];native=[];unverified=[]
    for handle in handles:
        h=handle.upper()
        if h in retired or (facts.get("complete_drawing_inventory") is True and h not in known):missing.append(h)
        elif h not in known:unverified.append(h)
        elif str(known[h]).startswith("TDb"):native.append(h)
        elif str(known[h]).startswith("AcDb") and known[h]!="AcDbProxyEntity":basic.append(h)
        else:unverified.append(h)
    action="proceed"
    if kind=="linear_dimension_create" and job.get("layout")=="Model" and facts.get("actual_layout") not in (None,"","Model"):
        action="bind_model_before_write"
    elif missing:action="resolve_missing_handles"
    elif kind=="native_details" and basic:action="split_typed_reads"
    return {"action":action,"inspect_handles":basic,"native_details_handles":native,"unverified":unverified,
            "missing":missing,"native_validation_required":True}


def review_trigger(saved_version, scope, *, differences=(), questions=(), previous=None, intake=None, view_context=None, key_only=False):
    """Decide whether existing review evidence covers this handoff.

    The caller supplies the actual recipient and requirements in scope, and
    original fact/decision identifiers or values in the two collections.
    Their ordering and repeated entries carry no meaning. Within an item,
    ordered values (e.g. coordinates) retain their original order.
    A previous key must come from confirmed delivery, acceptance, or review.
    Preparing a packet or a failed/uncertain send provides no previous key.
    This decision suppresses a duplicate wake, never certifies a drawing.
    """
    if intake is not None:
        admission = review_intake(intake["event"], intake.get("unit"))
        if admission["action"] != "review_unit":
            return admission
    if not isinstance(saved_version, str) or not saved_version.strip() or not scope:
        raise ValueError("review trigger requires a saved version and explicit scope")

    def encode(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)

    def unique_items(values):
        if values is None:
            return []
        if isinstance(values, (str, Mapping)):
            values = [values]
        return sorted({encode(value) for value in values})

    scope_value = unique_items(scope) if isinstance(scope, (list, tuple, set, frozenset)) else scope
    identity = ["cad-review-v1", saved_version, scope_value, unique_items(differences), unique_items(questions)]
    plan=None
    if view_context is not None:
        identity.append(hashlib.sha256(encode(view_context).encode()).hexdigest())
    key = "cad-review-" + hashlib.sha256(encode(identity).encode("utf-8")).hexdigest()
    prior_key = previous
    if isinstance(previous, Mapping):
        # A computed route (including this function's own output) proves no delivery.
        # The adapter may explicitly pass a key it already verified in native history.
        prior_key = previous.get("key")
        status = str(previous.get("status", "")).lower()
        if "action" in previous or ("status" in previous and status not in {
            "sent", "delivered", "accepted", "reviewed"
        }):
            prior_key = None
    if key_only:return {"key":key}
    if key == prior_key:
        return {"key": key, "action": "reuse", "reason": "same version, scope, facts and decisions already handed off"}
    if view_context is not None:
        raw=_view_input(view_context)
        if raw["current"]["drawing_sha256"]!=saved_version:raise ValueError("View plan saved version mismatch")
        raw=dict(raw,stage=handoff_review_stage(raw,scope.get("result_scope") if isinstance(scope,Mapping) else None))
        plan=review_views(raw)
    return {"key": key, "action": "review", "reason": "first review or changed version, scope, facts or decisions",
            **({"view_plan":plan} if plan is not None else {})}


def stable_delivery_id(request_id, input_version, target, evidence_sha256):
    """Stable identity for resending the same result to the same actual target."""
    for name, value in (("request_id", request_id), ("input_version", input_version), ("target", target)):
        _identity(value, name)
    if not isinstance(evidence_sha256, str) or len(evidence_sha256) != 64 or any(c not in "0123456789abcdefABCDEF" for c in evidence_sha256):
        raise ValueError("evidence_sha256 must contain 64 hexadecimal characters")
    payload = [request_id, input_version, target, evidence_sha256.lower()]
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return "cad-delivery-" + hashlib.sha256(encoded).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    # The callback contract is UTF-8 JSON, including on localized Windows.
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        payload = json.loads(sys.stdin.read().lstrip("\ufeff"))
        if not isinstance(payload, dict):
            raise ValueError("stdin JSON must be an object")
        operation = payload.pop("operation")
        operations = {"receipt_fields": receipt_fields, "compare_review_images":compare_review_images,"review_views": review_views,"plan_terrain_reads": plan_terrain_reads,"route_object_request": route_object_request,"review_trigger": review_trigger, "route": route_event, "role_route": route_role_event, "new_timeline": new_timeline,
                      "observe_timeline": observe_timeline, "delivery_id": stable_delivery_id}
        if operation not in operations:
            raise ValueError("unsupported operation")
        result = operations[operation](**payload)
        json.dump(result, sys.stdout, ensure_ascii=False, allow_nan=False)
        sys.stdout.write("\n")
        return 0
    except (ValueError, TypeError, KeyError) as exc:
        json.dump({"error": str(exc), "disposition": "rejected", "target_thread_id": None}, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())


# Only apply presentation options to an already checked, local execution route.
# Callers retain their input packet, target, ledger key, delivery and receipt checks.
EXECUTION_EVENTS = frozenset(("business_request", "review_defect", "review_instruction",
                              "校审判定", "返修差异", "接口交付执行"))
PROGRAM_DEFAULT = {"model": "gpt-6.2-sol", "thinking": "low"}


def local_program_args(args, event, executor, *, preserve_selection=False):
    if (not args or not executor or event not in EXECUTION_EVENTS or preserve_selection
            or args.get("hostId", "local") != "local" or args.get("threadId") != executor
            or not args.get("prompt") or {"model", "thinking"}.intersection(args)):
        return args
    return {**args, **PROGRAM_DEFAULT}


def apply_program_delivery(receipt, event, executor, *, preserve_selection=False):
    """The envelope remains immutable; set only the next execution turn."""
    if receipt.get("status") != "desktop_send_required":
        return receipt
    raw=receipt.get("native_send_args")
    options=local_program_args(raw,event,executor,preserve_selection=preserve_selection)
    if options is raw:
        return receipt
    return {**receipt, "native_send_args":options}


def check_program_args(args, event, executor):
    """Permit legacy unqualified sends or exactly the execution profile. Never trust payload overrides."""
    if not {"model","thinking"}.intersection(args):
        return args
    base={k:v for k,v in args.items() if k not in ("model","thinking")}
    if local_program_args(base,event,executor)!=args:
        raise ValueError("SEND_OVERRIDE_NOT_ALLOWED")
    return base
