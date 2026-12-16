"""Portable entry to the existing CAD plan, role contract and optional native queue."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from uuid import UUID


MARKER = b"<!-- CAD_DRAWING_PLAN "
HISTORY = b"<!-- HISTORY_BEGIN -->"
ROLE_KEYS = {"management": "project", "execution": "executor", "review": "reviewer"}
PACKET_SCHEMA = "cad-collaboration/1"


def read_json(path):
    data = json.loads(Path(path).read_bytes())
    if not isinstance(data, dict):
        raise ValueError(f"需要 JSON 对象 {path}")
    return data


def add_method_path(explicit=None):
    sibling = Path(__file__).resolve().parents[2] / "cad-check-review"
    selected = os.environ.get("CAD_SKILLS_ROOT")
    selected = Path(selected) / "cad-check-review" if selected else sibling
    # Keep one installation per invocation. Never fall back to a different user's catalogue.
    candidates = [Path(explicit)] if explicit else [selected / "scripts", selected / "library" / "scripts"]
    for path in candidates:
        if all((path / name).is_file() for name in
               ("cad_drawing_plan.py", "cad_dispatch_contract.py", "cad_sheet_review.py", "resolve_cad_method.py")):
            sys.path.insert(0, str(path.resolve()))
            return
    raise ValueError("未找到随包 CAD 共用方法。请安装 cad-check-review 或用 --method-dir 指明其脚本目录。")


def bind_roles(path):
    data = read_json(path)
    roles = {}
    for role, key in ROLE_KEYS.items():
        entry = data.get(role)
        if not isinstance(entry, str) or not entry.strip():
            raise ValueError("请在本机原生客户端确认并填写 " + role + " 的对话 ID")
        roles[key] = entry.strip()
    streams = data.get("execution_workstreams", {})
    if not isinstance(streams, dict):
        raise ValueError("execution_workstreams 应为分稿名到执行对话 ID 的映射")
    for stream, thread in streams.items():
        if (stream == "main" or not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", stream)
                or not isinstance(thread, str) or not thread.strip()):
            raise ValueError("分稿须有可区分的工作线名称和实际执行对话 ID，main 使用 execution")
        roles["execution-" + stream] = thread.strip()
    if len(set(roles.values())) != len(roles):
        raise ValueError("管理、执行、各独立分稿和独审须绑定不同的实际对话")
    return roles


def execution_binding(plan, step_id, roles):
    """Read a review's submitter from the plan's version-producing path."""
    definitions = {step["id"]: step for step in plan["steps"]}
    current = definitions[step_id]
    stream = current.get("workstream")
    writer = current.get("writer_thread_id")
    while current["owner"] == "review" and current.get("input_from"):
        current = definitions[current["input_from"]]
        upstream_stream = current.get("workstream")
        upstream_writer = current.get("writer_thread_id")
        if (stream and upstream_stream and stream != upstream_stream or
                writer and upstream_writer and writer != upstream_writer):
            raise ValueError("独审工序与同版供稿的执行分稿或作者冲突")
        stream = stream or upstream_stream
        writer = writer or upstream_writer
    stream = stream or "main"
    executor = roles.get("execution-" + stream)
    if executor is None:
        if stream != "main" and any(key.startswith("execution-") for key in roles):
            raise ValueError("请先登记当前步骤的实际执行分稿 " + stream)
        executor = roles["executor"]
    if writer and writer != executor:
        raise ValueError("工序已绑定另一实际作者，请核原计划和项目分稿登记")
    return stream, executor


def assigned_actor(plan, step, roles):
    if step["owner"] == "execution":
        return execution_binding(plan, step["id"], roles)[1]
    return roles[ROLE_KEYS[step["owner"]]]


def actor_id(args, roles):
    host = os.environ.get("CODEX_THREAD_ID")
    if host and args.actor and host != args.actor:
        raise ValueError("指定身份与当前原生对话冲突")
    actor = host or args.actor
    if actor not in roles.values():
        raise ValueError("当前对话尚未绑定管理、执行或独审角色")
    return actor


def coherent_plan(raw, node):
    from cad_drawing_plan import active_plan

    return active_plan(raw.partition(HISTORY)[0].decode("utf-8-sig").splitlines(), node)


def save_record(record, raw, current, candidate, marker):
    head, split, history = raw.partition(HISTORY)
    nl = b"\r\n" if b"\r\n" in raw else b"\n"
    matches = []
    for line in head.splitlines(keepends=True):
        if line.strip().startswith(MARKER):
            previous = json.loads(line.strip()[len(MARKER):-3])
            if set(previous["nodes"]) & set(candidate["nodes"]):
                if previous != current:
                    raise ValueError("同节点已有另一份当前计划")
                matches.append(line)
    marker = marker.encode("utf-8")
    if current is None and not matches:
        if b"<!-- CTX:common -->" in head:
            head = head.replace(b"<!-- CTX:common -->", marker + nl + nl + b"<!-- CTX:common -->", 1)
        else:
            head = head.rstrip(b"\r\n") + nl + nl + marker + nl
    elif len(matches) == 1 and current["task_id"] == candidate["task_id"]:
        start = head.index(matches[0])
        head = head[:start] + marker + nl + head[start + len(matches[0]):]
    else:
        raise ValueError("请保留原任务或在原清单另选节点，当前计划无法就地更新")
    fd, name = tempfile.mkstemp(dir=record.parent, prefix=".cad-plan-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(head + split + history)
            stream.flush()
            os.fsync(stream.fileno())
        if record.read_bytes() != raw:
            raise ValueError("原项目清单在写入前已更新，请读回合并")
        os.replace(name, record)
    finally:
        Path(name).unlink(missing_ok=True)


def project_context(args):
    record = Path(args.record).resolve(strict=True)
    root = Path(args.root).resolve(strict=True) if args.root else record.parent
    if not record.is_relative_to(root):
        raise ValueError("原项目清单须位于项目根目录")
    raw = record.read_bytes()
    return record, root, raw, coherent_plan(raw, args.node)


def file_sha256(path):
    digest = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def bound_file(root, info):
    if (not isinstance(info, dict) or not isinstance(info.get("path"), str)
            or not isinstance(info.get("sha256"), str)):
        raise ValueError("缺少实际本地文件或 SHA-256")
    path = (root / info["path"]).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file() or file_sha256(path) != info["sha256"]:
        raise ValueError(f"文件越界或已换版 {info['path']}")
    return {"path": path.relative_to(root).as_posix(), "sha256": info["sha256"]}


def plan_command(args):
    from cad_drawing_plan import plan_record, retain_progress, resume, sheet_reviews

    if args.commit and not (args.plan_file or args.completion or args.change):
        raise ValueError("只有实际计划或原回执可写入")
    record = Path(args.record).resolve(strict=True)
    lock = sheet_reviews().project_lock(record.parent) if args.commit else nullcontext()
    with lock:
        record, root, raw, current = project_context(args)
        candidate = deepcopy(current)
        if args.plan_file:
            proposal = read_json(args.plan_file)
            proposal = proposal.get("plan", proposal)
            if "steps" not in proposal:
                import cad_project_assembly

                resources = Path(cad_project_assembly.__file__).parents[1] / "references"
                proposal = cad_project_assembly.assemble(proposal, read_json(resources / "cad-method-index.json"))
            if args.node not in proposal["nodes"] or (current and proposal["nodes"] != current["nodes"]):
                raise ValueError("计划节点须与当前任务清单一致")
            bound_file(root, {"path": proposal.get("base_artifact") or proposal["base_dwg"],
                              "sha256": proposal["base_version"]})
            candidate = retain_progress(current, proposal)
        if candidate is None:
            raise ValueError("清单该节点无当前计划")
        completion = read_json(args.completion) if args.completion else None
        if args.commit and (completion or args.change):
            if not args.bindings:
                raise ValueError("录入执行或独审回执、用户纠正时，请先绑定当前项目的对话角色")
            roles = bind_roles(args.bindings)
            actor = actor_id(args, roles)
            assigned = roles["project"]
            if completion:
                step = next((v for v in candidate["steps"] if v["id"] == completion["step"]), None)
                if step is None:
                    raise ValueError("原工序不在本计划")
                assigned = assigned_actor(candidate, step, roles)
                validate_saved_receipt(root, step, completion)
            if actor != assigned:
                raise ValueError("写回执必须由该工序原责任对话执行")
        if args.change:
            correction = read_json(args.change)
            if correction.get("task_id") != candidate["task_id"]:
                raise ValueError("用户纠正须引用同一原任务编号")
            sheet_reviews().add_user_change(candidate, root, correction, resume(candidate, root))
        result = plan_record(candidate, root, completion)
        if args.commit:
            save_record(record, raw, current, candidate, result["project_plan_line"])
            if coherent_plan(record.read_bytes(), args.node) != candidate:
                raise ValueError("写入后未读回同一计划")
        result["record"] = str(record)
        result["committed"] = args.commit
        return result


def validate_saved_receipt(root, step, completion):
    from cad_drawing_plan import receipt_field

    fields = completion.get("receipt_fields") if step.get("evidence_pending") else step
    path_field = (fields or {}).get("saved_path_field")
    if path_field:
        receipt_path = (root / completion["path"]).resolve(strict=True)
        if not receipt_path.is_relative_to(root):
            raise ValueError("回执应在当前项目中")
        receipt = read_json(receipt_path)
        bound_file(root, {"path": receipt_field(receipt, path_field),
                          "sha256": receipt_field(receipt, fields["version_field"])})


def step_context(plan, root, step_id):
    from cad_drawing_plan import resume

    if plan is None:
        raise ValueError("清单该节点无当前计划")
    state = resume(plan, root)
    pending = {step["id"]: step for step in state["remaining"]}
    passed = {step["id"]: step for step in state["verified"]}
    if step_id not in pending and step_id not in passed:
        raise ValueError("原工序不在本计划")
    return state, pending.get(step_id), passed.get(step_id)


def immutable_json(path, value):
    raw = (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
    try:
        stream = Path(path).open("xb")
    except FileExistsError:
        if Path(path).read_bytes() != raw:
            raise ValueError("已有原单且内容不同，请先核旧号与实际影响")
        return False
    with stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    return True


def prepare_command(args):
    from cad_dispatch_contract import review_intake, route_role_event, stable_delivery_id, local_program_args
    from cad_drawing_plan import fingerprint, sheet_reviews

    record, root, raw, plan = project_context(args)
    roles = bind_roles(args.bindings)
    actor = actor_id(args, roles)
    request = read_json(args.event)
    event = request["event"]
    step_id = request["step"]
    state, pending, passed = step_context(plan, root, step_id)
    if event=="business_request" and pending and pending["state"] in ("reconcile_request","reconcile_result"):
        return {"state":"unsent","decision":"reconcile_original","step":step_id,
                "original_request":pending.get("outstanding_request"),"input_version":pending.get("input_version")}
    stream, executor = execution_binding(plan, step_id, roles)
    if request.get("workstream", stream) != stream:
        raise ValueError("请求分稿与原清单工序不一致")
    unit = request.get("unit", {})
    saved = bound_file(root, request["saved"]) if "saved" in request else None
    version = (pending.get("input_version") if pending else passed["version"])
    if not version:
        raise ValueError("请先核原步骤依赖和保存版本")
    if request.get("version", version) != version or (saved and saved["sha256"] != version):
        raise ValueError("本次要求与当前工序的输入保存版不同")
    if event == "business_request" and (not pending or pending["owner"] != "execution"
                                        or pending["state"] not in ("ready", "bind_receipt")):
        raise ValueError("只有当前可接的执行步骤可派")
    if event in ("execution_result", "execution_question"):
        if event == "execution_result":
            if not pending or pending["owner"] != "review" or not saved:
                raise ValueError("交审以已保存候选所对应的独审步骤为准")
            views = [bound_file(root, evidence) for evidence in request.get("views", [])]
            unit = dict(unit, scope=state["scope"], dwg=saved["path"], views=views)
        else:
            views = []
        intake = review_intake(event, unit)
        if intake["action"] == "continue_execution":
            return {"state": "unsent", "decision": intake}
    else:
        views = []
    if event in ("review_defect", "review_complete") and not saved:
        raise ValueError("独审回传须绑定原候选实物与保存版本")
    definition = next(step for step in plan["steps"] if step["id"] == step_id)
    if event == "review_defect" and definition["owner"] != "review":
        raise ValueError("退修应引用原独审工序的同版检查")
    if event == "review_complete" and (
            not passed or definition["owner"] != "review"
            or definition.get("review_stage") in ("unit", "recheck")
            or any(step["owner"] == "review" and step["id"] not in {v["id"] for v in state["verified"]}
                   for step in plan["steps"])):
        raise ValueError("总验收须先由原计划核定同版独审，局部通过只在原计划结算")
    decision = route_role_event(
        event, dict(roles, executor=executor, origin=actor),
        result_scope=request.get("result_scope"), findings=request.get("findings"),
        original_checks=request.get("original_checks"), scope_version=version,
    )
    if decision["disposition"] != "dispatch":
        return {"state": "unsent", "decision": decision}
    changes = request.get("changes", [])
    requires = request.get("requires", [])
    if any(not isinstance(v, list) or any(not isinstance(x, str) or not x.strip() for x in v)
           for v in (changes, requires)):
        raise ValueError("changes 和 requires 要引用原对象或工序 ID")
    body = request["body"].strip()
    if not body:
        raise ValueError("请填写原要求或具体回传正文")
    target = decision["target_thread_id"]
    relation = {"scope": state["scope"], "version": version, "work": state["task_id"],
                "changes": changes, "requires": requires, "evidenceRef": record.relative_to(root).as_posix()}
    for key in ("replyTo", "afterCurrent"):
        if key in request:
            relation[key] = request[key]
    details = {"event": event, "step": step_id, "node": args.node, "source": actor, "target": target,
               "relation": relation, "for_step": pending.get("for_step") if pending else None,
               "body": body, "saved": saved, "views": views, "unit": unit,
               "findings": decision.get("findings", [])}
    if stream != "main":
        details["workstream"] = stream
    identity = stable_delivery_id(state["task_id"], version, target, fingerprint(details))
    packet = dict(details, schema=PACKET_SCHEMA, id=identity)
    directory = Path(args.output).resolve(strict=True)
    if not directory.is_dir() or not directory.is_relative_to(root):
        raise ValueError("交接原包应放在项目内已经存在的同一交接目录")
    output_path = directory / (identity + ".json")
    with sheet_reviews().project_lock(record.parent):
        if record.read_bytes() != raw:
            raise ValueError("原清单已有更新，请按当前保存点重新准备")
        created = immutable_json(output_path, packet)
    message = packet_message(packet) if created else None
    if message and event in ("business_request","execution_result","review_defect"):
        methods=handoff_methods(definition, body)
        if methods:
            message+="\n本工序方法（从接收机总 Skill 目录运行；以同版实物验收）\n"+methods
    return {
        "state": "prepared_unsent" if created else "reconcile_original",
        "packet": str(output_path), "id": identity, "target": target,
        "message": message,
        "native_send_args": local_program_args({"threadId": target, "prompt": message, "hostId": "local"},event,executor)
        if created else None,
    }


def handoff_methods(step, body):
    from resolve_cad_method import INDEX_PATH, first_operation_methods
    index=read_json(INDEX_PATH)
    modules=set(step.get("modules") or ([step["module"]] if step.get("module") else []))
    ids=step.get("method_ids")
    rows=first_operation_methods(index,body,modules=modules or None,method_ids=set(ids) if ids else None,
                                 include_model_work=False)
    found={row["method"] for row in rows}
    notes=[]
    for row in rows:
        key=row["module"]+"/"+row["method"]
        revision=(step.get("method_baseline") or {}).get(row["method"]) or row.get("sha256")
        command="python scripts/cad.py --method-id "+key
        if revision:
            command+=" --expect-rule "+revision
        spec=next(spec for spec in index["modules"][row["module"]]["first_use"] if spec["id"]==row["method"])
        notes.append(command+"  "+spec["source"]+"  "+(row.get("source_error") or spec["paragraph"]))
    for missing in sorted(set(ids or ())-found):
        notes.append("python scripts/cad.py --method-id "+missing+"  派单机索引缺项，需核对接收端版本。")
    if not notes:
        for module in sorted(modules):
            spec=index["modules"].get(module)
            if spec:
                notes.append("python scripts/cad.py --module "+module+"  "+spec["skill"])
    return "\n".join(notes)


def packet_message(packet):
    relation = packet["relation"]
    material = {k: packet[k] for k in ("saved", "views", "findings", "unit") if packet.get(k)}
    return (f"CAD 原单 {packet['id']}\n原清单 {relation['evidenceRef']}，"
            f"节点 {packet['node']}，工序 {packet['step']}，同版 {relation['version']}。\n"
            + packet["body"]
            + ("\n同版资料 " + json.dumps(material, ensure_ascii=False, sort_keys=True) if material else "")
            + "\n请在目标原生对话核同号、同版、既有工作和安全点，再以原号回执行或原独审。")


def read_packet(path):
    from cad_dispatch_contract import stable_delivery_id
    from cad_drawing_plan import fingerprint

    packet = read_json(path)
    fields = {key: value for key, value in packet.items() if key not in ("schema", "id")}
    relation = packet["relation"]
    if packet["schema"] != PACKET_SCHEMA or packet["id"] != stable_delivery_id(
            relation["work"], relation["version"], packet["target"], fingerprint(fields)):
        raise ValueError("原单字段和稳定编号不匹配")
    return packet


def check_current_packet(packet, args, roles=None):
    record, root, _, plan = project_context(args)
    state, pending, passed = step_context(plan, root, packet["step"])
    relation = packet["relation"]
    if (args.node != packet["node"] or relation["work"] != state["task_id"] or
            relation["scope"] != state["scope"] or relation["evidenceRef"] != record.relative_to(root).as_posix()
            or relation["version"] != (pending.get("input_version") if pending else passed["version"])
            or packet["for_step"] != (pending.get("for_step") if pending else None)):
        raise ValueError("原单准备后计划已经换版，核既有送达状态再合并新版")
    if roles is not None:
        stream, executor = execution_binding(plan, packet["step"], roles)
        if packet.get("workstream", "main") != stream:
            raise ValueError("原单分稿与当前工序不一致")
        routing = {
            "business_request": (roles["project"], executor),
            "execution_result": (executor, roles["reviewer"]),
            "execution_question": (executor, roles["reviewer"]),
            "review_instruction": (roles["reviewer"], executor),
            "review_defect": (roles["reviewer"], executor),
            "review_complete": (roles["reviewer"], roles["project"]),
        }
        participants = routing.get(packet["event"])
        if participants and (packet["source"], packet["target"]) != participants:
            raise ValueError("原单未发给当前工序绑定的原角色及分稿作者")
    if packet["saved"]:
        bound_file(root, packet["saved"])
    for evidence in packet["views"]:
        bound_file(root, evidence)


def inspect_command(args):
    packet = read_packet(args.packet)
    roles = bind_roles(args.bindings)
    if actor_id(args, roles) not in (packet["source"], packet["target"]):
        raise ValueError("原单只由原双方核对")
    if not {packet["source"], packet["target"]} <= set(roles.values()):
        raise ValueError("原单角色与本机当前登记不一致")
    check_current_packet(packet, args, roles)
    return {"state": "verified_current_input", "packet": packet, "delivery_confirmed": False}


def observe_command(args):
    packet = read_packet(args.packet)
    proof = read_json(args.evidence)
    prior = read_json(args.previous) if args.previous else None
    same = {"id": packet["id"], "version": packet["relation"]["version"],
            "source": packet["source"], "target": packet["target"]}
    if any(proof.get(key) != value for key, value in same.items()):
        raise ValueError("原生证据未绑定同一原号、版本或双方角色")
    if os.environ.get("CODEX_THREAD_ID") and os.environ["CODEX_THREAD_ID"] != proof.get("actor"):
        raise ValueError("证据操作者须来自当前原生对话")
    stage = proof["stage"]
    review_actor = bind_roles(args.bindings)["reviewer"] if args.bindings else packet["target"]
    previous = {
        "sent": (None, packet["source"]), "received": ("sent", packet["target"]),
        "started": ("received", packet["target"]), "submitted": ("started", packet["target"]),
        "reviewed": ("submitted", review_actor), "returned": ("reviewed", packet["target"]),
    }
    expected, actor = previous[stage]
    if proof.get("actor") != actor or not proof.get("native_item") or not proof.get("excerpt"):
        raise ValueError("证据须由原角色提供已回读的原生消息或操作和原文片段")
    if (prior is None and expected is not None or prior is not None and
            (prior.get("stage") != expected or any(prior.get(key) != value for key, value in same.items()))):
        raise ValueError("请先接续同一原单较早的已核状态")
    if stage == "returned" and prior["review_disposition"] not in (
            "pass", "PASS", "INDEPENDENT_REVIEW_PASS", "MODEL_REVIEW_PASS", "BOOK_REVIEW_PASS"):
        raise ValueError("已退修范围须完成同版复审后接回")
    material = {}
    if stage in ("submitted", "reviewed", "returned"):
        if not args.record or not args.node or not args.bindings:
            raise ValueError("核该阶段须提供原清单、节点和真实角色绑定")
        record, root, _, plan = project_context(args)
        step_id = proof["step"]
        state, _, passed = step_context(plan, root, step_id)
        relation = packet["relation"]
        if (args.node != packet["node"] or state["task_id"] != relation["work"]
                or state["scope"] != relation["scope"] or
                record.relative_to(root).as_posix() != relation["evidenceRef"] or not passed):
            raise ValueError("后续状态须引用已在同一原清单按实际回执结算的工序")
        definition = next(step for step in plan["steps"] if step["id"] == step_id)
        if stage == "reviewed" and definition["owner"] != "review":
            raise ValueError("已审须引用独审工序的同版结算")
        if actor != assigned_actor(plan, definition, bind_roles(args.bindings)):
            raise ValueError("后续证据须由实际工序的原责任对话提供")
        if stage == "submitted" and packet["step"] != step_id:
            raise ValueError("提交须结算原包绑定的工序")
        if stage == "reviewed" and prior["artifact_version"] != passed["version"]:
            raise ValueError("独审证据与实际送审保存版不一致")
        if not passed.get("proof"):
            raise ValueError("用户替代或外部状态缺少可核产物回执")
        artifacts = [bound_file(root, artifact) for artifact in proof.get("artifacts", [])]
        if not any(artifact["sha256"] == passed["version"] for artifact in artifacts):
            raise ValueError("缺少该步骤实际结算版产物")
        material = {"step": step_id, "artifact_version": passed["version"],
                    "project_receipt": passed["receipt"], "artifacts": artifacts}
        if stage == "reviewed":
            review = read_json(passed["receipt"])
            material["review_disposition"] = review.get("verdict") or review.get("status")
    # An operator record is an evidence pointer, not an attestation by the native host.
    return dict(same, stage=stage, actor=actor, native_item=proof["native_item"],
                excerpt=proof["excerpt"], evidence_source="operator_native_readback",
                independently_verified_by_cli=False, **material)


def execution_step(state, plan, owner=None):
    """Choose only an eligible step; an existing native request always wins over another write."""
    current=state.get("next")
    remaining=state["remaining"]
    if owner and current and current.get("owner")!=owner:
        own=[r for r in remaining if r.get("owner")==owner and r["state"]!="waiting_dependency"]
        if current["state"]=="reconcile_request":
            own=[r for r in own if r["state"]=="reconcile_request"]
        current=next((r for r in own if r["state"]!="waiting_source"),own[0] if own else None)
    progress={"task":state["task_id"],"plan_revision":state["revision"],"resume_key":state["resume_key"],
              "verified":len(state["verified"]),"remaining":len(remaining),
              "open_repairs":len(state.get("sheet_interrupts",[])),"read_only":True}
    if not current:
        return dict(progress,decision="complete" if not remaining else "await_dependency")
    definition=next(x for x in plan["steps"] if x["id"]==current["id"])
    state_name=current["state"]
    decision={"reconcile_request":"observe_original","reconcile_result":"verify_original",
              "waiting_source":"obtain_source","bind_receipt":"bind_current_receipt",
              "waiting_dependency":"await_dependency"}.get(state_name)
    if decision is None:
        if state_name!="ready":decision="check_current_state"
        elif current.get("owner")=="review":decision="independent_review"
        elif current.get("owner")=="management":decision="resolve_scope"
        else:decision="execute_current"
    details={k:current[k] for k in ("id","state","owner","action","accept","input_version","for_step","target_model",
            "workstream","phase","case_id","return_point","outstanding_request","planting_pages","coordinate_leader_pairs")
            if current.get(k) is not None}
    details["sheets"]=[x["code"] if isinstance(x,dict) else x for x in current.get("sheets",())]
    details["operation"]=definition.get("operation")
    if decision in ("execute_current","bind_current_receipt","independent_review"):
        details["instructions"]=current.get("operations",[])
        details["methods"]=current.get("method_ids",[])
        phase=definition.get("phase")
        practice={"continuous_dimension_layout":"continuous","continuous_visual":"continuous",
                  "radius_layout":"radius","radius_visual":"radius","coordinate_layout":"coords",
                  "joint_display":"coords"}.get(phase)
        if practice:
            details["read_args"]=["--sheet-kind","dimensions","--practice",practice,"--compact"]
        elif definition.get("operation")=="plant" or current.get("planting_pages"):
            details["read_args"]=["--sheet-kind","plant","--practice","plant","--compact"]
        elif current.get("module"):
            details["read_args"]=["--module",current["module"]]
    return dict(progress,decision=decision,current=details)


def next_command(args):
    from cad_drawing_plan import resume
    record,root,raw,plan=project_context(args)
    if plan is None:
        # Never turn a legacy checklist (or a typo) into a new order or a permission to draw.
        reader=record.parent/"scripts/read_current.py"
        guide=record.parent/"AGENTS.md"
        if (not args.role or not reader.is_file() or not guide.is_file() or
            not reader.resolve().is_relative_to(root) or not guide.resolve().is_relative_to(root)):
            raise ValueError("该节点还未建立计划，先按原要求组装计划")
        guidance=guide.read_text(encoding="utf-8-sig")
        if ("read_current.py" not in guidance or record.name not in guidance or
            not re.fullmatch("[A-Za-z0-9_-]{1,48}",args.node) or
            not re.search(r"(?<![A-Za-z0-9_])"+re.escape(args.node)+r"(?![A-Za-z0-9_])",
                          raw.partition(HISTORY)[0].decode("utf-8-sig"))):
            raise ValueError("未登记该节点或项目原读取器，请核原清单")
        # Return data only. The caller must use the project's trusted reader, never auto-import it.
        argv=["-B","-X","utf8",str(reader),"--role",args.role,"--node",args.node]
        if "--steps-only" in reader.read_text(encoding="utf-8-sig"):
            argv.append("--steps-only")
        return {"decision":"read_original","read_only":True,"grants_runtime_authority":False,
                "task":None,"current":None,"record":str(record),"node":args.node,"role":args.role,
                "record_sha256":sha256(raw).hexdigest(),"reader_args":argv,
                "scope":"已知本轮要求可取简版。首次接手按原项目要求核当前范围。没有在办指令不启动，已结项不回放。"}
    from cad_corrections import hint
    state=resume(plan,root)
    return dict(execution_step(state,plan,args.role),correction_index=hint(record,plan,state,raw.decode('utf-8-sig')))


def status_command(args):
    from cad_drawing_plan import resume

    from cad_corrections import hint
    record, root, raw, plan = project_context(args)
    if plan is None:
        raise ValueError("原清单无该节点的当前计划")
    state = resume(plan, root)
    return {"task": state["task_id"], "stage": state["status"], "current": state["next"],
            "correction_index":hint(record,plan,state,raw.decode('utf-8-sig')),
            "by_role": {role: [row for row in state["remaining"] if row.get("owner") == role]
                        for role in ROLE_KEYS},
            "waiting_dependencies": [row for row in state["remaining"] if row["state"] == "waiting_dependency"],
            "verified": state["verified"], "open_repairs": state["sheet_interrupts"],
            "revision": state["revision"], "return_key": state["resume_key"]}


def checkpoint_command(args):
    _, root, _, plan = project_context(args)
    _, pending, passed = step_context(plan, root, args.step)
    if not pending or not pending.get("input_version") or passed:
        raise ValueError("请使用原清单尚待执行、且已绑定版本的工序作为返回点")
    return {"work": plan["task_id"], "step": args.step, "resume": args.resume, "scope": plan["scope"],
            "version": pending["input_version"], "reads": args.read, "produces": args.produce,
            "waitingFor": args.waiting_for, "safe": args.safe and not args.in_flight and not args.paused,
            "inFlight": args.in_flight, "paused": args.paused}


QUEUE_COMMANDS = ("agenda", "status", "preview", "take", "started", "checkpoint", "take-insert",
                  "replan", "done", "returned", "resume", "reconcile")


def portable_handoff_command(args):
    """Register one current CAD packet with the separately installed public handoff skill."""
    packet = read_packet(args.packet)
    roles = bind_roles(args.bindings)
    actor = actor_id(args, roles)
    if actor != packet["source"] or packet["target"] not in roles.values():
        raise ValueError("发布版交接登记须由原发件对话向已绑定的原目标办理")
    check_current_packet(packet, args, roles)
    by_thread = {thread: key for key, thread in roles.items()}
    by_thread.update({roles[key]: role for role, key in ROLE_KEYS.items()})
    source = by_thread[actor]
    target = by_thread[packet["target"]]
    entry = Path(args.entry).resolve(strict=True)
    ledger = Path(args.ledger)
    if entry.name != "handoff.cjs" or not ledger.is_absolute():
        raise ValueError("请指明已安装的 handoff.cjs 和本项目独立账本的绝对路径")
    from cad_dispatch_contract import local_program_args
    material = packet_message(packet)
    payload = {"key": packet["id"], "target": target, "title": "CAD · " + packet["event"], "task": material}
    if args.previous:
        payload["previous"] = args.previous
    command = ["node", str(entry), "add", str(ledger), source]
    result = subprocess.run(command, input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                            capture_output=True, check=False)
    if result.returncode:
        raise ValueError(result.stderr.decode("utf-8", errors="replace").strip()
                         + "。先核原单，未确认状态不重发")
    receipt = json.loads(result.stdout)
    if (receipt.get("source"), receipt.get("target"), receipt.get("key")) != (source, target, packet["id"]):
        raise ValueError("外部登记回执与本次 CAD 原包或角色不一致")
    external_id, digest = receipt["id"], receipt["digest"]
    if (len(external_id) != 40 or len(digest) != 64
            or any(ch not in "0123456789abcdef" for ch in external_id + digest)):
        raise ValueError("外部回执缺合格的原号或指纹")
    duplicate = receipt["duplicate"]
    prompt = (f"会话交接 ID {external_id}\n指纹 {digest}\n角色 {source} → {target}\n" + material)
    return {"state": "reconcile_original" if duplicate else "registered_unsent",
            "cad_id": packet["id"], "handoff_receipt": receipt, "delivery_confirmed": receipt["delivery"] == "received",
            "native_send_args": None if duplicate else local_program_args(
                {"threadId":packet["target"],"prompt":prompt}, packet["event"],
                packet["target"] if target=="execution" or target.startswith("execution-") else None)}


def queue_command(args):
    actor = os.environ.get("CODEX_THREAD_ID")
    if not actor:
        raise ValueError("原队列操作必须在原生对话内执行")
    entry = Path(args.entry).resolve(strict=True)
    if entry.name != "handoff_queue.cjs":
        raise ValueError("请指明本机已部署的原 handoff_queue.cjs")
    node = ["node", str(entry)]
    packet = read_packet(args.packet) if args.packet else None
    if packet and args.native_args:
        raise ValueError("原单入队和已有队列操作应分别调用")
    if packet:
        if actor != packet["source"]:
            raise ValueError("只能由原发件对话将此包登记到原队列")
        UUID(actor)
        UUID(packet["target"])
        if packet.get("workstream") and not args.bindings:
            raise ValueError("分稿原单入队须提供当前项目的实际角色绑定")
        check_current_packet(packet, args, bind_roles(args.bindings) if args.bindings else None)
        relation = packet["relation"]
        command = ["add", "--thread", packet["target"], "--key", "cad-portable:" + packet["id"],
                   "--title", "CAD · " + packet["event"], "--relation-json",
                   json.dumps(relation, ensure_ascii=False)]
        raw = packet_message(packet).encode("utf-8")
        command += ["--prompt-sha256", sha256(raw).hexdigest()]
    else:
        command = args.native_args
        if not command or command[0] not in QUEUE_COMMANDS:
            raise ValueError("选择已有原队列操作，或用 --packet 准备入队")
        raw = None
    process = subprocess.run(node + command, input=raw, capture_output=True, check=False)
    if process.returncode and not process.stdout:
        raise ValueError(process.stderr.decode("utf-8", errors="replace").strip()
                         + "。先按原号对账，未知状态不重发")
    receipt = json.loads(process.stdout)
    if packet and args.bindings:
        from cad_dispatch_contract import apply_program_delivery
        roles=bind_roles(args.bindings)
        executors={v for k,v in roles.items() if k=="executor" or k.startswith("execution-")}
        receipt=apply_program_delivery(receipt,packet["event"],packet["target"] if packet["target"] in executors else None)
    return {"queue_exit_code": process.returncode, "queue_receipt": receipt}


def add_project_arguments(parser, required=True):
    parser.add_argument("--record", required=required, help="唯一项目 Markdown 清单")
    parser.add_argument("--node", required=required, help="该清单中的节点")
    parser.add_argument("--root", help="项目文件根目录，默认清单所在目录")


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--method-dir", help="CAD 共用方法脚本目录，通常随包自动定位")
    commands = parser.add_subparsers(dest="action", required=True)
    plan = commands.add_parser("plan", help="读原计划，或用原回执更新同一清单")
    add_project_arguments(plan)
    updates = plan.add_mutually_exclusive_group()
    updates.add_argument("--plan-file", help="原计划或同任务重组 JSON")
    updates.add_argument("--completion", help="绑定工序和原回执的结算描述 JSON")
    updates.add_argument("--change", help="原任务同版图位纠正，沿现有修订和恢复流程插入")
    plan.add_argument("--commit", action="store_true")
    plan.add_argument("--bindings")
    plan.add_argument("--actor")
    plan.set_defaults(handler=plan_command)
    prepare = commands.add_parser("prepare", help="生成稳定编号的待送原包")
    add_project_arguments(prepare)
    prepare.add_argument("--bindings", required=True)
    prepare.add_argument("--actor", help="无原生 ID 环境时填实际发件对话 ID")
    prepare.add_argument("--event", required=True)
    prepare.add_argument("--output", required=True, help="项目中既有的交接证据目录，按原单 ID 建文件")
    prepare.set_defaults(handler=prepare_command)
    inspect = commands.add_parser("inspect", help="发件或收件前核原单与实际当前保存版")
    add_project_arguments(inspect)
    inspect.add_argument("--packet", required=True)
    inspect.add_argument("--bindings", required=True)
    inspect.add_argument("--actor")
    inspect.set_defaults(handler=inspect_command)
    observe = commands.add_parser("observe", help="按原号校验证据指针和阶段顺序")
    observe.add_argument("--packet", required=True)
    observe.add_argument("--evidence", required=True)
    observe.add_argument("--previous")
    observe.add_argument("--bindings")
    add_project_arguments(observe, required=False)
    observe.set_defaults(handler=observe_command)
    current = commands.add_parser("next", help="按已验依赖、退修、原版号返回一个下一步")
    add_project_arguments(current)
    current.add_argument("--role",choices=sorted(ROLE_KEYS))
    current.add_argument("--bindings")
    current.set_defaults(handler=next_command)
    status = commands.add_parser("status", help="按角色看当前原计划、缺依赖、退修与已核结果")
    add_project_arguments(status)
    status.add_argument("--bindings")
    status.set_defaults(handler=status_command)
    checkpoint = commands.add_parser("checkpoint", help="生成现有队列可读的原步断点")
    add_project_arguments(checkpoint)
    checkpoint.add_argument("--step", required=True)
    checkpoint.add_argument("--resume", required=True)
    checkpoint.add_argument("--read", action="append", default=[])
    checkpoint.add_argument("--produce", action="append", default=[])
    checkpoint.add_argument("--waiting-for")
    checkpoint.add_argument("--safe", action="store_true")
    checkpoint.add_argument("--in-flight", action="store_true")
    checkpoint.add_argument("--paused", action="store_true")
    checkpoint.set_defaults(handler=checkpoint_command)
    handoff = commands.add_parser("handoff", help="把 CAD 原单登记到单独安装的 codex-chat-handoff")
    add_project_arguments(handoff)
    handoff.add_argument("--entry", required=True, help="已安装发布版 scripts/handoff.cjs")
    handoff.add_argument("--ledger", required=True, help="本项目独立私有本地 SQLite 账本的绝对路径")
    handoff.add_argument("--packet", required=True)
    handoff.add_argument("--bindings", required=True)
    handoff.add_argument("--actor")
    handoff.add_argument("--previous", help="已退修且同方向的外部原号")
    handoff.set_defaults(handler=portable_handoff_command)
    queue = commands.add_parser("queue", help="沿用户机器已部署的原队列办理")
    queue.add_argument("--entry", required=True)
    queue.add_argument("--packet")
    queue.add_argument("--bindings")
    add_project_arguments(queue, required=False)
    queue.add_argument("native_args", nargs=argparse.REMAINDER)
    queue.set_defaults(handler=queue_command)
    args = parser.parse_args(argv)
    if args.action == "queue" and args.native_args[:1] == ["--"]:
        args.native_args = args.native_args[1:]
    if args.action == "queue" and args.packet and not (args.record and args.node):
        parser.error("原单入队时须同时指定 --record 和 --node")
    try:
        add_method_path(args.method_dir)
        result = args.handler(args)
        if args.action in ('next','status','inspect','plan') and getattr(args,'record',None) and isinstance(result,dict):
            from cad_dispatch_contract import feedback_hint
            result['development_feedback']=feedback_hint(args.record,getattr(args,'bindings',None))
            if args.action=='inspect' and getattr(args,'node',None):
                import cad_corrections
                from cad_drawing_plan import resume
                rec,root,source,live=project_context(args)
                if live is not None:
                    current=resume(live,root)
                    result['correction_index']=cad_corrections.hint(rec,live,current,source.decode('utf-8-sig'))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return result.get("queue_exit_code", 0)
    except (OSError, TypeError, ValueError, KeyError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
