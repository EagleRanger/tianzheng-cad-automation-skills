"""Read the exact published job and diagnose a registered dispatch without replaying it."""
import hashlib
import json

from .common import ClientError, check
from .storage import read, same


def checked_job(job_path, expected):
    # Hash and parse the very same buffer even if another process replaces the file.
    raw = job_path.read_bytes()
    check(hashlib.sha256(raw).hexdigest() == expected, "JOB_IDENTITY")
    job = json.loads(raw)
    check(isinstance(job, dict), "JOB_OBJECT_REQUIRED")
    return job


def dispatch_detail(request, request_id, *, fallback="TRANSPORT_EXIT"):
    path = request.parent / (request_id + ".dispatch.receipt.json")
    info = {"id": request_id, "request": str(request), "dispatch_receipt": str(path),
            "stage": "transport", "error": fallback, "send_attempted": None}
    try:
        raw = read(path)
        if (isinstance(raw, dict) and raw.get("status") == "BOUND_DISPATCH_FAILED"
                and isinstance(raw.get("request"), str) and same(raw["request"], request)):
            for key in ("stage", "error", "line", "send_attempted"):
                if key in raw:
                    info[key] = raw[key]
    except (ValueError, OSError, TypeError):
        pass
    return info


class RegisteredDispatchError(ClientError):
    def __init__(self, request, request_id, fallback="TRANSPORT_EXIT"):
        self.record = dispatch_detail(request, request_id, fallback=fallback)
        super().__init__("BOUND_DISPATCH_FAILED: " + str(self.record["error"]) +
                         " (" + str(self.record["stage"]) + ") id=" + request_id)

    def result(self):
        action = "沿同一 ID 查状态和原生回执，核实执行结果前保留原请求。"
        if self.record["error"] == "COM_HOST_MISMATCH":
            action = "核绑定 PID、创建时间、文档和当前窗口归属；若已退出，查启动日志与缺失的外部参照。"
        return {**self.record, "state": "REGISTERED_DISPATCH_UNRESOLVED", "replayed": False,
                "can_resubmit": False, "next": action}


def execution_evidence(drawing, dispatch=None, *, binding=None, expected_kind=None, origin=None, packet=None):
    """Read one existing native save chain. Never send, load a module, or approve a drawing."""
    import re
    from pathlib import Path
    from .bound_edits import verified_release
    from .storage import digest
    from .protocol import SUCCESS
    drawing = Path(drawing).resolve()
    path = Path(dispatch).resolve() if dispatch else drawing.with_suffix(".dispatch.json")
    result = {"route":"unproven", "scope":"one_saved_operation", "reviewed":False, "replay":False}
    if not drawing.is_file():
        return dict(result, reason="DRAWING_MISSING")
    if not path.is_file():
        return dict(result, reason="NO_DISPATCH_RECEIPT")
    try:
        root = path.parent
        def inside(raw):
            f = Path(raw).resolve()
            check(f.parent==root,"EVIDENCE_OUTSIDE_SESSION")
            return f
        d = read(path)
        check(same(root,d["session_dir"]), "SESSION_MISMATCH")
        request_path=inside(d["request"])
        request=checked_job(request_path,d["request_sha256"])
        rid=request["client_request_id"]
        check(re.fullmatch(r"[a-zA-Z0-9_-]{1,72}",rid) and path.name==rid+".dispatch.json","REQUEST_MISMATCH")
        kind=request["kind"]
        if kind not in ("groundcover_create","groundcover_update"):
            return dict(result,reason="OPERATION_NOT_COVERED",operation=kind)
        check(expected_kind in (None,kind),"OPERATION_MISMATCH")
        if packet is not None:
            from .execution_kernel import params_digest
            check(packet["input_sha256"]==d["source_sha256"],"BASE_REVISION_MISMATCH")
            check(request.get("params_sha256") in
                  {params_digest(kind,p) for p in (packet,packet["native_pa"]["params"])},
                  "PAYLOAD_MISMATCH")
        job_path=inside(request["job_path"])
        check(job_path.name==rid+".job.json","JOB_PATH_MISMATCH")
        job=checked_job(job_path,request["job_sha256"])
        check(same(inside(job["input"]),d["saved_path"]) and
              digest(job["input"])==job["input_sha256"]==d["source_sha256"], "INPUT_MISMATCH")
        transport=inside(d["dispatch_receipt"])
        check(transport.name==rid+".dispatch.receipt.json","DISPATCH_RECEIPT_PATH")
        sent=read(transport)
        check(sent["status"]=="COMMAND_DISPATCHED_NOT_ACCEPTANCE" and
              sent["pid"]==d["host"]["pid"] and same(sent["request"],request_path),"DISPATCH_MISMATCH")
        native_path=inside(job["receipt"])
        check(native_path.name==rid+".receipt.json","NATIVE_RECEIPT_PATH")
        native=read(native_path)
        check(native["status"]==SUCCESS[kind] and native["pid"]==sent["pid"],"NOT_SAVED")
        output=inside(job["output"])
        check(same(output,native["output"]) and digest(output)==native["sha256"],"SAVE_MISMATCH")
        if not same(drawing,output):
            check(digest(drawing)==native["sha256"],"DRAWING_MISMATCH")
        changes=native["changes"]
        targets=changes["updated" if kind=="groundcover_update" else "created"]
        check(changes["operation"]==kind and len(targets)==len(job["items"])>0 and
              len(set(targets))==len(targets) and set(targets)=={x["handle"] for x in changes["entities"]},
              "OBJECT_SET_MISMATCH")
        if kind=="groundcover_update":
            check(set(targets)=={i["template_handle"] for i in job["items"]},"UPDATE_TARGET_MISMATCH")
        timeline=request.get("timeline") or {}
        check(timeline.get("request_id",rid)==rid and timeline.get("input_version",d["source_sha256"])==d["source_sha256"],
              "TIMELINE_MISMATCH")
        author=timeline.get("origin_thread_id")
        check(origin is None or (bool(origin) and author==origin),"ORIGIN_MISMATCH")
        result.update(id=rid,operation=kind,origin=author,source_sha256=d["source_sha256"],
                      drawing_sha256=native["sha256"],entry=d["entry"],module_sha256=d["dll_sha256"],
                      targets=targets,saved=True)
        if "migration_trial" in request:
            check(request["migration_trial"]["kind"]==kind,"TRIAL_KIND_MISMATCH")
            return dict(result,route="trial")
        if binding is None:
            state=root/"project-state.json"
            if not state.is_file():
                return dict(result,reason="SESSION_BINDING_REQUIRED")
            binding=read(state)["session_client"]
        check(same(root,binding["session_dir"]) and d["host"]==binding["host"] and
              d["loaded_dll_sha256"]==binding["loaded_dll_sha256"],"HOST_BINDING_MISMATCH")
        # Recheck the registered capability for this exact backend, not a global name.
        release=verified_release(binding,kind,job)
        check(release["status"]=="ISOLATED_NATIVE_VERIFIED" and release["entry"]==d["entry"]
              and release["sha256"]==d["dll_sha256"] and same(release["dll"],d["dll"]),
              "REGISTERED_MODULE_MISMATCH")
        proof=read(release["build_receipt"])
        check(proof["sha256"]==release["sha256"] and proof["module"]=="groundcover","BUILD_MISMATCH")
        runtime=Path(__file__).resolve().parents[1]
        from cad_components import MODULE_SOURCES
        result["source_match"]=proof["sources"]=={p:digest(runtime/p) for p in MODULE_SOURCES["groundcover"]}
        result["route"]="registered"
        if not result["source_match"]:result["reason"]="BUILD_SOURCE_CHANGED"
        return result
    except (ClientError,KeyError,TypeError,ValueError,AttributeError,OSError,ImportError) as exc:
        return dict(result,reason=str(exc)[:220] or type(exc).__name__)


def add_execution_evidence(status, binding, request_id):
    """Attach a proof only on an exact status lookup, never on polling or a broad history read."""
    from pathlib import Path
    for row in status.get("requests",[]):
        if (request_id and row.get("id")==request_id and row.get("state")=="RECEIPTED"
                and row.get("kind") in ("groundcover_create","groundcover_update") and row.get("saved_output")):
            folder=Path(binding["session_dir"])
            status["execution"]=execution_evidence(row["saved_output"],folder/(request_id+".dispatch.json"),
                                                  binding=binding,expected_kind=row["kind"])
    return status
