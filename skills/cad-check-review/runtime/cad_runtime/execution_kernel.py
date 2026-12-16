"""CAD execution kernel. The importing package supplies its native, workflow and receipt adapters."""
from contextlib import nullcontext
from pathlib import Path
from datetime import datetime,timezone
import hashlib
import json
import re
import subprocess
import sys
import time
import uuid

from .common import ClientError,check
from .storage import read,digest,same,lock,encode,atomic_new
from .request_io import RegisteredDispatchError
from .host import process_identity
from .receipts import settled


def identity():
    source=Path(__file__).resolve()
    return {"kernel":"cad-execution/1","file":str(source),"sha256":digest(source)}


def params_digest(kind, params):
    raw=json.dumps({"kind":kind,"params":params},ensure_ascii=False,sort_keys=True,allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def submit(adapter, binding, kind, packet, request_id, dry_run, probe, *,
           expected_document=None, expected_sha256=None, batch=False, routing_facts=None,
           checkpoint=None, trial_build=None):
    """Admit, bind to a single saved revision, publish once and leave acceptance to the host."""
    params,repair,planting=request_payload(kind,packet)
    if isinstance(binding,(str,Path)):
        from .binding import load_binding
        binding=load_binding(binding)
    adapter.check_scope(binding,kind)
    folder=Path(binding["session_dir"])
    signature=params_digest(kind,repair if repair is not None else packet)
    with lock(folder):
        wanted={h.upper() for h in params.get("handles",())} if kind in ("inspect","native_details") else set()
        snap=adapter.snapshot(binding,probe,routing_handles=wanted) if wanted and adapter.has_routing else adapter.snapshot(binding,probe)
        previous=[item for item in snap["requests"] if item.get("id")==request_id]
        point=snap.get("saved_checkpoint") or {}
        if expected_document is not None and not (batch and previous):
            check(bool(point.get("live_document")) and same(point["live_document"],expected_document),
                  "EXPECTED_DOCUMENT_MISMATCH: 当前文档与指定图纸不一致")
        if previous:
            check(len(previous)==1 and previous[0].get("params_sha256")==signature,
                  "REQUEST_ID_REUSED_WITH_DIFFERENT_CONTENT")
            if expected_sha256 is not None:
                check(read(previous[0]["job"])["input_sha256"]==expected_sha256,"BATCH_REQUEST_INPUT_CHANGED")
            return {"state":"ALREADY_SUBMITTED","replayed":False,"existing":previous[0],
                    **{k:previous[0][k] for k in ("timeline","timing_observation_state","timing_error") if k in previous[0]}}
        check(re.fullmatch(r"[A-Za-z0-9_-]{1,72}",request_id) is not None,"REQUEST_ID_INVALID")
        if expected_sha256 is not None:
            check(point.get("last_sha256")==expected_sha256,"BATCH_CHECKPOINT_CHANGED")
        job_path=folder/(request_id+".job.json")
        if batch:
            check(not job_path.exists(),"BATCH_REQUEST_UNPROVEN: inspect original job and transport")
        job=adapter.build_job(binding,kind,params,request_id,snap)
        if repair is not None:
            check(repair["input_sha256"]==job["input_sha256"],"ANNOTATION_REPAIR_INPUT_VERSION_CHANGED")
        if planting is not None:
            check(planting.get("input_sha256")==job["input_sha256"],"PLANTING_INPUT_VERSION_CHANGED")
            check_planting(planting)
        needs_route = wanted and (routing_facts or any(r.get("routing_facts") for r in snap["requests"]))
        wrong_space = kind=="linear_dimension_create" and job.get("layout")=="Model" and snap.get("actual_layout") not in (None,"","Model")
        if adapter.has_routing and (needs_route or wrong_space):
            route=adapter.routing_contract().submission_route(kind,job,snap,routing_facts)
            check(route["action"] in ("proceed","use_bound_native_checks"),"ROUTE_BEFORE_SEND:"+json.dumps(route,ensure_ascii=False))
        use_bridge=kind in adapter.BRIDGE_KINDS or (kind=="erase" and all("block" in t for t in params["targets"]))
        raw=encode(job)
        envelope={"kind":kind,"job_path":str(job_path),"job_sha256":hashlib.sha256(raw).hexdigest(),
                  "client_request_id":request_id,"params_sha256":signature}
        release=None
        if use_bridge and adapter.verify_on_prepare:
            release=adapter.select_release(binding,kind,params)
        if dry_run:
            return {"state":"VALIDATED_NOT_SUBMITTED","job":job,"request":envelope}
        if trial_build is not None:
            check(use_bridge,"This operation already uses the session channel; use its usual submission")
            release=adapter.select_trial(binding,kind,params,job,point,trial_build)
            envelope["migration_trial"]={"build_sha256":digest(trial_build),"kind":kind,
                                         "acceptance":"pending_native_result"}
        elif use_bridge and release is None:
            release=adapter.select_release(binding,kind,params)
        guard=adapter.publish_guard(binding,kind,request_id,params,checkpoint) if adapter.publish_guard else nullcontext()
        with guard:
            if job_path.exists():
                check(job_path.read_bytes()==raw,"PREPARED_JOB_CONFLICT")
            else:
                adapter.atomic_new(job_path,job)
            check(adapter.digest(job_path)==envelope["job_sha256"],"FINAL_JOB_HASH_MISMATCH")
            live=read(folder/"session_status.json")
            check(isinstance(live,dict) and live.get("status")=="READY_SAME_DOCUMENT"
                  and all(live.get(k)==point.get(k) for k in ("last_saved","last_sha256","live_document","pid"))
                  and not (folder/"session_failure.json").exists() and not (folder/"request.json").exists(),
                  "SESSION_CHANGED_BEFORE_PUBLISH")
            envelope.update(adapter.begin_timing(binding,envelope,job,use_bridge))
            extra={}
            if use_bridge:
                from .bound_edits import publish
                extra=publish(binding,envelope,job_path,point,release=release)
            else:
                adapter.atomic_new(folder/"request.json",envelope)
            return {"state":"SUBMITTED","request_id":request_id,"receipt":job["receipt"],"saved":False,
                    "next":"沿同一 ID 用 status --id 等待原生回执",**adapter.observe_request_timing(envelope,job),**extra}


def request_payload(kind, packet):
    """Decode one supported envelope, then apply the native parameter contract."""
    check(isinstance(packet, dict), "PARAMS_OBJECT_REQUIRED")
    repair = packet.get("annotation_repair")
    planting = packet if packet.get("planting_scope")=="planting_batch" else None
    if "annotation_repair" in packet:
        check(set(packet)=={"annotation_repair"} and isinstance(repair,dict)
              and repair.get("kind")==kind, "ANNOTATION_REPAIR_KIND_MISMATCH")
        check(isinstance(repair.get("input_sha256"),str) and
              re.fullmatch("[0-9a-fA-F]{64}", repair["input_sha256"]), "ANNOTATION_REPAIR_INPUT_VERSION_REQUIRED")
        params = repair.get("params")
    elif planting is not None:
        native = planting.get("native_pa")
        check(isinstance(native,dict) and native.get("kind")==kind
              and kind in ("groundcover_create","groundcover_update"), "PLANTING_NATIVE_KIND_MISMATCH")
        params = native.get("params")
    else:
        params = packet
    from .protocol import validate
    validate(kind, params)
    return params, repair, planting


def check_planting(planting):
    if planting is None:
        return
    import sys
    skill_scripts = Path(__file__).resolve().parents[3] / "cad-tree-group-annotation" / "scripts"
    check((skill_scripts / "planting_batch.py").is_file(), "PLANTING_METHOD_NOT_INSTALLED")
    sys.path.insert(0, str(skill_scripts))
    try:
        from planting_batch import check_write
        result = check_write(planting)
        check(result["status"]=="READY", "PLANTING_BATCH_NEEDS_REPAIR: cad.py planting write")
    finally:
        sys.path.pop(0)


def snapshot(binding, probe, read_records, *, routing_handles=None, primary_roles=None):
    folder = Path(binding["session_dir"])
    result = {"session_dir": str(folder), "state": "HOLD", "can_submit": False, "issues": [], "warnings": [], "requests": []}
    if binding.get("startup_selection"):
        result["startup_selection"] = binding["startup_selection"]
    try:
        result["requests"] = read_records(folder,routing_handles=routing_handles) if routing_handles else read_records(folder)
        if binding.get("environment"):
            check(digest(binding["environment"]) == binding.get("environment_sha256"), "MACHINE_ENVIRONMENT_CHANGED")
        check(digest(binding["base_job"]) == binding["base_job_sha256"], "BASE_JOB_CHANGED")
        config = read(binding["base_job"])
        check(isinstance(config,dict), "BASE_JOB_OBJECT_REQUIRED")
        # The launcher removes its trusted DLL after CAD exits. Report the dead
        # host first instead of misdiagnosing that cleanup as the root failure.
        check(probe(binding["host"]["pid"]) == binding["host"], "HOST_IDENTITY_CHANGED")
        roles = primary_roles(config) if primary_roles else ("garden","planting")
        embedded = config.get("terrain_mode")=="embedded"
        if not embedded and (not primary_roles or config.get("terrain")) and any(same(config["terrain"], config[k]) for k in roles):
            result["warnings"].append("TERRAIN_ALIASES_PRIMARY_DRAWING: 旧会话把地形字段指向主图；READY只代表队列可用，真实外参/定位未验证，不据此判断图纸正确")
        check(digest(binding["loaded_dll"]) == binding["loaded_dll_sha256"], "LOADED_DLL_CHANGED")
        if not (folder / "session_status.json").exists():
            result["state"] = "STARTING_OR_BOOT_FAILED"
            raise ClientError("尚无原生就绪回执；只核本次启动输出，不启动第二个宿主")
        status = read(folder / "session_status.json")
        check(isinstance(status,dict), "NATIVE_STATUS_OBJECT_REQUIRED")
        result["actual_layout"]=status.get("layout")
        result["saved_checkpoint"] = {k: status.get(k) for k in ("last_saved", "last_sha256", "live_document", "pid")}
        check(status['pid']==binding['host']['pid'], "HOST_IDENTITY_CHANGED")
        check(status.get("status") == "READY_SAME_DOCUMENT", "NATIVE_NOT_READY")
        if embedded:
            check(status.get("terrain_mode")=="embedded" and status.get("xref_count")==0,"EMBEDDED_NATIVE_PROOF_REQUIRED")
        check(same(Path(status["last_saved"]).parent, folder) and Path(status["last_saved"]).is_file(), "CHECKPOINT_MISSING_OR_OUTSIDE_SESSION")
        check(bool(re.fullmatch(r"[a-f0-9]{64}", status["last_sha256"])), "CHECKPOINT_HASH_INVALID")
        if (folder / "session_failure.json").exists():
            result["failure_receipt"] = str(folder / "session_failure.json")
            raise ClientError("NATIVE_FAILURE: 失败回执优先于旧READY；禁止原样重试")
        result["native_ready"] = True
        status_time = (folder/"session_status.json").stat().st_mtime_ns
        for rec in result["requests"]:
            if rec["state"] == "RECEIPTED" and rec["kind"] == "switch":
                # 切换回执写在Open之前，必须等同一宿主State更新后才算可续发。
                if status_time <= rec["observed_mtime_ns"]:
                    rec["state"] = "SWITCH_NOT_SETTLED"
        # A native writer can still be rotating a receipt after the directory scan.
        if (folder/"request.json").exists() and not any(Path(r["request"]).name=="request.json" for r in result["requests"]):
            raise ClientError("QUEUE_CHANGED_DURING_READ: 原生队列已有新请求，沿原号复核")
        pending = [r for r in result["requests"] if not settled(r)]
        if pending:
            result["state"] = "PENDING_OR_UNSETTLED"
            result["issues"].append("已有排队、受理未回执或未核实请求；先沿原回执处理，不能重发/再发")
        else:
            result["state"] = "READY"; result["can_submit"] = True
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result["issues"].append(str(exc))
    result["next_action"] = "按唯一清单当前项，参数确定后submit一次（自动校验）；草案预演才用prepare" if result["can_submit"] else "读取本结果指出的具体回执/未决请求；同宿主不续发，不重扫历史、不自行重启"
    if result['state']=='PENDING_OR_UNSETTLED':
        result['next_action']='沿原请求status确认后态；未settle或等待超时本身不是故障，不重发、不重启、不回传管理。独立项继续；原生错误、进程退出或确证无响应再上报具体异常。'
    if any(r.get("dispatch_failure") for r in result["requests"]):
        result["next_action"]="按原请求 dispatch_failure 的 stage、error 核宿主与发送后态。沿同号读回，禁止重复写。"
    return result


def observe_status(snapshot, binding, request_id=None, seconds=0, *, probe=process_identity):
    """Wait on one actual result file. Reconcile through the normal snapshot when it changes."""
    import time
    import math
    from .receipts import status_view
    check(math.isfinite(seconds) and 0<=seconds<=900, "STATUS_WAIT_OUT_OF_RANGE")
    check(not seconds or request_id, "STATUS_WAIT_REQUIRES_ID")
    deadline=time.monotonic()+seconds

    def current():
        snap=snapshot(binding,probe)
        if any("QUEUE_CHANGED_DURING_READ" in s for s in snap["issues"]):
            snap=snapshot(binding,probe)
        if request_id and snap.get("issues") and not any(r.get("id")==request_id for r in snap["requests"]):
            return {**snap,"requested_id":request_id,"replayed":False}
        return status_view(snap,request_id)

    first=current()
    if not seconds or first["state"]!="PENDING_OR_UNSETTLED":
        return first
    row=next((r for r in first["requests"] if r.get("id")==request_id),None)
    if not row or row.get("dispatch_failure") or row["state"] not in ("QUEUED","ACCEPTED_UNSETTLED"):
        return first
    folder=Path(binding["session_dir"])
    receipt=Path(row["receipt"])
    failure=folder/"session_failure.json"
    dispatch=folder/(request_id+".dispatch.receipt.json")
    interval=.08
    next_host_check=time.monotonic()+1
    while time.monotonic()<deadline:
        if receipt.is_file() or failure.exists():
            break
        if dispatch.is_file():
            try:
                detail=read(dispatch)
                if isinstance(detail,dict) and detail.get("status")=="BOUND_DISPATCH_FAILED":
                    break
            except (OSError,ValueError):
                pass
        if time.monotonic()>=next_host_check:
            try:
                if probe(binding["host"]["pid"])!=binding["host"]:
                    break
            except (ValueError,OSError):
                break
            next_host_check=time.monotonic()+2
        time.sleep(max(0,min(interval,deadline-time.monotonic())))
        interval=min(.8,interval*2)
    result=current()
    result["wait_expired"]=time.monotonic()>=deadline and any(
        r.get("id")==request_id and not settled(r) for r in result.get("requests",[]))
    return result


def brief_status(result):
    """Keep unsettled identities and real evidence; omit repeated host history and timing payloads."""
    keys=("state","can_submit","requested_id","request_counts","issues","warnings","failure_receipt",
          "replayed","wait_expired","next_action")
    data={key:result[key] for key in keys if key in result}
    point=result.get("saved_checkpoint") or {}
    if point:data["checkpoint"]={k:point.get(k) for k in ("last_saved","last_sha256","pid")}
    fields=("id","kind","state","receipt","dispatch_failure","error","saved_output")
    data["requests"]=[{k:r[k] for k in fields if r.get(k) is not None} for r in result["requests"]]
    return data


def publish(runtime, binding, envelope, job_path, point, release, load_profile):
    folder=Path(binding['session_dir']);request_id=envelope['client_request_id']
    # Archive registration is already an accepted request. Never feed an unknown
    # kind to the older idle-pump's request.json, and never replay this dispatch.
    profile = load_profile(binding["environment"]) if binding.get("environment") else None
    if profile:
        check(Path(profile["acad_exe"]) == Path(binding["host"]["image"]), "BOUND_PROFILE_HOST_MISMATCH")
        proof = Path(release["dll"]).with_suffix(".build.json")
        if proof.is_file():
            built = read(proof)
            check(built.get("backend") == profile["backend"] and built.get("sha256") == release["sha256"], "BOUND_MODULE_BUILD_MISMATCH")
        if release.get("backend"):
            check(release["backend"] == profile["backend"], "BOUND_MODULE_BACKEND_MISMATCH")
    request=folder/('request_bound_'+uuid.uuid4().hex+'.json')
    atomic_new(request,envelope)
    try:
        manifest_path=folder/(request_id+'.dispatch.json')
        manifest={'request':str(request),'request_sha256':digest(request),
                  'loaded_dll':binding['loaded_dll'],'loaded_dll_sha256':binding['loaded_dll_sha256'],
                  'session_dir':str(folder),'host':binding['host'],'document':point['live_document'],
                  'source_sha256':point['last_sha256'],'saved_path':point['last_saved'],
                  'dll':release['dll'],'dll_sha256':release['sha256'],
                  'dispatch_receipt':str(folder/(request_id+'.dispatch.receipt.json'))}
        if profile:
            manifest["com_progid"] = profile["com_progid"]
        if 'entry' in release:manifest['entry']=release['entry']
        atomic_new(manifest_path,manifest)
        q=lambda s:"'"+str(s).replace("'","''")+"'"
        script=folder/(request_id+'.dispatch.ps1')
        with script.open('x',encoding='utf-8-sig') as f:
            f.write("$ErrorActionPreference='Stop'\n& "+q(runtime/'invoke_bound_cad_module.ps1')+' -Manifest '+q(manifest_path)+'\nif($LASTEXITCODE){exit $LASTEXITCODE}\n')
        # These timestamps bracket the existing transport invocation, not native
        # acceptance/start/save or the internal COM SendCommand call.
        transport_started_utc=datetime.now(timezone.utc).isoformat().replace("+00:00","Z")
        transport_started_ns=time.monotonic_ns()
        result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',
            str(runtime/'run_private_cad_script.ps1'),'-Desktop','HLBase736_'+binding['base_job_sha256'][:12],'-Script',str(script)],
            capture_output=True,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except (subprocess.TimeoutExpired, OSError, KeyError, TypeError, ValueError) as exc:
        raise RegisteredDispatchError(request, request_id, type(exc).__name__) from exc
    transport_elapsed_ms=(time.monotonic_ns()-transport_started_ns)/1_000_000
    transport_returned_utc=datetime.now(timezone.utc).isoformat().replace('+00:00','Z')
    if result.returncode:
        raise RegisteredDispatchError(request, request_id)
    return {'transport':'bound_native_extension','request':str(request),'dispatch':str(manifest_path),'replayed':False,
            'caller_transport':{'client_request_id':request_id,
                'owner_host':binding['host'],'input_version':point.get('last_sha256'),
                'started_utc':transport_started_utc,'returned_utc':transport_returned_utc,
                'elapsed_monotonic_ms':transport_elapsed_ms,'clock_scope':'caller_transport_invocation'}}


def submit_private_radius(folder, request_id, job, *, source_sha256, module, module_sha256,
                          dispatch, dry_run=False):
    """One native SaveAs in a dedicated host. The project owner alone supplies the host callback.
    No simulated resident session. Preserve the request on uncertain transport; never replay it.
    """
    import math
    folder = Path(folder).resolve(strict=True)
    check(re.fullmatch(r"[A-Za-z0-9_-]{1,72}",request_id) is not None,"REQUEST_ID_INVALID")
    check(isinstance(job,dict) and job.get("annotationModule")=="dimension","RADIUS_MODULE")
    check(isinstance(job.get("items"),list) and job["items"],"RADIUS_ITEMS")
    module=Path(module).resolve(strict=True)
    check(module.suffix.lower()==".dll" and digest(module)==module_sha256,"RADIUS_BINARY_CHANGED")
    files=[]
    for key,ext in (("input",".dwg"),("output",".dwg"),("receipt",".json")):
        p=Path(job[key])
        check(p.is_absolute() and p.resolve().parent==folder and p.suffix.lower()==ext and not p.is_symlink(),
              "RADIUS_SAME_WORK_FOLDER: "+key)
        files.append(p.resolve())
    source,output,receipt=files
    check(len(set(files))==3 and job.get("sha256")==source_sha256 and
          re.fullmatch("[a-f0-9]{64}",source_sha256) is not None,"RADIUS_PATH_OR_SOURCE")
    seen=set()
    for item in job["items"]:
        keys=("existing","source","template","viewport")
        check(all(isinstance(item.get(k),str) and re.fullmatch("[0-9a-fA-F]+",item[k]) for k in keys)
              and item["existing"].upper() not in seen,"RADIUS_ROOT_MISSING_OR_REPEATED")
        seen.add(item["existing"].upper())
        check(type(item.get("segment")) is int and item["segment"]>=0 and
              all(type(item.get(k)) in (int,float) and math.isfinite(item[k]) and item[k]>0
                  for k in ("paperScale","leaderH","measurement")) and
              type(item.get("fraction")) in (int,float) and 0<=item["fraction"]<=1 and
              all(type(item.get(k)) is int and item[k] in (-1,1) for k in ("side","textSide")) and
              all(isinstance(item.get(k),str) and item[k].strip() for k in ("sourceLayer","layer","sheet")),
              "RADIUS_FINITE_ARC_OR_SCALE")
    ticket=folder/(request_id+".job.json")
    marker=folder/"private-radius.request.json"
    check(receipt not in (ticket,marker) and ticket!=marker,"RADIUS_RESERVED_PATH")
    signature=params_digest("native_radius_saveas",{"job":job,"module":module_sha256})
    with lock(folder):
        if marker.exists():
            prior=read(marker)
            check(prior.get("id")==request_id and prior.get("signature")==signature and
                  ticket.is_file() and digest(ticket)==prior["job_sha256"],"RADIUS_REQUEST_CONFLICT")
            return {"state":"ALREADY_SUBMITTED","replayed":False,"receipt":str(receipt)}
        check(not any(p.exists() for p in (output,receipt,ticket,folder/"request.json",folder/"session_status.json")),
              "RADIUS_OUTPUT_OR_SESSION_EXISTS")
        check(source.is_file() and source.stat().st_nlink==1 and digest(source)==source_sha256,
              "RADIUS_ISOLATED_INPUT_CHANGED")
        info={"id":request_id,"kernel":identity(),"signature":signature,"module_sha256":module_sha256,
              "job_sha256":hashlib.sha256(encode(job)).hexdigest(),"input_sha256":source_sha256}
        if dry_run:
            return {"state":"VALIDATED_NOT_SUBMITTED",**info}
        check(callable(dispatch),"RADIUS_NO_OWNER_TRANSPORT")
        atomic_new(ticket,job)
        check(digest(ticket)==info["job_sha256"] and digest(module)==module_sha256,"RADIUS_READY_CHANGED")
        atomic_new(marker,{**info,"sent_at":datetime.now(timezone.utc).isoformat()})
        t=time.perf_counter()
        host=dispatch(ticket)
        elapsed=round((time.perf_counter()-t)*1000)
        check(isinstance(host,dict) and host.get("exit_code")==0 and host.get("timed_out") is False and
              host.get("private_cad_observed_foreground") is False,"RADIUS_HOST_NOT_CONFIRMED")
        check(receipt.is_file() and output.is_file() and not output.is_symlink() and not receipt.is_symlink()
              and digest(ticket)==info["job_sha256"],"RADIUS_OUTPUT_UNPROVEN")
        result=read(receipt)
        check(result.get("status")=="SAVED_PENDING_REOPEN_AND_PLOT" and not result.get("unresolved") and
              same(result["input"],source) and same(result["output"],output) and
              result.get("input_sha256")==source_sha256 and result.get("sha256")==digest(output),
              "RADIUS_RESULT_WRONG_VERSION")
        actual=result["results"]
        roots={x["h"].upper():x for x in actual}
        check(len(actual)==len(roots)==len(seen) and set(roots)==seen,"RADIUS_RESULT_SCOPE")
        for row in job["items"]:
            actual=roots[row["existing"].upper()]
            check(actual["type"]=="TDbRadiusDim" and
                  all(actual[k]==row[k] for k in ("sheet","viewport","source","segment","template","layer")) and
                  math.isclose(actual["radius_m"],row["measurement"],rel_tol=1e-10,abs_tol=1e-10),
                  "RADIUS_RESULT_NOT_BOUND")
        return {**info,"state":result["status"],"host_ms":elapsed,"host":host,"output_sha256":result["sha256"],
                "receipt":str(receipt),"next":"核独立重开原生差量及受影响图幅。"}
