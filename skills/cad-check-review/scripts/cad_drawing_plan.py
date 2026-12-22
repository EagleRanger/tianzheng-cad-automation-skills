"""Project the current drawing plan from the existing project record. Read-only."""
from copy import deepcopy
import hashlib
import json
import ntpath
import importlib.util
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def sheet_reviews():
    spec=importlib.util.spec_from_file_location("_cad_sheet_review",Path(__file__).with_name("cad_sheet_review.py"))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fingerprint(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def active_plan(lines, node):
    prefix = "<!-- CAD_DRAWING_PLAN "
    selected = []
    for line in lines:
        line = line.strip()
        if line.startswith(prefix) and line.endswith("-->"):
            plan = json.loads(line[len(prefix):-3])
            if node in plan["nodes"]:
                selected.append(plan)
    if len(selected) > 1:
        raise ValueError("同一节点选中了两份当前计划，请核原任务范围")
    return selected[0] if selected else None


def receipt_field(receipt, key):
    current = receipt
    for part in key.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def receipt_stamp(path):
    info=path.stat()
    return (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)


def _check_result(root, proof, signature, step, input_version, checked, inputs=None, definitions=None):
    if proof.get("for_step") != signature:
        return None
    path = (root / proof["path"]).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() != ".json" or not path.is_file():
        return None
    reusable=(checked is not None and not step.get("requires_regeneration_comparison") and not step.get("required_method_audit") and not step.get("final_outline") and step.get("print_backend")!="HLCADYTXDIMENSIONSHEETPLOTV2"
              and not any(step.get(flag) for flag in ("approved_book","branch_merge","branch_reconcile","required_dimension_text_review"))
              and step.get("review_stage")!="book" and step.get("operation")!="sheet_repair")
    incoming=None
    if checked is not None:
        stamp=receipt_stamp(path)
        if reusable:
            criteria=fingerprint([step.get(k) for k in ("receipt_match","input_field","version_field","saved_path_field","pages_field")])
            cache_key=(path,stamp,signature,input_version,proof.get("sha256"),proof.get("version"),proof.get("criteria"),criteria)
            if cache_key in checked: return dict(checked[cache_key])
        incoming=checked.get(("received",path,stamp,proof.get("sha256")))
    if incoming is not None:
        data=incoming
    else:
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != proof.get("sha256"):
            return None
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError):
            return None
    if not isinstance(data,dict):return None
    if step.get("operation") in ("review","release") and step.get("review_stage") not in ("unit","recheck") and data.get("status")=="SHEET_REVIEWED":
        return None
    if step.get("operation"):
        status = str(data.get("status","")).upper()
        if (status in ("FAIL","FAILED","BATCH_STOPPED","BATCH_PAUSED_FOR_REVIEW","WAIT_TIMEOUT_UNKNOWN_EFFECT",
                       "RECONCILE_ORIGINAL_REQUEST","COMMAND_DISPATCHED_NOT_ACCEPTANCE")
                or status.startswith(("FAILED_","REJECTED_BEFORE_"))):
            return None
        if step["operation"] in ("review","release") and (status in ("READ_ONLY","SAVED_STILL_OPEN","BATCH_RECEIPTS_COMPLETE","PLOTTED")
                or status.startswith("PLOTTED_")):
            return None
    if proof.get("criteria") and proof["criteria"] != fingerprint({key:step.get(key) for key in
            ("receipt_match","input_field","version_field","saved_path_field","pages_field")}):
        return None
    if "drawing_step" in data and (not isinstance(data["drawing_step"], dict)
                                   or data["drawing_step"].get("for_step") != signature):
        return None
    if step.get("input_field") and receipt_field(data, step["input_field"]) != input_version:
        return None
    match = step["receipt_match"]
    if not match or any(value is None or receipt_field(data, key) != value for key, value in match.items()):
        return None
    if "expected_pages" in step:
        pages = receipt_field(data, step.get("pages_field", "pages"))
        expected = step["expected_pages"]
        if not isinstance(pages, list) or not isinstance(expected, list) or not expected:
            return None
        codes = [row.get("code") for row in pages if isinstance(row, dict)]
        if (len(codes) != len(pages) or len(codes) != len(expected) or len(set(codes)) != len(codes)
                or set(codes) != set(expected)):
            return None
        layouts = {s["code"]:s["layout"] for s in step.get("sheets",[]) if isinstance(s,dict) and s.get("layout")}
        if any(row["code"] in layouts and row.get("layout") != layouts[row["code"]] for row in pages):
            return None
        if step.get("print_backend") == "HLCADYTXDIMENSIONSHEETPLOTV2":
            files = [Path(row.get("output","")) for row in pages]
            if (len(set(files)) != len(files) or any(not f.is_absolute() or f.suffix.lower() != ".pdf"
                    or not f.is_file() or not f.stat().st_size for f in files)):
                return None
    inherited_order=False
    delivered=None
    if step.get("approved_book"):
        if data.get("book_sha256",receipt_field(data,step["version_field"]))!=input_version:return None
        if "delivery_pdf" in data:
            pdf=Path(data.get("delivery_pdf") or ".")
            book=(definitions or {}).get(step.get("input_from"),{})
            if (book.get("review_stage")!="book" or book.get("ordered_entries")!=step.get("ordered_entries")
                    or not pdf.is_absolute() or pdf.suffix.lower()!=".pdf" or not pdf.is_file()
                    or receipt_field(data,step["version_field"])!=input_version):
                return None
            if step.get("saved_path_field"):
                recorded=receipt_field(data,step["saved_path_field"])
                if not isinstance(recorded,str) or Path(recorded).resolve()!=pdf.resolve():return None
            if not sheet_reviews().verify_saved_file(pdf,input_version):return None
            delivered=str(pdf)
            inherited_order=step.get("pages_field","pages")=="pages" and "pages" not in data
    if "ordered_entries" in step and not inherited_order:
        pages = receipt_field(data, step.get("pages_field", "pages"))
        entries = step["ordered_entries"]
        if not isinstance(pages, list) or len(pages) != len(entries):
            return None
        for expected, actual in zip(entries, pages):
            if not isinstance(actual, dict) or any(actual.get(k) != expected.get(k) for k in ("code", "title")):
                return None
            if expected["mode"] == "引用":
                if (not isinstance(actual.get("source"),str) or actual.get("source_page") != expected["source_page"]
                        or ntpath.normcase(ntpath.normpath(actual["source"])) !=
                           ntpath.normcase(ntpath.normpath(expected["source"]))):
                    return None
            if expected["mode"] == "待供" and (not actual.get("source") or type(actual.get("source_page")) is not int
                                            or actual["source_page"] < 1):
                return None
    field = step["version_field"]
    version = receipt_field(data, field)
    if (not isinstance(version, str) or len(version) != 64
            or any(c not in "0123456789abcdef" for c in version.lower())
            or version != proof.get("version")):
        return None
    if not sheet_reviews().review_result(step,data,signature,input_version,saved_version=version):return None
    if step.get("requires_regeneration_comparison"):
        try:
            ref=data["regeneration_comparison"]
            path0=(root/ref["path"]).resolve()
            if not path0.is_relative_to(root):return None
            raw0=path0.read_bytes()
            if hashlib.sha256(raw0).hexdigest()!=ref["sha256"]:return None
            combo=json.loads(raw0)
            side=combo["regenerated_vs_old"]
            if (combo["drawing_sha256"]!=version or side["generated"]!=version or side["prior"]==version or
                not set(step["sheets"])<=set(combo["pages"]) or not step["sheets"] or
                combo["scope_review"]["scope_blocks"] or combo["annotations"]["unprinted"] or
                combo["scope_review"]["reviewed_segments"]!=combo["scope_review"]["segments"] or
                not all(len(side[k])==side["counts"][k] for k in ("same_candidates","generated_only","prior_only"))):
                return None
        except (KeyError,TypeError,ValueError,OSError,AttributeError):return None
    if step.get("segment_review_required") and not sheet_reviews().segment_recheck(step,data,version):return None
    if step.get("required_dimension_text_review") and (version != input_version or
            not sheet_reviews().targeted_dimension_text_result(step, data, version)):
        return None
    if step.get("required_method_audit") == "issued_dimensions" and version != input_version:
        return None
    if step.get("required_method_audit") and not sheet_reviews().method_result(step, data, version, inputs, definitions):
        return None
    if step.get("final_outline") and (version != input_version or not sheet_reviews().final_outline_result(step,data,version,inputs)):
        return None
    if step.get("review_stage")=="book":
        versions=step["final_page_versions"]
        pages=receipt_field(data,step.get("pages_field","pages"))
        if not isinstance(pages,list) or any(not isinstance(p,dict) or
                (p.get("code") in versions and p.get("source_sha256")!=(inputs or {}).get(versions[p["code"]],{}).get("version"))
                for p in pages):
            return None
    if step.get("branch_merge") or step.get("branch_reconcile"):
        if not sheet_reviews().merged_result(step,data,inputs or {},input_version,definitions=definitions):return None
    result = {"id": step["id"], "version": version, "receipt": str(path), "proof": proof["sha256"]}
    if delivered:result["delivery_pdf"]=delivered
    if step.get("review_stage")=="final_model" and version!=input_version:return None
    if step.get("operation")=="sheet_repair":
        prereq=step.get("read_prerequisite")
        if prereq and data.get("source_dependency_sha256")!=(inputs or {}).get(prereq,{}).get("version"):return None
        if not step.get("saved_path_field") or not step.get("input_field"):return None
        if version==input_version:
            if data.get("status")!="VERIFIED_ON_EXISTING_SAVE":return None
            evidence=data.get("native_evidence",{})
            sample=Path(evidence.get("path") or ".")
            if not sample.is_absolute() or not sample.is_file():return None
            raw=sample.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=evidence.get("sha256"):return None
            observation=json.loads(raw)
            if receipt_field(observation,evidence.get("version_field","sha256"))!=input_version:return None
            if not data.get("checked") or (step.get("after_merge_node") and step["after_merge_node"] not in data["checked"]):return None
        artifact=Path(receipt_field(data,step["saved_path_field"]) or ".")
        if not artifact.is_absolute() or artifact.suffix.lower()!=".dwg" or not artifact.is_file():return None
        if not sheet_reviews().verify_saved_file(artifact,version):return None
    if step.get("saved_path_field"):
        saved = receipt_field(data, step["saved_path_field"])
        if not isinstance(saved, str) or not saved.strip():
            return None
        result["saved_dwg"] = saved
    if reusable: checked[cache_key]=dict(result)
    return result


def current_scope(plan):
    # Scope participates in the signature of the old verified steps. Present
    # a corrected catalogue only after its physical sheet bindings agree.
    text=plan.get('catalogue_scope')
    if not text or text==plan.get('scope'):return {}
    steps={x['id']:x for x in plan.get('steps',())}
    release=steps.get('release',{})
    entries=release.get('ordered_entries',[])
    codes=[row.get('code') for row in entries]
    drawn=[row.get('code') for row in entries if row.get('mode')=='绘制']
    if (not codes or not all(codes) or codes!=release.get('ordered_pages') or
        len(drawn)!=len(set(drawn)) or set(drawn)!=set(plan.get('sheet_templates',{})) or
        steps.get('review.book',{}).get('ordered_entries',entries)!=entries):
        raise ValueError('修订图册范围与目录、图位或独审顺序不一致，核当前清单')
    import re
    count=re.search(r'全册\s*(\d+)\s*[幅张]',text)
    if count and int(count.group(1))!=len(codes):raise ValueError('修订图册标称数量与目录不一致')
    return dict(scope=text,original_scope=plan["scope"],catalogue_count=len(codes))


def resume(plan, root, *, _checked=None):
    root = Path(root).resolve()
    base_artifact = plan.get("base_artifact") or plan.get("base_dwg")
    if not isinstance(base_artifact, str) or not base_artifact.strip():
        raise ValueError("计划需要实际起稿资料")
    for key in ("task_id", "goal", "scope", "design_stage", "drawing_type", "source_ref", "base_version"):
        if not isinstance(plan.get(key), str) or not plan[key].strip():
            raise ValueError("绘图计划缺少 " + key)
    if len(plan["base_version"]) != 64 or any(c not in "0123456789abcdef" for c in plan["base_version"].lower()):
        raise ValueError("计划需要已绑定的保存版本")
    if not plan.get("steps"):
        raise ValueError("绘图计划需要实际工序")
    cases={c["id"]:c for c in plan.get("sheet_interrupts",())}
    steps = {}
    passed = {}
    pending = []
    for step in plan["steps"]:
        sid = step["id"]
        needs = step.get("needs", [])
        if (not isinstance(sid, str) or not sid or sid in steps or not isinstance(needs, list)
                or any(not isinstance(ref,str) or ref not in steps for ref in needs)
                or (step.get("input_from") is not None and step["input_from"] not in needs)):
            raise ValueError("重复工序或前置工序顺序无效")
        if (step["owner"] not in ("management", "execution", "review") or not step["action"]
                or not step["accept"] or (not step.get("evidence_pending") and (
                    not isinstance(step.get("receipt_match"), dict) or not step["receipt_match"]
                    or not step.get("version_field")))):
            raise ValueError("工序缺责任、动作或验收依据")
        steps[sid] = step
        if any(ref not in passed for ref in needs):
            pending.append({"id": sid, "state": "waiting_dependency", "needs": needs})
            continue
        inputs = {ref: passed[ref] for ref in needs}
        # Accept old signatures unchanged. Assembled jobs may discover a producer's
        # field names at its first receipt. Engineering scope and acceptance stay bound.
        transient = {"result", "outstanding_request"}
        if plan.get("assembly_version") == 1:
            transient.update(("evidence_pending","receipt_match","input_field","version_field","saved_path_field","pages_field"))
        definition = {k: v for k, v in step.items() if k not in transient}
        if step.get("sheet_template_keys") and step.get("operation") not in ("print","review"):
            # The hash of the shared template binds its full content once; the page binds its own values.
            cards = [plan["sheet_templates"][key] for key in step["sheet_template_keys"]]
            definition["sheet_templates"] = [{k:v for k,v in card.items() if k!="catalogue"} for card in cards]
        held=cases.get(step.get("case_id"))
        cut=None
        if step.get("operation")=="sheet_repair" and held and held.get("cursor"):
            cut=sheet_reviews().bounded_cut(root,held)
            if cut is None:
                pending.append({"id":sid,"owner":"execution","module":step["module"],"state":"reconcile_request",
                                "action":"先对账被暂停的原命令，禁止重发","accept":step["accept"],
                                "case_id":held["id"],"cursor":held["cursor"],"resume_step":held["resume_step"]})
                continue
            definition["interrupted_save"]=cut["last_saved"]
        signature = fingerprint([plan["task_id"], plan["goal"], plan["scope"], plan["base_version"],
                                 base_artifact, plan["drawing_type"], plan["design_stage"],
                                 plan.get("constraints", []), definition, inputs])
        proof = step.get("result")
        source_step = step.get("input_from")
        if source_step is not None and source_step not in inputs:
            raise ValueError("输入版本须来自真实前置工序")
        input_version = inputs[source_step]["version"] if source_step else plan["base_version"]
        if "source_artifact" in step:
            artifact = step["source_artifact"]
            input_version = artifact.get("sha256", "")
            if not artifact.get("path") or len(input_version) != 64 or any(
                    c not in "0123456789abcdef" for c in input_version.lower()):
                raise ValueError("单独起稿的模型需要实际来源及版本")
        if cut: input_version=cut["last_saved"]["sha256"]
        revoked=held and held.get("state")=="superseded" and step["id"] in (held["repair"],held["recheck"])
        if revoked and not proof:
            interrupted=held.get("supersede_cut") if step["id"]==held["repair"] else None
            observed=sheet_reviews().bounded_cut(root,interrupted) if interrupted else None
            if interrupted and not observed:
                pending.append({"id":sid,"state":"reconcile_request","owner":"execution","case_id":held["id"],
                    "action":"核原返修在途命令后应用人工替代","cursor":interrupted["cursor"]})
                continue
            saved=(observed or cut or {}).get("last_saved") or {}
            passed[sid]={"id":sid,"version":saved.get("sha256",input_version),"state":"superseded_by_user",
                         "instruction":held["superseded_by"],**({"saved_dwg":saved["path"]} if saved else {})}
            continue
        verified = (_check_result(root, proof, signature, step, input_version, _checked, inputs, steps)
                    if proof and not step.get("evidence_pending") and not step.get("awaiting_source") and not step.get("outstanding_request") else None)
        if verified:
            passed[sid] = verified
            continue
        pending.append({"id": sid, "owner": step["owner"], "action": step["action"], "accept": step["accept"],
                        "module": step.get("module"), "method_ids": step.get("method_ids", []),
                        "for_step": signature, "inputs": inputs, "input_version": input_version,
                        "expected_pages": step.get("expected_pages"), "receipt_match": step.get("receipt_match"),
                        "operations": step.get("operations", []), "sheets": step.get("sheets", []),
                        **({"sheet_template_keys":step["sheet_template_keys"],
                            "sheet_template_lookup":"resolve_cad_method.py --sheet-template PLAN --sheet-key KEY"}
                           if step.get("sheet_template_keys") else {}),
                        **({"final_page_versions":step["final_page_versions"]} if step.get("review_stage")=="book" else {}),
                        "source_artifact": cut["last_saved"] if cut else step.get("source_artifact"), "target_model": step.get("target_model"),
                        "print_backend": step.get("print_backend"),
                        "relations": step.get("relations", {}), "ordered_pages": step.get("ordered_pages", []),
                        "ordered_entries": step.get("ordered_entries", []), "inherited_duplicate_codes":step.get("inherited_duplicate_codes", {}),
                        "stage_depth": step.get("stage_depth"), "evidence_pending": bool(step.get("evidence_pending")),
                        "modules": step.get("modules"), "skills": step.get("skills"), "guide": step.get("guide"),
                        **({key:step[key] for key in ("method_baseline","implementation_baseline","procedure_module","phase","procedure_text","review_stage","required_dimension_text_review","coordinate_leader_pairs","planting_pages","planting_job_by_page","case_id","issues","resume_case","resume_step","superseded_by","sheet_positions","workstream","branch_merge","branch_reconcile","branch_writers","deferred_nodes","affected_nodes","session_dir","writer_thread_id","read_prerequisite","after_merge_node","required_method_audit","dimension_pages","viewport_policy","final_outline","trace_from","trace_image_sha256","road_edge_contract","road_edge_contract_required","segment_review_required","segment_review_contract") if key in step}),
                        "state": ("reconcile_request" if step.get("outstanding_request") else
                                  "reconcile_result" if proof else "waiting_source" if step.get("awaiting_source")
                                  else "bind_receipt" if step.get("evidence_pending") else "ready"),
                        "outstanding_request": step.get("outstanding_request")})
    for row in pending:
        if row.get("resume_case") in cases and row.get("for_step"):
            saved_context=sheet_reviews().case_context(root,cases[row["resume_case"]],cases)
            if saved_context.get("return_point"):
                row["return_point"]=saved_context["return_point"]
    if plan.get("formal_delivery"):
        delivery = plan["steps"][-1]
        ancestors = set()
        todo = list(delivery.get("needs", ()))
        while todo:
            predecessor = todo.pop()
            if predecessor not in ancestors:
                ancestors.add(predecessor)
                todo.extend(steps[predecessor].get("needs", ()))
        if not any(steps[key]["owner"] == "review" for key in ancestors):
            raise ValueError("正式交付工序须依赖本批独立校审结果")
    # Inject instructions into the current read only, after checking the original
    # contracts and signatures. Never edit completed steps or a signed old plan.
    if plan.get("assembly_version") or plan.get("sheet_templates"):
        template=sheet_reviews()._sibling("cad_sheet_template")
        common=template.issue_standard()
        for row in pending:
            if row.get("state")=="waiting_dependency" or "operations" not in row:
                continue
            step=steps[row["id"]]
            operation=step.get("operation")
            family=operation if operation in template.library()["families"] else (
                "reference" if operation=="external" else None)
            standard=template.issue_standard(family) if family else common
            row["issue_standard"]=standard
            original=list(row["operations"])
            lines=[standard["setup"]]
            if family:
                lines.append(standard["specific"])
            if operation in ("print","review","release","external","frames","brief") or family:
                lines.extend((standard["scope"],standard["exceptions"]))
            if operation in ("print","review","release"):
                lines.extend((standard["before_plot"],standard["review"]))
            row["operations"]=list(dict.fromkeys(lines+original))
    indexed=sheet_reviews()._sibling('cad_corrections').evidence_rows(plan,list(passed.values())) if cases else []
    active_cases=[sheet_reviews().case_context(root,c,cases) for c in cases.values() if c["state"]=="open"]
    available = [row for row in pending if row["state"] != "waiting_dependency"]
    current = next((row for row in available if row["state"] == "reconcile_request"),
                   next((row for row in available if row["state"] != "waiting_source"),
                        available[0] if available else None))
    return {"task_id": plan["task_id"], "goal": plan["goal"], "scope": plan["scope"], **current_scope(plan),
            "base_version": plan["base_version"], "base_artifact": base_artifact,
            "base_dwg": plan.get("base_dwg"), "source_ref": plan["source_ref"],
            "design_stage": plan["design_stage"], "drawing_type": plan["drawing_type"],
            "constraints": plan.get("constraints", []),
            "correction_index":sheet_reviews()._sibling('cad_corrections').brief(indexed) if indexed else {},
            "sheet_interrupts":active_cases,"queue": plan.get("queue", []), "verified": list(passed.values()), "next": current,
            "remaining": pending, "status": "pending" if pending else "complete",
            "revision": fingerprint(plan),
            "resume_key": fingerprint([plan["task_id"], plan["goal"], plan["scope"], plan["base_version"],
                                       plan.get("constraints", []), passed, current])}


def current_step_context(state, role_step):
    """Return one role's executable step. Full plan and sibling receipts stay in the project record."""
    if not state: return state
    result={k:state[k] for k in ("task_id","goal","scope","original_scope","catalogue_count","base_version","base_artifact","source_ref",
                                 "design_stage","drawing_type","constraints","revision","resume_key","status") if k in state}
    current=state.get("next") or {}
    focus=next((row for row in state["remaining"] if row["id"]==role_step),None)
    result["next"]=focus if focus and focus["id"]==current.get("id") else {k:current[k] for k in ("id","owner","state","action") if k in current} or None
    if focus and focus["id"]!=current.get("id"): result["role_operation"]=focus
    result["verified_count"]=len(state["verified"])
    result["remaining_count"]=len(state["remaining"])
    result["queued_count"]=len(state.get("queue",()))
    if state.get("correction_index"):result["correction_index"]=state["correction_index"]
    if state.get("sheet_interrupts"):
        result["sheet_interrupts"]=[{k:c[k] for k in ("id","sequence","model","origin","sheets","findings",
                     "resume_step","repair","recheck","state","untracked_request","return_point","origin_case","instruction") if k in c} for c in state["sheet_interrupts"]]
    return result


def _validate_queue(plan, state):
    steps = [step["id"] for step in plan["steps"]]
    reserved = set(steps)
    verified = {row["id"] for row in state["verified"]}
    earlier = {}
    for item in plan.get("queue", []):
        after = item.get("after") if isinstance(item,dict) else None
        if after not in steps or after in verified:
            raise ValueError("after 须为尚未结算的原工序 ID")
        additions, targets = item.get("steps"), item.get("resume_before")
        if (not isinstance(additions,list) or not additions or not all(isinstance(s,dict) for s in additions)
                or not isinstance(targets,list) or not targets
                or any(t not in steps[steps.index(after)+1:] for t in targets)):
            raise ValueError("steps 须为工序对象数组，resume_before 须为后续工序 ID 数组")
        # Validate at registration, before any save is attempted.
        prefix = earlier.setdefault(after, list(plan["steps"][:steps.index(after)+1]))
        for addition in additions:
            sid = addition.get("id")
            if not isinstance(sid,str) or sid in reserved or addition.get("result") or addition.get("outstanding_request"):
                raise ValueError("插项需要独立的新工序 ID")
            reserved.add(sid)
        prefix.extend(additions)
        previous = set()
        for step in prefix:
            needs = step.get("needs", [])
            if (not isinstance(needs,list) or any(n not in previous for n in needs)
                    or (step.get("input_from") is not None and step["input_from"] not in needs)):
                raise ValueError("插入点位于本项依赖之前")
            if step["id"] not in steps and (step.get("owner") not in ("execution","review","management")
                    or not step.get("action") or not step.get("accept") or not (
                        step.get("evidence_pending") or isinstance(step.get("receipt_match"),dict)
                        and step["receipt_match"] and step.get("version_field"))):
                raise ValueError("插项缺少责任、动作或本步验收依据")
            previous.add(step["id"])


def retain_progress(current, replacement):
    """Merge only recorded outcomes into a freshly assembled plan of the same task."""
    plan = deepcopy(replacement)
    if not current or current["task_id"] != plan["task_id"]:
        return plan
    if current.get("sheet_interrupts") and (plan.get("sheet_interrupts")!=current["sheet_interrupts"] or
            any(not any(s["id"]==wanted for s in plan["steps"]) for c in current["sheet_interrupts"]
                for wanted in (c["repair"],c["recheck"],c["resume_step"]))):
        raise ValueError("重组计划须保留现有返修及恢复位置")
    updated = {step["id"]:step for step in plan["steps"]}
    for prior in current["steps"]:
        sid = prior["id"]
        if prior.get("outstanding_request") and (sid not in updated or
                updated[sid].get("outstanding_request",prior["outstanding_request"]) != prior["outstanding_request"]):
            raise ValueError("先核在途请求 " + prior["outstanding_request"])
        if sid in updated:
            switching=bool(prior.get("regenerate_compare"))!=bool(updated[sid].get("regenerate_compare"))
            if switching and prior.get('outstanding_request'):
                raise ValueError("先取回在途命令，再切换重生范围 "+sid)
            if switching:continue
            for key in ("result","outstanding_request"):
                if prior.get(key) and key not in updated[sid]:
                    updated[sid][key] = deepcopy(prior[key])
            if updated[sid].get("evidence_pending") and prior.get("result") and prior.get("receipt_match"):
                for key in ("receipt_match","version_field","input_field","saved_path_field","pages_field"):
                    if key in prior:
                        updated[sid][key] = deepcopy(prior[key])
                updated[sid].pop("evidence_pending")
    if "queue" not in plan and current.get("queue"):
        plan["queue"] = deepcopy(current["queue"])
    return plan


def plan_record(plan, root, completion=None):
    """Publish changes to the supplied plan only after every check succeeds."""
    candidate = deepcopy(plan)
    record = record_on_working_copy(candidate, root, completion)
    if completion is not None:
        plan.clear()
        plan.update(candidate)
    return record


def record_on_working_copy(plan, root, completion=None):
    """Validate and edit a private candidate. The caller discards it on any failure."""
    checked={}
    state = resume(plan, root, _checked=checked)
    _validate_queue(plan, state)
    if completion is not None:
        step = next((step for step in plan["steps"] if step["id"] == completion["step"]), None)
        if step is None:
            raise ValueError("回执工序不在当前计划内")
        if step.get("awaiting_source"):
            raise ValueError("待供页需先落实实际来源与页位")
        if step.get("evidence_pending"):
            fields = completion.get("receipt_fields") or {}
            if not (plan.get("assembly_version") == 1 and isinstance(fields,dict)
                    and isinstance(fields.get("receipt_match"),dict) and fields["receipt_match"]
                    and isinstance(fields.get("version_field"),str) and fields["version_field"]
                    and set(fields) <= {"receipt_match","input_field","version_field","saved_path_field","pages_field"}):
                raise ValueError("在本次结算随原回执提供 receipt_fields 的状态条件和版本字段")
            step.update(fields)
            step.pop("evidence_pending")
        cursor = next((row for row in state["remaining"] if row["id"] == step["id"]), None)
        if not cursor or cursor.get("for_step") != completion["for_step"]:
            raise ValueError("原命令对应的工序或前置成果已经改变，先核原回执")
        root = Path(root).resolve()
        path = (root / completion["path"]).resolve()
        if not path.is_relative_to(root) or path.suffix.lower() != ".json":
            raise ValueError("使用本项目已有的 JSON 回执")
        stamp=receipt_stamp(path)
        raw = path.read_bytes()
        receipt = json.loads(raw)
        if receipt_stamp(path)!=stamp:
            raise ValueError("结算期间原回执发生变化")
        step["result"] = {"path": path.relative_to(root).as_posix(), "sha256": hashlib.sha256(raw).hexdigest(),
                          "version": receipt_field(receipt, step["version_field"]), "for_step": cursor["for_step"]}
        import os
        if os.environ.get("CODEX_THREAD_ID"):
            step["result"]["recorded_by"]=os.environ["CODEX_THREAD_ID"]
        checked[("received",path,stamp,step["result"]["sha256"])]=receipt
        if plan.get("assembly_version") == 1:
            step["result"]["criteria"] = fingerprint({key:step.get(key) for key in
                ("receipt_match","input_field","version_field","saved_path_field","pages_field")})
        request = step.get("outstanding_request")
        if request and (completion.get("request_id") != request
                        or receipt.get("request_id", receipt.get("client_request_id")) != request):
            raise ValueError("须核对原在途请求")
        step.pop("outstanding_request", None)
        plan.setdefault("queue",[])
        state = resume(plan, root, _checked=checked)
        if not any(item["id"] == step["id"] for item in state["verified"]):
            raise ValueError("回执未证明该工序的预定结果")
        changed_review=sheet_reviews().after_review(plan,root,step,receipt,state)
        insert_at = plan["steps"].index(step) + 1
        remaining = []
        for item in plan.get("queue", []):
            if item["after"] != step["id"]:
                remaining.append(item)
                continue
            additions = item["steps"]
            if not additions:
                raise ValueError("插项须指定实际工序")
            last = additions[-1]["id"]
            for sid in item["resume_before"]:
                target = next((row for row in plan["steps"][insert_at:] if row["id"] == sid), None)
                if target is None:
                    raise ValueError("插项须指定仍在后续的受影响工序")
                target["needs"] = list(dict.fromkeys([*target.get("needs", []), last]))
                if item.get("updates_input"):
                    target["input_from"] = last
            plan["steps"][insert_at:insert_at] = additions
            insert_at += len(additions)
        changed_queue=len(remaining)!=len(plan["queue"])
        if changed_queue:plan["queue"]=remaining
        if changed_review or changed_queue:
            state = resume(plan, root, _checked=checked)
    marker = "<!-- CAD_DRAWING_PLAN " + json.dumps(plan, ensure_ascii=False, separators=(",", ":")) + " -->"
    return {"project_plan_line": marker, "context": state}
