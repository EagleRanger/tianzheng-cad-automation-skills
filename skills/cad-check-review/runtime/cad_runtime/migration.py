"""Receiver-side command discovery and first-use runs on independent DWG copies."""
from pathlib import Path
import shutil
import tempfile
from .common import check
from .protocol import KINDS, BRIDGE_KINDS, MUTATING_KINDS, SUCCESS, parameter_contract
from .storage import digest, read, atomic_new
from .machine import load_profile
from .bound_edits import release_path, require_entry, supports_reuse, receiver_record

ROOT = Path(__file__).resolve().parents[1]
META = Path(__file__).with_name("release_entries.json")
MARKER = "migration-sample.json"
EDITOR_CHECKS = {"inspect","viewport_camera","viewport_layers","switch","viewport_restore","viewport_freeze"}


def catalog():
    rows = read(META)
    for filename, row in rows.items():
        for kind in row["kinds"]:
            probe = {"layer_pairs":[{"transparency_alpha":128}]} if row["module"] == "viewport_alpha" else {}
            check(kind in KINDS and release_path(kind,probe).name == filename, "MIGRATION_CATALOG_ROUTE_CHANGED:"+kind)
    return rows


def plan(destination=None, selected_kind=None):
    routes = []
    for filename, row in catalog().items():
        items = {}
        for kind, fields in row["kinds"].items():
            if selected_kind and selected_kind != kind:
                continue
            items[kind] = dict(fields, parameters=parameter_contract(kind), reusable=supports_reuse(kind,row["entry"]),
                               metadata=kind in ("source_register","native_details","reference_read"),
                               mutating=kind in MUTATING_KINDS, native_result=SUCCESS.get(kind))
            if selected_kind:
                from .workflow import describe
                guide=describe(kind)
                example=guide.get("examples",{}).get(kind,{}).get("params") or guide.get("params_example_only")
                if example:
                    items[kind]["example_shape_only"]=example
        if items:
            routes.append(dict(row, release_file=filename, kinds=items))
    if destination:
        directory=Path(destination).resolve()
        check(not directory.is_relative_to(ROOT),"TEMPLATES_NEED_SEPARATE_DIRECTORY")
        directory.mkdir(parents=True,exist_ok=True)
        for route in routes:
            # OUTSIDE the runtime root by default; DRAFT can never authorize a write.
            data={"status":"DRAFT","adapter_contract":"V736_NATIVE_EXTENSION_V1","entry":route["entry"],
                  "kinds":list(route["kinds"]),"dll":"<local built DLL>", "sha256":"<local DLL SHA-256>",
                  "build_receipt":"<local .build.json>","reuse_evidence":{},
                  "migration_guidance":route}
            path=directory/route["release_file"]
            if path.exists():
                check(read(path)==data,"TEMPLATE_OUTPUT_EXISTS:"+str(path))
            else: atomic_new(path,data)
    return {"protocol_kinds":len(KINDS), "default_bound":len(BRIDGE_KINDS),
            "session_parameters":{k:parameter_contract(k) for k in sorted(set(KINDS)-BRIDGE_KINDS) if selected_kind in (None,k)},
            "session_channel":sorted(set(KINDS)-BRIDGE_KINDS),"conditional":{"erase":"block targets use bound","viewport_layers":"transparency uses alpha entry"},
            "routes":routes}


def _copy_relative_dependencies(base, staged, config):
    """Carry declared relative DWG/Xref and image paths, without scanning the entire project."""
    copied = {}
    for name, expected in config.get("relative_dependencies", {}).items():
        relative = Path(name)
        check(not relative.anchor and ".." not in relative.parts
              and relative.suffix.lower() in {".dwg",".tif",".tiff",".jpg",".jpeg",".png",".bmp",".pdf",".dgn"},
              "MIGRATION_RELATIVE_DEPENDENCY_PATH")
        source = (base / relative).resolve(strict=True)
        check(source.is_relative_to(base) and source.is_file(), "MIGRATION_DEPENDENCY_OUTSIDE_SAMPLE_SOURCE")
        target = staged / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            shutil.copyfile(source, target)
        check(digest(source) == expected == digest(target), "MIGRATION_DEPENDENCY_CHANGED: " + name)
        copied[relative.as_posix()] = {"source": str(source), "sha256": expected}
    return copied


def _check_dependencies(folder, marker):
    for name, row in marker.get("relative_dependencies", {}).items():
        path = (folder / name).resolve(strict=True)
        original = Path(row["source"]).resolve(strict=True)
        check(path.is_relative_to(folder) and not original.is_relative_to(folder) and
              path.stat().st_nlink == 1 and not path.samefile(original) and
              digest(path) == row["sha256"] == digest(original), "MIGRATION_DEPENDENCY_CHANGED: " + name)


def make_sample(base_job, destination):
    base_job=Path(base_job).resolve(strict=True)
    destination=Path(destination).resolve()
    check(not destination.exists(),"MIGRATION_SAMPLE_EXISTS")
    config=read(base_job)
    check(config["status"]=="READY","MIGRATION_SOURCE_JOB_NOT_READY")
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        staged=Path(scratch)/"sample"
        staged.mkdir()
        originals={}
        def copy_input(raw, expected):
            supplied=Path(raw)
            source=(supplied if supplied.is_absolute() else base_job.parent/supplied).resolve(strict=True)
            check(source.is_file() and source.suffix.lower()==".dwg","MIGRATION_INPUT_MUST_BE_DWG")
            target=staged/source.name
            if source.name in originals:
                check(originals[source.name]=={"source":str(source),"sha256":expected},"MIGRATION_NAME_COLLISION")
            else:
                check(not target.exists(),"MIGRATION_NAME_COLLISION")
                shutil.copyfile(source,target)
                check(digest(target)==expected==digest(source),"MIGRATION_SOURCE_CHANGED")
                originals[source.name]={"source":str(source),"sha256":expected}
            return str(destination/source.name)
        job={"status":"READY","initial_role":config.get("initial_role","garden")}
        if config.get("font_map"):
            job["font_map"]=config["font_map"]
        for k in ("garden","planting","terrain"):
            job[k]=copy_input(config[k],config[k+"_sha256"])
            job[k+"_sha256"]=config[k+"_sha256"]
        check(job["terrain"] not in (job["garden"],job["planting"]),"MIGRATION_TERRAIN_ALIASES_PRIMARY")
        job["references"]={copy_input(p,h):h for p,h in config.get("references",{}).items()}
        atomic_new(staged/"base_job.json",job)
        marker={"base_job_sha256":digest(staged/"base_job.json"),"sources":originals, "scope":"isolated_migration"}
        dependencies = _copy_relative_dependencies(base_job.parent, staged, config)
        if dependencies:
            marker["relative_dependencies"] = dependencies
        atomic_new(staged/MARKER,marker)
        atomic_new(staged/"project-state.json",{})
        staged.rename(destination)
    return {"sample":str(destination),"job":str(destination/"base_job.json"),
            "state":str(destination/"project-state.json"),"job_sha256":marker["base_job_sha256"],"relative_dependencies":sorted(dependencies),"cad_started":False}


def trial_release(binding,kind,params,job,point,build_file):
    folder=Path(binding["session_dir"]).resolve(strict=True)
    marker=read(folder/MARKER)
    check(marker["scope"]=="isolated_migration" and Path(binding["base_job"]).resolve()==folder/"base_job.json"
          and marker["base_job_sha256"]==binding["base_job_sha256"]==digest(folder/"base_job.json"), "MIGRATION_SAMPLE_JOB_MISMATCH")
    _check_dependencies(folder,marker)
    config=read(folder/"base_job.json")
    sources={Path(config[k]).resolve():config[k+"_sha256"] for k in ("garden","planting","terrain")}
    sources.update({Path(p).resolve():h for p,h in config.get("references",{}).items()})
    check(set(marker["sources"])=={p.name for p in sources},"MIGRATION_SAMPLE_INPUT_SET")
    for copy,expected in sources.items():
        original=marker["sources"][copy.name]
        src=Path(original["source"]).resolve(strict=True)
        check(copy.parent==folder and copy.is_file() and copy.stat().st_nlink==1 and not src.is_relative_to(folder) and not copy.samefile(src)
              and original["sha256"]==expected==digest(src),"MIGRATION_SOURCE_NOT_PROTECTED")
    for raw in (point["live_document"],point["last_saved"],job["input"],job["receipt"],
                *(job[k] for k in ("output","save_path","image") if job.get(k))):
        path=Path(raw).resolve()
        check(path.parent==folder,"MIGRATION_PATH_OUTSIDE_SAMPLE")
        if path.exists():
            check(path.stat().st_nlink==1,"MIGRATION_SHARED_FILE")
    return checked_build(kind, params, binding, build_file)
 

def checked_build(kind, params, binding, build_file):
    from cad_components import MODULE_SOURCES
    release_name=release_path(kind, params).name
    row=catalog()[release_name]
    check(kind in row["kinds"],"MIGRATION_KIND_NOT_IN_MODULE")
    env=load_profile(binding["environment"])
    check(Path(env["acad_exe"])==Path(binding["host"]["image"]), "MIGRATION_HOST_CHANGED")
    built=read(build_file)
    check(built["status"]=="COMPILED_NOT_LOADED" and built["module"]==row["module"]
          and built["backend"]==env["backend"],"MIGRATION_BUILD_TARGET")
    check(built["sources"]=={n:digest(ROOT/n) for n in MODULE_SOURCES[row["module"]]},"MIGRATION_MODULE_SOURCE_CHANGED")
    dll=Path(built["dll"]).resolve(strict=True)
    check(dll.is_file() and digest(dll)==built["sha256"],"MIGRATION_DLL_CHANGED")
    require_entry(dll,row["entry"])
    return {"status":"ISOLATED_TRIAL_ONLY","kinds":[kind],"dll":str(dll),"sha256":built["sha256"],
            "entry":row["entry"],"backend":env["backend"],"build_receipt":str(Path(build_file).resolve())}

def measured_value(data, pointer):
    check(isinstance(pointer,str) and pointer.startswith("/"),"MIGRATION_READBACK_FIELD_POINTER")
    for token in pointer[1:].split("/"):
        key=token.replace("~1","/").replace("~0","~")
        if isinstance(data,list):
            check(key.isdecimal() and int(key)<len(data),"MIGRATION_READBACK_FIELD_POINTER")
            data=data[int(key)]
        else:
            check(isinstance(data,dict) and key in data,"MIGRATION_READBACK_FIELD_POINTER")
            data=data[key]
    return data


def readback_form(state_file, request_id, raw_file=None):
    """Fill known identity fields from this trial. Independent measurements remain the reviewer's input."""
    import re
    from .binding import load_binding
    check(re.fullmatch(r"[A-Za-z0-9_-]{1,72}",request_id),"INVALID_REQUEST_ID")
    binding=load_binding(state_file)
    folder=Path(binding["session_dir"]).resolve()
    dispatch=read(folder/(request_id+".dispatch.json"))
    req_path=Path(dispatch["request"]).resolve()
    check(req_path.parent==folder and digest(req_path)==dispatch["request_sha256"],"MIGRATION_REQUEST_CHANGED")
    req=read(req_path)
    kind=req["kind"]
    check(req.get("migration_trial",{}).get("kind")==kind and req["client_request_id"]==request_id,"MIGRATION_TRIAL_REQUIRED")
    job_path=Path(req["job_path"]).resolve()
    check(job_path==folder/(request_id+".job.json") and digest(job_path)==req["job_sha256"],"MIGRATION_JOB_CHANGED")
    job=read(job_path)
    receipt=Path(job["receipt"]).resolve()
    check(receipt.parent==folder,"MIGRATION_RECEIPT_OUTSIDE_SAMPLE")
    native=read(receipt)
    check(native.get("status")==SUCCESS[kind],"MIGRATION_NATIVE_RESULT")
    saved=native.get("output") or native.get("saved")
    output_hash=native["sha256"] if saved else job["input_sha256"]
    check(re.fullmatch(r"[0-9a-fA-F]{64}",output_hash),"MIGRATION_DRAWING_HASH_REQUIRED")
    ref={"path":"","sha256":"","drawing_hash_pointer":"/drawing_sha256"}
    if raw_file:
        raw_file=Path(raw_file).resolve(strict=True)
        read(raw_file)
        ref.update(path=str(raw_file),sha256=digest(raw_file))
        check(ref["sha256"] not in (digest(receipt),digest(job_path),digest(req_path)),"MIGRATION_RAW_READBACK_CHANGED_OR_REUSED")
    result={"kind":kind,"request_id":request_id,"drawing_sha256":output_hash,
            "native_receipt_sha256":digest(receipt),"readback":ref,"checked_values":[],"passed":False}
    if saved or kind in MUTATING_KINDS:
        result["independently_reopened"]=False
    if kind in EDITOR_CHECKS:
        result["editor_verified"]=False
    return result


def qualify(state_file, request_id, build_file, independent_file):
    """Register only one completed native migration request and its independently checked result."""
    import re
    from .binding import load_binding
    check(re.fullmatch(r"[A-Za-z0-9_-]{1,72}",request_id),"INVALID_REQUEST_ID")
    binding=load_binding(state_file)
    folder=Path(binding["session_dir"]).resolve()
    dispatch=read(folder/(request_id+".dispatch.json"))
    req_file=Path(dispatch["request"]).resolve()
    check(req_file.parent==folder and digest(req_file)==dispatch["request_sha256"],"MIGRATION_REQUEST_CHANGED")
    req=read(req_file)
    kind=req["kind"]
    stamp=req.get("migration_trial",{})
    check(req["client_request_id"]==request_id and stamp.get("kind")==kind and stamp.get("build_sha256")==digest(build_file)
          and dispatch["host"]==binding["host"],"MIGRATION_TRIAL_REQUIRED")
    job_file=Path(req["job_path"]).resolve()
    check(job_file==folder/(request_id+".job.json") and digest(job_file)==req["job_sha256"],"MIGRATION_JOB_CHANGED")
    job=read(job_file)
    # Check the original sources and the build again before publishing a local result.
    rec=trial_release(binding,kind,job,job,{"live_document":dispatch["document"],"last_saved":dispatch["saved_path"]},build_file)
    check(dispatch["entry"]==rec["entry"] and dispatch["dll_sha256"]==rec["sha256"],"MIGRATION_DISPATCH_BUILD_CHANGED")
    native_file=Path(job["receipt"]).resolve()
    check(native_file.parent==folder and native_file!=Path(independent_file).resolve(),"MIGRATION_RECHECK_REQUIRED")
    native=read(native_file)
    sent=read(dispatch["dispatch_receipt"])
    check(sent.get("status")=="COMMAND_DISPATCHED_NOT_ACCEPTANCE" and sent.get("pid")==binding["host"]["pid"]
          and Path(sent["request"]).resolve()==req_file, "MIGRATION_TRANSPORT_MISMATCH")
    check(native.get("status")==SUCCESS[kind] and native.get("pid",sent["pid"])==sent["pid"]
          and native.get("source_sha256",job["input_sha256"])==job["input_sha256"],"MIGRATION_NATIVE_RESULT")
    check_path=Path(independent_file).resolve(strict=True)
    fresh=read(check_path)
    # For any operation that actually saves, verify the real output rather than the original job input.
    saved=native.get("output") or native.get("saved")
    output=Path(saved or job["input"]).resolve(strict=True)
    expected=native.get("sha256") if saved else job["input_sha256"]
    check(output.parent==folder and digest(output)==expected,"MIGRATION_RESULT_FILE_CHANGED")
    check(fresh.get("kind")==kind and fresh.get("request_id")==request_id and fresh.get("drawing_sha256")==expected
          and fresh.get("native_receipt_sha256")==digest(native_file) and fresh.get("checked_values")
          and fresh.get("passed") is True,"MIGRATION_INDEPENDENT_VALUES_REQUIRED")
    raw_ref=fresh.get("readback") or {}
    check(raw_ref.get("path") and raw_ref.get("sha256"),"MIGRATION_RAW_READBACK_REQUIRED")
    raw_file=(check_path.parent/Path(raw_ref["path"])).resolve(strict=True)
    raw_sha=digest(raw_file)
    check(raw_sha==raw_ref["sha256"] and raw_sha not in (digest(native_file),digest(check_path),digest(job_file),digest(req_file)),
          "MIGRATION_RAW_READBACK_CHANGED_OR_REUSED")
    raw=read(raw_file)
    check(measured_value(raw,raw_ref.get("drawing_hash_pointer","/drawing_sha256"))==expected,"MIGRATION_READBACK_DRAWING_CHANGED")
    values=fresh["checked_values"]
    check(isinstance(values,list) and all(isinstance(v,dict) and v.get("field") and "expected" in v
          and measured_value(raw,v.get("pointer"))==v["expected"] for v in values),"MIGRATION_NATIVE_VALUE_MISMATCH")
    if saved or kind in MUTATING_KINDS:
        targets={Path(job[k]).resolve() for k in ("output","save_path") if job.get(k)}
        check(fresh.get("independently_reopened") is True and saved and output in targets,"MIGRATION_SAVED_REOPEN_REQUIRED")
    elif native.get("source_sha256_after") is not None:
        check(native["source_sha256_after"]==expected,"MIGRATION_READ_CHANGED_SOURCE")
    if kind in EDITOR_CHECKS:
        check(fresh.get("editor_verified") is True,"MIGRATION_EDITOR_RESULT_REQUIRED")
    rec.update(status="ISOLATED_NATIVE_VERIFIED",adapter_contract="V736_NATIVE_EXTENSION_V1",
               verification={str(native_file):digest(native_file),str(check_path):digest(check_path),str(raw_file):raw_sha})
    dest=receiver_record(binding,release_path(kind,job),kind)
    check(dest is not None,"MIGRATION_BACKEND_REQUIRED")
    dest.parent.mkdir(parents=True,exist_ok=True)
    if dest.exists():
        check(read(dest)==rec,"MIGRATION_DIFFERENT_RESULT_ALREADY_REGISTERED")
    else:
        atomic_new(dest,rec)
    return {"status":"REGISTERED","kind":kind,"entry":rec["entry"],"file":str(dest)}
