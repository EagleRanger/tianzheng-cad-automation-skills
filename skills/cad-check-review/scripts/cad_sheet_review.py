"""Sheet review branches and durable interruption points in the existing drawing plan."""
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import time
from contextlib import contextmanager
from functools import lru_cache


@contextmanager
def project_lock(root):
    folder=Path(root)/".project-reasoning"
    folder.mkdir(exist_ok=True,parents=True)
    with (folder/".session-client.lock").open("a+b") as stream:
        if os.name=="nt":
            import msvcrt
            stream.seek(0,2)
            if stream.tell()==0:stream.write(b"0");stream.flush()
            def acquire():
                stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            def release():
                stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            def acquire():fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
            def release():fcntl.flock(stream,fcntl.LOCK_UN)
        end=time.monotonic()+5
        while True:
            try:acquire();break
            except OSError:
                if time.monotonic()>=end:raise TimeoutError("项目原记录正在更新，沿原请求接续")
                time.sleep(.035)
        try:yield
        finally:release()


def key(*values):
    return hashlib.sha256(json.dumps(values,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def cursor_path(root,task,step,signature):
    return Path(root)/".project-reasoning"/"cad-batch-cursors"/(key(task,step,signature)+".json")


def atomic_json(path, data):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(dir=path.parent,prefix=".cursor-",suffix=".tmp")
    try:
        with os.fdopen(fd,"w",encoding="utf8") as f:
            json.dump(data,f,ensure_ascii=False,separators=(",",":"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        Path(name).unlink(missing_ok=True)


@lru_cache(maxsize=2)
def _load_sibling(path,stamp):
    import importlib.util
    spec=importlib.util.spec_from_file_location("_cad_unit_"+path.stem,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sibling(name):
    path=Path(__file__).with_name(name+".py")
    info=path.stat()
    return _load_sibling(path,(info.st_ino,info.st_mtime_ns,info.st_size))


def verify_saved_file(path,version):
    return _sibling("cad_saved_file").verify(path,version)["matches"]


verify_dwg=verify_saved_file  # Existing native clients import this name.


def _method_json(ref):
    path = Path(ref["path"]).resolve(strict=True)
    info = path.stat()
    return _read_method_json(path, ref["sha256"], (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))


@lru_cache(maxsize=32)
def _read_method_json(path, digest, stamp):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Changed method evidence")
    return json.loads(raw)


def _registration_matches(ref, mapping, image_sha):
    audit = _sibling("trace_outline_audit")
    return audit.absolute_registration(ref, audit.pixel_map(mapping), image_sha)["verified"]


def segment_recheck(step,data,version):
    # Bind the source and target spans to the plan, not a smaller candidate-selected denominator.
    try:
        contract=step["segment_review_contract"]
        case=_method_json(data["segment_review_input"])
        if case["drawing"]["sha256"]!=version or any(case[k]!=contract[k] for k in
                ("source","bindings","tolerance_m","endpoint_tolerance_m","endpoint_angle_tolerance_degrees")):
            return False
        return _sibling("fit_source_edges").review_segmentation(case)["requires_revision"] is False
    except (ValueError,KeyError,TypeError,OSError,IndexError):
        return False


def final_outline_result(step, data, version, inputs):
    """Reuse a same-save source audit or reconcile the final version to the original scope."""
    try:
        ref = data.get("final_outline_audit")
        saved = None
        if step.get("trace_from"):
            predecessor = inputs[step["trace_from"]]
            original_ref = json.loads(Path(predecessor["receipt"]).read_bytes())["method_audit"]
            saved = _method_json(original_ref)
            if ref is None and predecessor["version"] == version:
                ref = original_ref
        actual = _method_json(ref)
        if saved and (saved["image_sha256"] != actual["image_sha256"] or
                      saved["observations_sha256"] != actual["observations_sha256"] or
                      set(saved["required_source_ids"]) != set(actual["required_source_ids"])):
            return False
        return method_result({**step,"required_method_audit":"saved_outline"}, {"method_audit":ref}, version)
    except (KeyError, TypeError, ValueError, OSError):
        return False


def _declared_dimension_text_verified(scope, issued, version):
    """Check the specifically commissioned text forms against that sheet's native/print receipt."""
    if not scope:
        return True
    evidence = issued.get("dimension_text_review", {})
    for view, requests in scope.items():
        page = issued["sheets"][view]
        proof = evidence.get(view, {})
        if (proof.get("verified") is not True or proof.get("pending") != []
                or proof.get("drawing_sha256") != version or not page.get("plot_sha256")
                or proof.get("plot_sha256") != page["plot_sha256"] or proof.get("page") != page.get("page")):
            return False
        if (not proof.get("review") or proof["review"] != page.get("review")
                or not verify_saved_file(proof["review"]["path"], proof["review"]["sha256"])
                or not verify_saved_file(page["plot_path"], page["plot_sha256"])):
            return False
        checked = {r["handle"].upper(): r for r in proof["checked"]}
        if len(checked) != len(proof["checked"]):
            return False
        for wanted in requests:
            constraint = {"handle":wanted} if isinstance(wanted, str) else wanted
            result = checked.get(constraint["handle"].upper())
            if (not result or not result.get("ink_evidence") or not result.get("printed_mark")
                    or result["printed_mark"].get("view") != view
                    or str(result["printed_mark"].get("handle","")).upper() != constraint["handle"].upper()
                    or result.get("read_direction_verified") is not True
                    or any(result.get(k) != constraint[k] for k in ("mode", "side") if k in constraint)
                    or (constraint.get("require_near") is True and result.get("inside_near_band") is not True)):
                return False
    return True


def targeted_dimension_text_result(step, data, version):
    # A correction on a light sheet need not pass the full-dimension worklist.
    extra = {view:items for view,items in step.get("required_dimension_text_review", {}).items()
             if view not in step.get("dimension_pages", [])}
    if not extra:
        return True
    try:
        receipt = _method_json(data.get("dimension_text_review_receipt") or data["method_audit"])
        return _declared_dimension_text_verified(extra, receipt.get("issued", receipt), version)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def method_result(step, data, version, inputs=None, definitions=None):
    """Settle new trace/full-dimension contracts against their actual audit and plotted batch."""
    try:
        if str(data.get("verdict", "")).lower() in ("revise","fail","rejected"):
            return False
        audit = _method_json(data["method_audit"])
        if "issued" in audit and audit.get("scope_covered") is not True:
            return False
        audit = audit.get("issued", audit)
        if audit.get("audit") != step["required_method_audit"] or audit.get("verified") is not True:
            return False
        if audit["audit"] == "trace_registration":
            controls = _method_json(audit["controls"])
            matrix = _method_json(audit["transform"])
            if not (version in (audit["image_sha256"], audit["transform"]["sha256"])
                    or data.get("registration_transform_sha256") == audit["transform"]["sha256"]):
                return False
            return (audit["image_sha256"] == step.get("trace_image_sha256", audit["image_sha256"])
                    == audit["source_image"]["sha256"] == controls["image_sha256"] == matrix["image_sha256"]
                    and _registration_matches(audit["controls"], matrix, audit["image_sha256"])
                    and audit["registration"]["verified"] is True
                    and verify_saved_file(audit["source_image"]["path"], audit["image_sha256"])
                    and verify_saved_file(controls["world_controls"]["path"], controls["world_controls"]["sha256"]))
        if audit.get("drawing_sha256") != version:
            return False
        if audit["audit"] == "saved_outline":
            contract = step.get("road_edge_contract")
            if step.get("road_edge_contract_required") or contract is not None or audit.get("verification_mode") == "bilateral_visible_road_edges":
                if not isinstance(contract, dict):
                    return False
                if (audit.get("verification_mode") != "bilateral_visible_road_edges"
                        or audit.get("image_sha256") != contract["source_image_sha256"]
                        or audit.get("observations_sha256") != contract["observations_sha256"]
                        or audit.get("image_sha256") != step.get("trace_image_sha256", audit.get("image_sha256"))
                        or audit.get("tolerance_m") != contract["tolerance_m"]
                        or not audit.get("geometry_reopened_verified")
                        or (contract.get("require_all_sides_measured") and not audit.get("all_sides_measured"))):
                    return False
                return _sibling("trace_road_edges").verify_bilateral_receipt(audit, contract["road_edge_scope"])
            runs = audit["runs"]
            refs = audit["evidence"]
            for key, digest in (("source_image","image_sha256"), ("observations","observations_sha256"), ("native","native_sha256")):
                ref = refs[key]
                if ref["sha256"] != audit[digest] or not verify_saved_file(ref["path"], ref["sha256"]):
                    return False
            controls, review = _method_json(refs["controls"]), _method_json(refs["review"])
            for ref in (controls["world_controls"], review["overlay"]):
                if not verify_saved_file(ref["path"], ref["sha256"]):
                    return False
            if (controls["image_sha256"] != audit["image_sha256"] or review["drawing_sha256"] != version
                    or review["image_sha256"] != audit["image_sha256"]
                    or review["observations_sha256"] != audit["observations_sha256"]):
                return False
            mapping = _method_json(refs["observations"])["transform"]
            if not _registration_matches(refs["controls"], mapping, audit["image_sha256"]):
                return False
            return (bool(runs) and set(runs) == set(audit["required_source_ids"]) and audit["unmapped"] == []
                    and audit["registration"]["verified"] is True and audit["native_version_verified"] is True
                    and audit["image_sha256"] == step.get("trace_image_sha256", audit["image_sha256"])
                    and all(row["material_verified"] is True and row["endpoints_reviewed"] is True
                            and row["verified"] is True and row["final"]["two_way_upper_m"] <= audit["tolerance_m"]
                            for row in runs.values()))
        declared = set(step["dimension_pages"])
        text_scope = {code:items for code,items in step.get("required_dimension_text_review", {}).items() if code in declared}
        if not _declared_dimension_text_verified(text_scope, audit, version):
            return False
        modern = audit.get("viewport_policy") == "one_complete_viewport"
        if step.get("viewport_policy") == "one_complete_viewport" and not modern:
            return False
        if (audit.get("phase") != "all" or set(audit["sheets"]) != declared
                or not audit["source_worklist_verified"] or audit["unassigned_intervals"]):
            return False
        ledger = _method_json(audit["source_worklist"])
        if ledger["drawing_sha256"] != version or not declared <= set(ledger["complete_source_sheets"]):
            return False
        geometry = ledger["geometry_evidence"]
        if not verify_saved_file(geometry["path"], geometry["sha256"]):
            return False
        inventory = _method_json(audit["viewport_inventory"])
        if inventory["drawing_sha256"] != version or declared & set(audit["peer_sheets"]):
            return False
        all_sheets = {**audit["sheets"], **audit["peer_sheets"]}
        roles = {"linear","station_length","arc_length","included_angle_deg","cross_width","radius"}
        required_parts = {"radius" if r["role"]=="radius" else "continuous" for r in ledger["rows"]
                          if r["decision"]=="required" and r["role"] in roles}
        witnesses = {}
        used = set()
        for code, sheet in audit["sheets"].items():
            if (not sheet["verified"] or sheet["missing"] or sheet["unclassified"] or sheet["unexplained_phases"]
                    or "viewport_review" not in sheet or sheet["required"] != len(sheet["marks"])
                    or sheet["printed"] != sheet["required"] or (not modern and not sheet["required"] and not sheet["no_required_reason"])):
                return False
            source_keys = {(str(row["source"]), str(row["segment"]), row["role"]) for row in ledger["rows"]
                           if row["view"] == code and row["decision"] == "required" and row["role"] in roles}
            if source_keys != {(m["source"],str(m["segment"]),m["role"]) for m in sheet["marks"]}:
                return False
            if modern and not ({"continuous","radius"} - required_parts) <= set(sheet["no_required_reason"]):
                return False
            for mark in sheet["marks"]:
                actual_view = mark.get("view", code)
                if actual_view not in all_sheets:
                    return False
                witnesses.setdefault(actual_view, []).append(mark)
                used.add(actual_view)
            if sheet["no_required_reason"]:
                used.add(code)
        plotted = {}
        for sid in step["needs"]:
            definition = (definitions or {}).get(sid, {})
            if definition.get("operation") == "print":
                proof = (inputs or {})[sid]
                receipt = json.loads(Path(proof["receipt"]).read_bytes())
                plotted.update({row["code"]:row for row in receipt[definition.get("pages_field","pages")] if row["code"] in used})
        objects = {}
        for obj in inventory["objects"]:
            objects.setdefault((str(obj["handle"]),obj.get("component",0)), []).append(obj)
        helper_path = Path(__file__).resolve().parents[2]/"cad-dimension-annotation/scripts/viewport_dimension_ink.py"
        info = helper_path.stat()
        edge = _load_sibling(helper_path, (info.st_ino,info.st_mtime_ns,info.st_size))
        import fitz
        for code in used:
            sheet = all_sheets[code]
            row = plotted[code]
            path = row.get("output") or row.get("file") or row.get("pdf") or row.get("path")
            number = row.get("page", row.get("pdf_page",1))
            plot = inventory["plots"][code]
            if (not path or Path(path).suffix.lower() != ".pdf" or number != sheet["page"]
                    or (plot["plot_sha256"],plot["page"]) != (sheet["plot_sha256"],number)
                    or not verify_saved_file(path,sheet["plot_sha256"])):
                return False
            review = _method_json(sheet["review"])
            if (review["view"] != code or review["page"] != number or review["drawing_sha256"] != version
                    or review["plot_sha256"] != sheet["plot_sha256"] or review["actual_sheet_review"] is not True):
                return False
            for part,reason in sheet.get("no_required_reason",{}).items():
                if (ledger.get("no_required_in_view",{}).get(code,{}).get(part) != reason
                        or review.get("no_required_reason",{}).get(part) != reason):
                    return False
            vps = ledger["viewport_ids"][code]
            def identity(m):
                return (str(m["source"]),str(m["segment"]),m["role"],str(m["handle"]),m.get("component",0),
                        m.get("viewport") or (vps[0] if len(vps)==1 else None),str(m["text"]).strip(),tuple(m["box_pt"]))
            raw_marks = {identity(m): m for m in review["marks"] if m.get("role") in roles
                         and m.get("view",code) == code and m.get("ink_state","full") == "full"}
            partial = {(str(m["handle"]),m.get("component",0),m.get("viewport") or (vps[0] if len(vps)==1 else None))
                       for m in review.get("peer_ink",[]) if m.get("state") in ("glyph_fragment","line_fragment")}
            partial.update((str(m["handle"]),m.get("component",0),m.get("viewport") or (vps[0] if len(vps)==1 else None))
                           for m in review["marks"] if m.get("handle") and m.get("ink_state","full") != "full")
            with fitz.open(path) as document:
                if not document.is_pdf or not 1 <= number <= len(document):
                    return False
                page = document[number-1]
                clips = {}
                for mark in witnesses.get(code, ()):
                    obj = (mark["handle"],mark["component"])
                    original = raw_marks.get(identity(mark))
                    if (not original or mark["viewport"] not in vps or (*obj,mark["viewport"]) in partial
                            or (*obj,None) in partial or len(objects.get(obj,())) != 1
                            or objects[obj][0]["role"] != mark["role"]):
                        return False
                    if modern and not edge.evidence_view(inventory,ledger["viewport_ids"],code,original,objects[obj][0],page,clips):
                        return False
        return True
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, OSError):
        return False


def load(path):
    return json.loads(Path(path).read_bytes())


def cut_file(root,case):
    return Path(root)/".project-reasoning"/"cad-batch-cursors"/("cut-"+case["id"]+".json")


def bounded_cut(root,case):
    """An in-flight command is observed by its original native adapter before this immutable cut is sealed."""
    frozen=case.get("cut")
    if frozen is not None: return frozen
    if not case.get("cursor"): return None
    path=cut_file(root,case)
    if not path.is_file():return None
    data=load(path)
    if data.get("case")==case["id"] and data.get("for_step")==case["paused_for_step"]:
        return data
    raise ValueError("原暂停回执的工序身份不符")


def snapshot_cursor(cursor,case_id):
    return {k:cursor[k] for k in ("for_step","session_dir","original_plan","completed","last_saved")} | {"case":case_id}


def case_context(root,case,cases):
    result={k:v for k,v in case.items() if k not in ("cut","supersede_cut","earlier_criteria")}
    origin=cases.get(case.get("origin_case"),case)
    cut=bounded_cut(root,origin)
    cursor=cut
    if not cursor and origin.get("cursor") and Path(origin["cursor"]).is_file():cursor=load(origin["cursor"])
    if cursor:
        completed=[v["request_id"] for v in cursor["completed"]]
        ids=[s["id"] for s in cursor["original_plan"]["steps"]]
        result["return_point"]={"saved":cursor["last_saved"],"completed_ids":completed,
                    "remaining_ids":ids[len(completed):],"inflight":(cursor.get("inflight") or {}).get("id"),
                    "state":"settled" if cut else "observe_original_request"}
    return result


def _codes(step):
    return [s["code"] if isinstance(s,dict) else s for s in step.get("sheets",())]


def planting_result(step, data, version, write_input=None):
    # A stored PASS alone cannot establish the drawing, source scope or affected views.
    import sys
    root = Path(__file__).resolve().parents[2] / "cad-tree-group-annotation" / "scripts"
    sys.path.insert(0, str(root))
    try:
        from planting_batch import check_saved
        requested = set(step["planting_pages"])
        remaining = requested.copy()
        for batch in data.get("planting_batches", []):
            job = _method_json(batch["job"])
            if write_input and job.get("input_sha256") != write_input:
                return False
            export = _method_json(batch["readback"])
            if export.get("drawing_sha256") != version:
                return False
            codes = {v["id"] for v in export["planting_views"]}
            expected_jobs = step.get("planting_job_by_page", {})
            if any(expected_jobs[c]["sha256"] != batch["job"]["sha256"]
                   for c in requested.intersection(codes) if c in expected_jobs):
                return False
            if not requested.intersection(codes):
                continue
            result = check_saved(job, export, batch["dwg"], verify_file=verify_saved_file)
            if codes.intersection(step.get("registered_groundcover_pages",())):
                evidence=result.get("execution",{})
                if evidence.get("route")!="registered" or not evidence.get("source_match"):
                    return False
            if result["status"] != "READY":
                return False
            remaining -= codes
        return not remaining
    except (ValueError, KeyError, TypeError, IndexError, OSError, ImportError):
        return False
    finally:
        sys.path.pop(0)


def review_result(step,data,signature,input_version, saved_version=None):
    if step.get("planting_pages") and data.get("verdict", "pass") == "pass":
        drawing_version = saved_version if step.get("operation") == "plant" else input_version
        if not planting_result(step, data, drawing_version or input_version,
                               input_version if step.get("operation") == "plant" else None):
            return False
    if step.get("coordinate_leader_pairs") and data.get("verdict","pass")=="pass":
        try:
            check=_sibling("plan_native_leaders").saved_coordinate_pairs
            if any(check(pairs,_method_json(data["coordinate_ink_by_page"][code]),code,input_version)["status"]!="MATCH"
                   for code,pairs in step["coordinate_leader_pairs"].items()):
                return False
        except (ValueError, KeyError, OSError, TypeError, IndexError):
            return False
    policies=step.get("text_policy_by_page",{})
    if policies and data.get("verdict","pass")=="pass":
        try:
            template=_sibling("cad_sheet_template")
            scans=data.get("text_inventory_by_page",{})
            if any(template.saved_text_result(policy,scans[code],input_version)["status"]!="MATCH"
                   for code,policy in policies.items()):
                return False
        except (ValueError,KeyError,TypeError,OSError):
            return False
    stage=step.get("review_stage")
    if stage not in ("unit","recheck","book","final_model"): return True
    if stage in ("final_model","book"):
        status=str(data.get("status","")).upper().split("_",1)[0]
        if ("verdict" in data and data["verdict"]!="pass") or status in ("FAIL","FAILED","PARTIAL","REJECTED","UNVERIFIED"):
            return False
    if stage=="final_model":
        if (data.get("review_stage") in ("unit","recheck") or data.get("status")=="SHEET_REVIEWED" or
                data.get("open_in_scope")!=[] or not (data.get("verdict")=="pass" or
                data.get("status") in ("PASS","MODEL_REVIEW_PASS","INDEPENDENT_REVIEW_PASS"))):return False
        rows=data.get(step.get("pages_field","pages"),[])
        return (isinstance(rows,list) and all(isinstance(v,dict) for v in rows)
                and sorted(str(v.get("code")) for v in rows)==sorted(_codes(step)))
    if not isinstance(data.get("drawing_step"),dict) or data["drawing_step"].get("for_step")!=signature:
        return False
    if stage=="book":
        if (data.get("status")!="BOOK_REVIEW_PASS" or data.get("open_in_scope")!=[] or
                not isinstance(data.get("pages"),list) or len(data["pages"])!=len(step["ordered_entries"])):return False
        path=Path(data.get("book_pdf") or ".")
        if not path.is_absolute() or path.suffix.lower()!=".pdf" or not path.is_file():return False
        if not verify_saved_file(path,data.get("sha256")):return False
        import fitz
        try:
            with fitz.open(path) as book:return book.page_count==len(step["ordered_entries"])
        except (OSError,ValueError,RuntimeError):return False
    rows=data.get("pages")
    if (data.get("status")!="SHEET_REVIEWED" or data.get("sha256")!=input_version or not isinstance(rows,list)
            or not all(isinstance(v,dict) and isinstance(v.get("code"),str) for v in rows)
            or sorted(v["code"] for v in rows)!=sorted(_codes(step))):
        return False
    findings=data.get("findings")
    # A recorded visual rejection or missing evidence cannot be cancelled by
    # an empty technical list. Existing visual issues use the same repair loop.
    if data.get("verdict")=="pass":
        if isinstance(data.get("review_basis"),dict) and data["review_basis"].get("status") in ("CONFLICT","UNVERIFIED"):return False
        if any(x.get("missing_required") or x.get("forbidden_content") or x.get("wrong_targets") or x.get("annotation_mismatches")
               or x.get("visual_verdict") in ("revise","unverified") or x.get("visual_findings")
               or x.get("unverified_evidence") for x in rows):return False
        return findings==[]
    if data.get("verdict")!="revise" or not isinstance(findings,list) or not findings:return False
    return all(isinstance(f,dict) and f.get("code") in _codes(step) and
               all(isinstance(f.get(k),str) and f[k].strip() for k in ("issue","expected")) for f in findings)


def _depends(step,source,*,use_version=False):
    if source not in step["needs"]:step["needs"].append(source)
    if use_version:step["input_from"]=source


def merged_result(step,data,inputs,input_version,*,definitions=None):
    if data.get("status")=="VERIFIED_DUAL_SOURCE_SHARED_FACE":
        a,b=data.get("a",{}),data.get("b",{})
        joined,finished=data.get("merge",{}),data.get("reconciled",{})
        guards=data.get("input_guards",{})
        if (not all(side.get("source_thread_id") and side.get("pid") for side in (a,b))
                or a["source_thread_id"]==b["source_thread_id"] or a["pid"]==b["pid"] or any(s.get("status")!="SAVED_AND_REOPENED_BY_SOURCE" for s in (a,b))):
            return False
        if step.get("branch_merge"):
            heads=step["branch_writers"]
            for side,author,model in (("a",a,step["donor_model"]),("b",b,step["main_model"])):
                assigned=(definitions or {}).get(heads[model],{}).get("writer_thread_id")
                if assigned and author["source_thread_id"]!=assigned:return False
                native=load(author["native"])
                if native.get("pid")!=author.get("pid"):return False
                scopes=step["branch_write_scope"][side]
                if any(not any(str(sel.get("handle","")).upper()==op["after"]["h"].upper() and
                               ("segment" not in sel or sel["segment"]==op["after"]["k"]) and "vertex" not in sel
                               for sel in scopes) for op in native.get("ops",())):return False
                if not native.get("ops") or native.get("sha")!=author.get("sha256"):return False
            return (guards.get("ancestor")==a.get("ancestor_sha256")==b.get("ancestor_sha256")==step["ancestor_sha256"]
                    and guards.get("a")==a.get("sha256")==inputs[heads[step["donor_model"]]]["version"]
                    and guards.get("b")==b.get("sha256")==input_version and joined.get("status")=="SAVED"
                    and all(verify_saved_file(side["output"],side["sha256"]) for side in (a,b))
                    and verify_saved_file(joined["output"],joined["sha"]))
        if (joined.get("sha")!=input_version or finished.get("status")!="RECONCILED"
                or not verify_saved_file(finished["output"],finished["sha"])):return False
        opened=load(data["final_reopen"])
        if opened.get("status")!="READ" or opened.get("sha")!=finished["sha"]:return False
        actual={(s["h"],s["k"]):s for s in opened["data"]["segments"]}
        for side in (a,b):
            native=load(side["native"])
            if native.get("sha")!=side["sha256"]:return False
            for operation in native["ops"]:
                state=operation["after"]
                if actual.get((state["h"],state["k"]))!=state:return False
        faces={f["h"]:f for f in opened["data"]["faces"]}
        for kind,label,handle in step["affected_roles"].values():
            area=data.get("area_m2",{}).get(label)
            if not isinstance(area,(float,int)) or not math.isfinite(area):return False
            if kind in ("native_grass_fill","native_paving_fill"):
                face=faces.get(handle)
                if not face or not face.get("associative") or not math.isfinite(face["area"]) or abs(face["area"]-area)>1.e-6:return False
            elif kind not in ("enclosed_grass","enclosed_paving","enclosed_road"):
                return False  # This native receipt cannot certify labels, tables or an unobserved road offset.
        return True
    path=Path(data.get("output") or ".")
    version=data.get("sha256")
    if not path.is_absolute() or path.suffix.lower()!=".dwg" or not path.is_file() or not verify_saved_file(path,version):return False
    if step.get("branch_merge"):
        heads=step["branch_writers"]
        expected_donor=inputs[heads[step["donor_model"]]]["version"]
        if (data.get("ancestor_sha256")!=step["ancestor_sha256"] or data.get("target_sha256")!=input_version
                or data.get("input_sha256")!=expected_donor):
            return False
        if data.get("status")=="REUSED_CURRENT_TARGET":
            target=inputs[heads[step["main_model"]]].get("saved_dwg")
            if version!=input_version or (target and path.resolve()!=Path(target).resolve()):return False
            if expected_donor==step["ancestor_sha256"]:return True
            # Reuse a different-byte donor only when the registered objects were read in each version.
            snapshots={"current_target_sha256":input_version}
            versions={"base":step["ancestor_sha256"],"a":expected_donor,"b":input_version}
            for side,expected in versions.items():
                ref=data.get("readbacks",{}).get(side) or {}
                source=Path(ref.get("path") or ".")
                if not source.is_absolute() or source.suffix.lower()!=".json" or not source.is_file():return False
                raw=source.read_bytes()
                if hashlib.sha256(raw).hexdigest()!=ref.get("sha256"):return False
                snap=json.loads(raw)
                if not isinstance(snap,dict) or snap.get("sha256")!=expected:return False
                snapshots[side]=snap
            scopes=step["branch_write_scope"]
            relations={"drawing_sha256":step["ancestor_sha256"],"decision":"parallel",
                       "a_writes":scopes["a"],"b_writes":scopes["b"],"a_affected":[],"b_affected":[],"deferred_common":[]}
            return _sibling("cad_parallel_edits").three_way(snapshots,relations)["action"]=="reuse_current_target"
        return (data.get("status")=="SAVED_AND_REOPENED" and data.get("conflicts")==[] and version not in (input_version,expected_donor))
    return (data.get("input_sha256")==input_version and data.get("status")=="RECONCILED_AND_REOPENED"
            and isinstance(data.get("checked_nodes"),list) and set(step["affected_nodes"])<=set(data["checked_nodes"])
            and data.get("open_in_scope")==[])


def repair_method(steps, codes, findings, merged_step=None):
    """Keep the archived drawing as input and pick the method from the returned sheet."""
    codes=set(codes)
    if merged_step:
        producers=[merged_step]
    else:
        producers=[st for st in steps if st["owner"]=="execution" and
                   any(isinstance(s,dict) and s.get("mode")=="绘制" and s.get("code") in codes
                       for s in st.get("sheets",()))]
    if not producers:
        return {"module":"visual_review","operations":["核原问题、实改对象与同版图面"]}
    matched=[]
    for issue in findings:
        options=[st for st in producers if issue.get("code") in _codes(st) and (
                 (issue.get("phase") and issue["phase"]==st.get("phase")) or
                 (issue.get("check_id") and issue["check_id"] in st.get("method_ids",())))]
        if len(options)!=1:
            matched=[]
            break
        matched.append(options[0])
    if (len(producers)==1 or (matched and all(st is matched[0] for st in matched))):
        source=matched[0] if matched else producers[0]
        result={k:source[k] for k in ("module","modules","skills","guide","method_ids","method_baseline",
                  "implementation_baseline","procedure_module","phase","procedure_text") if k in source}
    else:
        modules=list(dict.fromkeys(m for st in producers for m in (st.get("modules") or [st["module"]])))
        result={"module":modules[0],"modules":modules,"guide":producers[0].get("guide")}
    result["operations"]=["按退回项及该图位原方法修订","另存后核实改对象、关联图位及原问题"]
    return result


def after_review(plan,root,step,receipt,state):
    """Commit the verdict and its repair branch together, without waiting on a writer."""
    if step.get("review_stage") not in ("unit","recheck"):
        return False
    cases=plan.get("sheet_interrupts",())
    prior=next((c for c in cases if c["recheck"]==step["id"]),None)
    if prior:
        prior["state"]="cleared" if receipt["verdict"]=="pass" else "returned_again"
    if receipt["verdict"]=="pass":
        return prior is not None
    findings=[]
    for finding in receipt["findings"]:
        user_case=next((c for c in reversed(cases) if c.get("origin")=="user" and c["model"]==step["target_model"]
                       and c["state"]!="superseded" and any(finding.get("check_id") and
                       f.get("check_id")==finding["check_id"] and f["code"]==finding["code"]
                       and f["expected"]!=finding["expected"] for f in c["findings"])),None)
        if user_case:
            user_case.setdefault("earlier_criteria",[]).append({"step":step["id"],"finding":finding})
        else:findings.append(finding)
    if not findings:
        if prior:prior["state"]="cleared_by_user_override"
        return True
    joint=next((r for r in plan["steps"] if prior and r["id"]==prior.get("after_merge")),None)
    created=add_case(plan,root,state,step["target_model"],list(dict.fromkeys(f["code"] for f in findings)),findings,"review",
             step["id"],step["result"]["sha256"],receipt["sha256"],prior=prior,after_merge=joint)
    if prior and prior.get("scope_key"):
        for field in ("timing","handles","scope_key","reports","source_steps"):
            if field in prior:created[field]=prior[field]
    return True


def add_user_change(plan,root,change,state):
    if not isinstance(change,dict) or not all(isinstance(change.get(k),str) and change[k].strip()
            for k in ("request_id","instruction")):
        raise ValueError("人工插项须有原指令和稳定的原请求 ID")
    if change.get("parts") is not None:
        parts=change["parts"]
        if not isinstance(parts,list) or not parts or not all(isinstance(p,dict) for p in parts):
            raise ValueError("跨分稿的有序插项需逐项列出图号与要求")
        groups=plan.setdefault("ordered_user_changes",{})
        previous=groups.get(change["request_id"])
        if previous:
            if previous!=key(change):raise ValueError("原人工请求 ID 已绑定不同内容")
            return False
        predecessor=None
        for i,part in enumerate(parts,1):
            sub={**part,"task_id":change["task_id"],"request_id":change["request_id"]+"/"+str(i)}
            if "parts" in part:raise ValueError("请将跨分稿插项按实际先后平列")
            add_user_change(plan,root,sub,state)
            case=next(c for c in plan["sheet_interrupts"] if c.get("user_request")==sub["request_id"])
            if predecessor:
                fix=next(st for st in plan["steps"] if st["id"]==case["repair"])
                _depends(fix,predecessor)
                if fix.get("input_from")!=predecessor:fix["read_prerequisite"]=predecessor
            predecessor=case["recheck"]
        # Keep existing valid order whenever possible. Different model clocks can otherwise
        # put the consumer ahead of its newly declared independent upstream recheck.
        ordered=[];done=set();rest=list(plan["steps"])
        while rest:
            index=next((i for i,v in enumerate(rest) if set(v.get("needs",()))<=done),None)
            if index is None:raise ValueError("插入的跨稿依赖形成循环，原计划不提交")
            step=rest.pop(index);ordered.append(step);done.add(step["id"])
        plan["steps"]=ordered
        groups[change["request_id"]]=key(change)
        return True
    codes=change.get("sheet_codes")
    if not isinstance(codes,list) or not codes or not all(isinstance(c,str) and c for c in codes) or len(set(codes))!=len(codes):
        raise ValueError("人工插项需指定本次实际图号")
    models={step.get("target_model") for step in plan["steps"] if step.get("review_stage")=="unit" and set(codes)&set(_codes(step))}
    joint=None
    if change.get("after_merge_node"):
        joint=next((st for st in plan["steps"] if st.get("branch_reconcile") and change["after_merge_node"] in st["deferred_nodes"]),None)
        if not joint:raise ValueError("指定节点不属于本计划登记的共同下游")
        model=joint["target_model"]
    elif len(models)==1:model=models.pop()
    else:raise ValueError("跨分稿的人工意见用 parts 明确上下序，或用 after_merge_node 指定共同下游")
    known={code for st in plan["steps"] if st.get("review_stage")=="unit" and st.get("target_model")==model for code in _codes(st)}
    if joint:
        batch=next(st for st in plan["steps"] if st.get("branch_merge"))
        known={c for st in plan["steps"] if st.get("review_stage")=="unit" and st.get("target_model") in batch["branch_writers"] for c in _codes(st)}
    if not set(codes)<=known: raise ValueError("人工插项超出本批图号")
    digest=key(change)
    for c in plan.get("sheet_interrupts",[]):
        if c.get("user_request")==change["request_id"]:
            if c.get("instruction_digest")!=digest:raise ValueError("原人工请求 ID 已绑定不同内容")
            return False
    override=change.get("replaces")
    prior=next((c for c in plan.get("sheet_interrupts",()) if c["id"]==override),None) if override else None
    if override and (not prior or prior["model"]!=model or prior["state"]!="open" or
                     not set(prior["sheets"])<=set(codes)):
        raise ValueError("替代意见需指向同稿仍开放的整项，并覆盖原图号")
    if prior:
        prior["state"]="superseded"
        repair_row=next((w for w in state["remaining"] if w["id"]==prior["repair"]),{})
        sig=repair_row.get("for_step")
        if sig:
            path=cursor_path(root,plan["task_id"],prior["repair"],sig)
            if path.is_file():
                cur=load(path)
                token={"id":key(prior["id"],change["request_id"]),"paused_for_step":sig,"cursor":str(path)}
                if not cur.get("inflight"):token["cut"]=snapshot_cursor(cur,token["id"])
                prior["supersede_cut"]=token
        # The earlier in-flight write keeps its original identity and must settle. Its recheck
        # judges the explicit supersession, not mutually exclusive old and new instructions.
        prior["superseded_by"]=change["request_id"]
        prior["replacement_instruction"]=change["instruction"]
    findings=[dict(code=c,issue="用户调整",expected=change["instruction"],check_id=change.get("check_id")) for c in codes]
    case=add_case(plan,root,state,model,codes,findings,"user",None,digest,None,prior=prior,after_merge=joint)
    case.update(user_request=change["request_id"],instruction_digest=digest,instruction=change["instruction"])
    if override:case["replaces"]=override
    if joint:
        next(s for s in plan["steps"] if s["id"]==case["repair"])["after_merge_node"]=change["after_merge_node"]
    return True


def add_case(plan,root,state,model,codes,findings,origin,trigger,evidence,version,prior=None,after_merge=None):
    ordered=plan["steps"]
    for st in ordered:
        if st.get("branch_merge") and model in st["branch_writers"] and any(v["id"]==st["id"] for v in state["verified"]):
            model=st["main_model"]
    cases=plan.setdefault("sheet_interrupts",[])
    by_id={row["id"]:row for row in ordered}
    verified={row["id"]:row for row in state["verified"]}
    pending={row["id"]:row for row in state["remaining"]}
    active=[c for c in cases if c["model"]==model and c["state"]=="open" and bool(c.get("after_merge"))==bool(after_merge)]
    previous=active[-1] if active else prior
    if previous:
        paused=by_id[previous["resume_step"]]
        old_sig=previous["paused_for_step"]
        base=previous["recheck"]
    elif after_merge:
        paused=next(st for st in ordered if st.get("operation")=="print" and st.get("target_model")==model)
        old_sig=pending.get(paused["id"],{}).get("for_step")
        base=after_merge["id"]
    else:
        normal=[row for row in ordered if row.get("target_model")==model and row["owner"]=="execution"
                and row["id"] not in verified and row.get("sheets") and row.get("operation") not in ("print","sheet_repair")]
        if normal:paused=normal[0]
        else:
            join=next((row for row in ordered if row.get("branch_merge") and model in row["branch_writers"] and row["id"] not in verified),None)
            paused=join or next(row for row in ordered if row.get("operation")=="print" and row.get("target_model")==model)
        old_sig=pending.get(paused["id"],{}).get("for_step")
        base=paused["branch_writers"][model] if paused.get("branch_merge") else paused["input_from"]
    trigger=trigger or base
    ident=key(plan["task_id"],trigger,evidence)
    repair="repair."+ident[:16]; recheck="recheck."+ident[:16]
    case=dict(id=ident,model=model,failed=trigger,origin=origin,original_version=version or verified.get(base,{}).get("version"),
              sheets=list(codes),findings=findings,resume_step=paused["id"],paused_for_step=old_sig,
              repair=repair,recheck=recheck,state="open",sequence=len(cases)+1,
              origin_case=(previous.get("origin_case",previous["id"]) if previous else ident))
    if after_merge:case["after_merge"]=after_merge["id"]
    if not previous and old_sig:
        pointer=cursor_path(root,plan["task_id"],paused["id"],old_sig)
        if pointer.is_file():
            native=load(pointer)
            if native.get("for_step")!=old_sig:raise ValueError("在途批次与暂停工序不符")
            case["cursor"]=str(pointer)
            if not native.get("inflight"):
                case["cut"]=snapshot_cursor(native,ident)
        elif paused.get("outstanding_request"):
            case.update(cursor=str(pointer),untracked_request=paused["outstanding_request"],paused_input=pending[paused["id"]]["input_version"])
    cases.append(case)
    needs=list(dict.fromkeys([base,trigger]))
    position=max(ordered.index(by_id[n]) for n in needs)+1
    fix=dict(id=repair,operation="sheet_repair",owner="execution",module="visual_review",target_model=model,
             action="在最近已保存稿上修正本次退回项",accept="另存修订稿并按原问题自检",
             sheets=list(codes),needs=needs,input_from=base,evidence_pending=True,case_id=ident,
             issues=case["findings"],resume_step=paused["id"])
    fix.update(repair_method(ordered,codes,findings,None if origin=="project" else after_merge))
    check=dict(id=recheck,owner="review",operation="review",module="visual_review",target_model=model,
               review_stage="recheck",case_id=ident,needs=[repair],input_from=repair,sheets=list(codes),
               receipt_match={"status":"SHEET_REVIEWED"},version_field="sha256",input_field="sha256",
               action="复审原退项及周围图面，不代执行选参数",accept="本版同窗实印核问题已消、未转移，读图与同类图一致",
               issues=findings)
    positions={code:position for st in ordered if st.get("target_model")==model
               for code,position in st.get("sheet_positions",{}).items() if code in codes}
    check["sheet_positions"]=positions
    ordered[position:position]=[fix,check]
    for st in (fix,check):
        source=by_id.get(base,{})
        for field in ("workstream","session_dir","writer_thread_id"):
            if source.get(field):st[field]=source[field]
    if paused.get("branch_merge"):
        paused["branch_writers"][model]=recheck
        _depends(paused,recheck,use_version=model==paused["main_model"])
    elif paused.get("operation")!="print":
        _depends(paused,recheck,use_version=True)
        paused["resume_case"]=case["origin_case"]
    else:
        # All drawing operations are complete. Rebind this model's final evidence to the repair.
        for row in ordered:
            if row.get("target_model")==model and (row.get("operation")=="print" or row.get("review_stage")=="final_model" or
                    (row.get("operation")=="review" and not row.get("review_stage"))):
                _depends(row,recheck,use_version=True)
        links=by_id.get("links")
        if links: _depends(links,recheck)
    if "review.book" in by_id:_depends(by_id["review.book"],recheck)
    return case
