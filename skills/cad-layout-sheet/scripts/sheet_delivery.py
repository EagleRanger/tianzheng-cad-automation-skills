"""One version-bound job: optional viewport layer changes, SaveAs, named A3 proofs and a review receipt."""
import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path, PureWindowsPath
from time import perf_counter
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "cad-check-review" / "scripts"))
from cad_saved_file import verify as verify_saved
from sheet_replacement import checked_book, difference, replace_pages, validate_pdf
VERSION = "named-a3-delivery/1"
ARX = ("tch_kernal", "tch_PipeBase", "tch_utility", "tch_pipewire", "tch_initstart", "tch_common", "tch3_kernal")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def key(obj):
    data = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def name(value):
    require(isinstance(value, str) and value.strip() == value and value and
            not re.search(r'[<>:"/\\|?*\x00-\x1f]', value) and not value.endswith(".") and
            not PureWindowsPath(value).is_reserved() and value not in (".", ".."), "Invalid file or sheet name")
    return value


def checked_file(value, suffix=None):
    p = Path(value)
    require(p.is_absolute() and p.is_file(), "Missing absolute path: " + str(p))
    require(not suffix or p.suffix.lower() == suffix, "Unexpected file type: " + str(p))
    return p.resolve()


def matches(path, sha):
    return verify_saved(path, sha)["matches"]


def check_keys(value, allowed, required):
    require(isinstance(value, dict) and set(required) <= value.keys() <= set(allowed),
            "Missing or unknown fields; expected " + ", ".join(allowed))


def validate(plan):
    fields = "project request_id step source sha256 sheets stage edits ctb prior resources resources_complete book vector_context batch_id independent_reopen material_display".split()
    check_keys(plan, fields, fields[:7])
    for k in ("project", "step"):
        require(isinstance(plan[k], str) and plan[k].strip(), "Missing " + k)
    name(plan["request_id"])
    if "batch_id" in plan:
        name(plan["batch_id"])
    require(type(plan.get("independent_reopen",False)) is bool,"Invalid independent reopen flag")
    checked_file(plan["source"], ".dwg")
    require(re.fullmatch("[0-9a-f]{64}", plan["sha256"]) and plan["stage"] in ("intermediate", "final"), "Invalid version/stage")
    sheets = plan["sheets"]
    require(isinstance(sheets, list) and sheets, "A sheet list is required")
    for sheet in sheets:
        check_keys(sheet, ("code", "layout"), ("code", "layout"))
        name(sheet["code"])
        require(isinstance(sheet["layout"], str) and sheet["layout"].strip(), "Missing paper layout")
    require(len({s["code"].casefold() for s in sheets}) == len(sheets), "Duplicate sheet code")
    edits = plan.get("edits", [])
    require(isinstance(edits, list), "edits must be a list")
    if plan.get("material_display"):
        import viewport_materials
        display=plan["material_display"]
        require(display.get("dedicated") is True, "Need verified dedicated paving layers")
        require({v["code"] for v in display["views"]}=={v["code"] for v in sheets}, "Wrong display scope")
        edits=plan["edits"]=viewport_materials.edits_for_sheet(display,edits)
    pairs = set()
    for edit in edits:
        fields = ("viewport", "layer", "from_frozen", "to_frozen")
        check_keys(edit, fields, fields)
        require(isinstance(edit["viewport"], str) and re.fullmatch("[0-9A-Fa-f]+", edit["viewport"]) and
                isinstance(edit["layer"], str) and edit["layer"].strip(), "Invalid viewport or layer")
        require(all(type(edit[k]) is bool for k in fields[2:]) and edit["from_frozen"] != edit["to_frozen"],
                "Viewport change needs distinct boolean before/after values")
        pair = (int(edit["viewport"], 16), edit["layer"].casefold())
        require(pair not in pairs, "Duplicate viewport/layer edit")
        pairs.add(pair)
    if plan.get("ctb"):
        checked_file(plan["ctb"], ".ctb")
    require(type(plan.get("resources_complete", False)) is bool and isinstance(plan.get("resources", []), list),
            "Invalid print resource manifest")
    for path in plan.get("resources", []):
        checked_file(path)
    if plan.get("prior"):
        checked_file(plan["prior"], ".json")
    if plan.get("book"):
        require(plan.get("prior"), "Bind the preceding print receipt for sheet replacement")
        require(plan.get("resources_complete") is True, "Register print dependencies before incremental book replacement")
        checked_book(plan["book"], sheets, matches)
    if plan.get("vector_context"):
        ref = plan["vector_context"]
        require(matches(checked_file(ref["path"], ".json"), ref["sha256"]), "Project element binding version changed")


def runtime():
    # Invoking either installed project CLI supplies its current runtime on sys.path.
    from cad_runtime.machine import discover
    from cad_runtime.storage import atomic_new, lock
    return discover(HERE), atomic_new, lock


def module_spec(profile):
    sources = [HERE / "SheetDelivery.cs", HERE / "DimensionSheetPlot.cs"]
    acad = Path(profile["acad_exe"]).parent
    refs = [acad / n for n in ("acmgd.dll", "acdbmgd.dll", "accoremgd.dll")]
    compiler = checked_file(profile["compiler"])
    abi = key([*(digest(p) for p in sources), *[(str(p), p.stat().st_size, p.stat().st_mtime_ns)
                                                  for p in [compiler, *refs]]])
    return "HLCadSheetDelivery_" + abi[:20], sources, refs, compiler


def compile_module(profile, cache, lock, spec=None):
    name, sources, refs, compiler = spec or module_spec(profile)
    # Older deliveries used this exact ABI-qualified filename as part of the plot context.
    # Existing project caches remain usable. New output roots share the machine cache.
    existing = cache / (name + ".dll")
    if existing.is_file():
        return existing, False
    from cad_module_cache import compile_library
    build = compile_library(name, sources, [compiler.parent / "System.Web.Extensions.dll", *refs],
                            compiler, versioned_name=False)
    return Path(build["path"]), not build["cache_hit"]


def plot_context(plan, module, profile):
    paths = list(plan.get("resources", []))
    if plan.get("ctb"):
        paths.append(plan["ctb"])
    return key({"module": module.name, "backend": profile["backend"],
                "ctb": plan.get("ctb"), "files": sorted((str(p), digest(p)) for p in set(paths))})


def prior_scope(plan, context):
    if not plan.get("prior"):
        return {}, set(), {}
    prior = load(plan["prior"])
    allow = bool(plan.get("resources_complete"))
    sheets = {(s["code"],s["layout"]) for s in plan["sheets"]}
    baseline = {}
    if prior.get("schema") == VERSION:
        require(prior["state"] == "READY_FOR_REVIEW" and prior["project"] == plan["project"], "Wrong prior project or state")
        version = prior["saved_sha256"]
        allow = allow and prior["plot_context"] == context and prior["resources_complete"]
        for row in prior["pages"]:
            pair = (row["code"],row["layout"])
            if pair in sheets and matches(row["pdf"],row["pdf_sha256"]):
                baseline[pair] = row
    else:
        book = plan.get("book", {})
        require(matches(plan["prior"],book["prior_receipt_sha256"]) and re.fullmatch(r"PLOTTED_\d+",prior.get("status","")),
                "Archived sheets need their bound native print receipt")
        version = prior["sha256"]
        for row in prior["pages"]:
            pair = (row["code"],row["layout"])
            if pair not in sheets:
                continue
            expected = book["index"][row["code"]]["pdf_sha256"]
            require(pair not in baseline and matches(row["file"], expected), "Archived sheet identity differs")
            allow = allow and bool(plan.get("ctb")) and row.get("ctb") == Path(plan["ctb"]).name and row.get("useStyles") is True
            baseline[pair] = {"pdf": row["file"], "pdf_sha256": expected, "window": row.get("window"), "printed_from":version}
    if plan.get("book"):
        require(baseline.keys() == sheets, "Book lacks original sheets for this registered scope")
    eligible = set(baseline) if allow else set()
    impact = {}
    if plan.get("vector_context"):
        from cad_dispatch_contract import review_views
        ctx = load(plan["vector_context"]["path"])
        require(ctx["current"]["drawing_sha256"] == plan["sha256"] and ctx["previous"]["drawing_sha256"] == version,
                "Project element bindings do not join these two DWG revisions")
        ctx = {k:v for k,v in ctx.items() if k not in ("named_a3","terrain_scope")}
        result = review_views(dict(ctx, stage=plan["stage"],required_views=[s["code"] for s in plan["sheets"]]), revision_paper=True)
        impact = result["vector_review"]
        require(result["scope_resolved"] and not impact["affected_views_outside_context"] and
                set(impact["affected_views"]) <= {s["code"] for s in plan["sheets"]},
                "Changed object or dependent sheet outside the bound register")
        if plan.get("book"):
            require(not (set(result["retired_windows"]) & set(plan["book"]["index"])),
                    "Update the book register for a retired or renumbered sheet")
        # Eligibility for paper uses a validated prior PDF and unchanged print dependencies;
        # a separate intermediate CAD screenshot is unnecessary.
        allowed = {view for view, prior_sha in result["unchanged_print_versions"].items() if prior_sha == version}
        eligible = {s for s in eligible if s[0] in allowed}
    elif version != plan["sha256"]:
        require(not plan.get("book"), "Bind changed objects and sheets from both saved revisions before replacing book pages")
        eligible.clear()
    return baseline, eligible, impact


def revision_events(receipt, data):
    """Physical work evidenced by this named-sheet request, including earlier attempts."""
    receipt=Path(receipt).resolve()
    require(data.get("schema")==VERSION and data.get("state")=="READY_FOR_REVIEW","Unsettled delivery")
    folder=receipt.parent
    def metadata(path):
        # Missing telemetry is reported as unknown; normal version/PDF checks stay mandatory.
        try:
            record=load(path)
            return record if isinstance(record,dict) else {}
        except (OSError,ValueError):
            return {}
    manifest=metadata(folder/"request.json")
    local_scope=manifest.get("request_id")==data.get("request_id") and manifest.get("project")==data.get("project")
    attempts=set(folder.glob("attempt-*")) if local_scope else set()
    if data.get("attempt"):
        attempts.add(Path(data["attempt"]).resolve())
    starts={}
    complete_hosts=local_scope and (bool(attempts) or data.get("host_mode")=="existing_evidence")
    complete_plots=local_scope
    for attempt in sorted(attempts):
        host_file,launch_file=attempt/"host.json",attempt/"start.json"
        native_file=attempt/"native.json"
        if metadata(native_file).get("status")!="COMPLETE":
            complete_plots=False
        host=metadata(host_file)
        if host.get("mode")=="resident_private_batch":
            if host.get("attachment")=="reused":
                continue
            if host.get("attachment")!="started" or not host.get("native_receipt"):
                complete_hosts=False
                continue
            launch_file=Path(host["native_receipt"]).parent/"launch.json"
            kind="necessary_execution" if host.get("start_reason")=="no_previous_bound_host" else "unknown"
        else:
            kind="necessary_independent_reopen" if manifest.get("independent_reopen") else "unknown"
        launch=metadata(launch_file)
        if not launch.get("pid") or (host.get("pid") and host["pid"]!=launch["pid"]):
            complete_hosts=False
            continue
        created=launch.get("created_unix",launch.get("created"))
        identity="launch:"+str(launch_file.resolve())
        if type(launch["pid"]) is int and type(created) in (int,float) and 0<created<1e11:
            try:
                identity=library_runtime("cad_revision_measurement").cad_start_id(launch["pid"],created)
            except (ImportError,OSError,ValueError):
                # Standalone legacy review can still refer to the original launch receipt.
                pass
        starts[identity]=dict(start_id=identity,kind=kind,evidence=str(launch_file))
    printed=[]
    reused=[]
    covered=True
    for row in data.get("pages",[]):
        code=row["code"]
        if row["action"]=="reused":
            reused.append(code)
        elif row["action"]=="printed" and row.get("output") and row.get("request_key") and row.get("pdf_sha256"):
            # A recovery or repeated review sees the original page output again.
            # Two actual plots on separate jobs can produce identical PDF bytes.
            checkpoint=folder/"pages"/(code+".json")
            print_id="page:"+key([str(Path(row["output"]).resolve()),row["request_key"],code])
            printed.append(dict(print_id=print_id,view=code,evidence=str(checkpoint if checkpoint.is_file() else receipt)))
        else:
            covered=False
    covered=covered and bool(data.get("pages")) and len(reused)==data.get("reused") and len(printed)==data.get("printed")
    return dict(cad_starts=list(starts.values()),printed_pages=printed,reused_views=reused,
                coverage=dict(cad_starts=complete_hosts,printed_pages=covered and complete_plots,reused_views=covered))


def review(receipt, *, pages=False):
    path = checked_file(receipt, ".json")
    data = load(path)
    require(data.get("schema") == VERSION and data["state"] == "READY_FOR_REVIEW", "Incomplete delivery")
    require(matches(data["saved"], data["saved_sha256"]), "Saved DWG version changed")
    for page in data["pages"]:
        require(matches(page["pdf"], page["pdf_sha256"]), "Proof changed: " + page["code"])
        if data.get("pdf_check") != "A3-interior/1":
            validate_pdf(page["pdf"])
    if data.get("book"):
        require(matches(data["book"]["path"],data["book"]["sha256"]), "Book version changed")
    result = {k: data[k] for k in ("state", "project", "request_id", "step", "saved", "saved_sha256",
                                    "printed", "reused", "elapsed_s")}
    result["receipt"] = str(path)
    result["revision_events"] = data.get("revision_events") or revision_events(path,data)
    if data.get("book"):
        result["book"] = data["book"]
    if pages:
        result["pages"] = [{"code": s["code"], "layout": s["layout"], "pdf": s["pdf"], "action": s["action"]} for s in data["pages"]]
    return result


def batch_location(output_root,plan):
    if plan.get("batch_id"):
        # Stable even when successive versions have separate job/output directories.
        root=Path(os.environ["LOCALAPPDATA"])/"CadAutomation"/"PrivateBatches"
        return root / key([plan["project"],plan["batch_id"]])[:32]
    return Path(output_root).resolve() / ".cad-sessions" / key([plan["project"]])[:32]


def library_runtime(name):
    from importlib import import_module
    index=load(HERE.parents[1]/"cad-check-review/references/cad-method-index.json")
    library=os.environ.get("CAD_AUTOMATION_ROOT", index["library_root"])
    root=(HERE.parents[1]/library.removeprefix("@skills/") if library.startswith("@skills/") else Path(library))
    scripts=str(root/"scripts")
    if scripts not in sys.path:
        sys.path.insert(0,scripts)
    return import_module(name)


def batch_runtime():
    return library_runtime("cad_private_batch")


def private_batch(location,profile,private_tools):
    return batch_runtime().CadPrivateBatch(location,acad_exe=profile["acad_exe"],
                                           tianzheng_sys=profile["tianzheng_sys"],private_tools=private_tools)


def launch(profile, module, job, attempt, private_tools, atomic_new, batch_dir=None):
    if batch_dir is not None:
        data=load(job)
        batch=private_batch(batch_dir,profile,private_tools)
        return batch.execute("sheet_delivery",drawing=data["copy"],sha256=data["input_sha"],module=module,
                             result_dir=attempt,job_file=job)

    # Use the installed, previously exercised private-desktop adapter and only the CAD it created.
    sys.path.insert(0, str(private_tools))
    from private_cad import run_private
    from yida_native import private_windows
    arx = Path(profile["tianzheng_sys"])
    native = [checked_file(arx / (n + ".arx")) for n in ARX]
    script = attempt / "run.scr"
    # Use environment paths inside the fixed script to support non-ANSI project paths.
    commands = ['(command "_.ARX" "_L" (strcat (getenv "HLCAD_ARX") "/' + path.name + '"))' for path in native]
    commands += ['(command "_.NETLOAD" (getenv "HLCAD_MODULE"))', "HLCADDELIVERYV1", "_.QUIT", "_N", ""]
    script.write_bytes("\r\n".join(commands).encode("ascii"))
    env = {"HLCAD_MODULE": module.as_posix(), "HLCAD_ARX": arx.as_posix(),
           "HLCAD_DELIVERY_JOB": str(job), "HLCAD_DELIVERY_ATTEMPT": str(attempt / "native.json")}

    def dismiss_tip(desktop, pid):
        for wnd in private_windows(desktop, pid):
            if wnd["class"] == "#32770" and wnd["title"] == "日积月累":
                ctypes.windll.user32.PostMessageW(wnd["hwnd"], 0x10, 0, 0)

    def started(identity):
        import psutil
        identity["created"] = psutil.Process(identity["pid"]).create_time()
        atomic_new(attempt / "start.json", identity)
    return run_private(profile["acad_exe"], [load(job)["copy"], "/nologo", "/p", "<<未命名配置>>", "/b", script],
                       arx, env, 180, started, observe=dismiss_tip)


def native_result(folder, native, old, source, profile, module, private_tools, atomic_new, batch_dir=None, independent_reopen=False):
    import psutil
    prior_attempts = sorted(folder.glob("attempt-*"), key=lambda p:p.stat().st_mtime_ns, reverse=True)
    for attempt in prior_attempts:
        dispatch=attempt/"resident-dispatch.json"
        if dispatch.exists() and not (attempt/"host.json").exists():
            # A client may exit between CAD's completion and the outer receipt.
            # Unsettled or mismatching evidence raises without submitting another write.
            recorded=load(dispatch)
            if Path(recorded["native_receipt"]).is_file():
                host=batch_runtime().recover_result(dispatch)
            else:
                require(batch_dir is not None,"Original persistent batch binding is required")
                job=attempt/"job.json"
                require(load(job)["request_key"]==native["request_key"],"Original native job differs")
                # execute reuses the original ID, and only publishes if CAD never received it.
                host=private_batch(batch_dir,profile,private_tools).execute(
                    "sheet_delivery",drawing=attempt/"input.dwg",sha256=native["input_sha"],module=module,
                    result_dir=attempt,job_file=job)
            atomic_new(attempt/"host.json",host)
        if not (attempt / "host.json").exists():
            if (attempt / "start.json").exists():
                started = load(attempt / "start.json")
                if psutil.pid_exists(started["pid"]):
                    require(started.get("created") is not None and
                            psutil.Process(started["pid"]).create_time() != started["created"],
                            "Original private CAD is still active")
            continue
        host = load(attempt / "host.json")
        if dispatch.exists():
            require((attempt/"native.json").is_file(),"Resident command settled without a business receipt: " + str(attempt))
        if not (attempt / "native.json").exists() or host["timed_out"] or host["exit_code"] or host["private_cad_observed_foreground"]:
            continue
        result = load(attempt / "native.json")
        if result.get("status") == "FAILED":
            raise ValueError("Original CAD failure at " + str(result.get("step")) + ": " + str(result.get("error")))
        if result.get("status") == "COMPLETE" and result.get("request_key") == native["request_key"]:
            return result, attempt, 0
    if not independent_reopen and not native["edits"] and all(s["reusable"] for s in native["sheets"]):
        pages = [dict(s, action="reused", affected=False, bound_viewports=[], request_key=native["request_key"],
                      saved_sha256=native["input_sha"], window=old[(s["code"],s["layout"])].get("window"))
                 for s in native["sheets"]]
        return {"status":"COMPLETE","request_key":native["request_key"],"saved_sha256":native["input_sha"],"wrote":False,
                "pages":pages,"rows":[],"save_readback_ms":0,"plot_ms":0}, None, 0
    attempt = folder / ("attempt-" + uuid4().hex[:12])
    attempt.mkdir()
    copy = attempt / "input.dwg"
    shutil.copyfile(source, copy)
    job = attempt / "job.json"
    atomic_new(job, dict(native, copy=str(copy)))
    host = launch(profile, module, job, attempt, private_tools, atomic_new, batch_dir)
    atomic_new(attempt / "host.json", host)
    require(not host["timed_out"] and host["exit_code"] == 0 and not host["private_cad_observed_foreground"],
            "Private CAD did not finish normally: " + str(attempt))
    return load(attempt / "native.json"), attempt, 1


def run(plan_path, output_root, private_tools):
    start = perf_counter()
    plan = load(plan_path)
    validate(plan)
    profile, atomic_new, lock = runtime()
    folder = output_root.resolve() / name(plan["request_id"])
    folder.mkdir(parents=True, exist_ok=True)
    with lock(folder):
        signature = key(plan)
        manifest = folder / "request.json"
        if manifest.exists():
            require(key(load(manifest)) == signature, "Request ID already belongs to different parameters")
        else:
            atomic_new(manifest, plan)
        receipt = folder / "delivery.json"
        if receipt.exists():
            require(matches(plan["source"],plan["sha256"]), "Source version changed since submission")
            result = review(receipt)
            result.update(replayed=False, cad_starts_this_call=0)
            return result
        spec = module_spec(profile)
        context = plot_context(plan, Path(spec[0] + ".dll"), profile)
        old, eligible, impact = prior_scope(plan, context)
        needs_cad = (plan.get("independent_reopen") or plan.get("edits") or
                     any((s["code"],s["layout"]) not in eligible for s in plan["sheets"]))
        module,built = compile_module(profile,output_root.resolve()/".modules",lock,spec) if needs_cad else (None,False)
        prior_job = folder / "native-job.json"
        source = checked_file(plan["source"])
        working = folder / "input.dwg"
        require(not source.is_relative_to(folder) and matches(source, plan["sha256"]), "Source path or version mismatch")
        saved = folder / "saved.dwg"
        sheets = [dict(s, reusable=(s["code"], s["layout"]) in eligible,
                       prior_window=old.get((s["code"],s["layout"]), {}).get("window")) for s in plan["sheets"]]
        native = {"request_key": signature, "input_sha": plan["sha256"], "copy": str(working), "work": str(folder),
                  "saved": str(saved), "edits": plan.get("edits", []), "ctb": Path(plan["ctb"]).name if plan.get("ctb") else "",
                  "sheets": sheets, "plot_context": context}
        if prior_job.exists():
            require(load(prior_job) == native, "Inputs, native implementation or print resources changed during resume")
        else:
            atomic_new(prior_job, native)
        (folder / "pages").mkdir(exist_ok=True)
        completed_before = {q.stem for q in (folder / "pages").glob("*.json")}
        fresh=plan.get("independent_reopen",False)
        location=None if fresh else batch_location(output_root,plan)
        r, attempt, submitted = native_result(folder, native, old, source, profile, module, private_tools, atomic_new, location, fresh)
        host = load(attempt/"host.json") if attempt else {}
        starts = int(bool(submitted) and host.get("attachment")!="reused")
        require(r["status"] == "COMPLETE" and r.get("request_key") == signature, str(r.get("error", "Native result missing")))
        actual = saved if native["edits"] else source
        require(matches(actual,r["saved_sha256"]), "Published DWG differs from native readback")
        require([(s["code"], s["layout"]) for s in r["pages"]] == [(s["code"], s["layout"]) for s in sheets], "Incomplete sheet coverage")
        scoped_viewports = {h.upper() for row in r["pages"] for h in row.get("bound_viewports", [])}
        require({e["viewport"].upper() for e in native["edits"]} <= scoped_viewports, "No registered formal sheet covers a changed viewport")
        delivered = []
        for row in r["pages"]:
            require(row["request_key"] == signature and row["saved_sha256"] == r["saved_sha256"], "Stale native page checkpoint")
            reused = row["action"] == "reused"
            prior = old.get((row["code"], row["layout"]))
            require(not reused or (prior and not row["affected"]), "Missing reuse evidence")
            pdf, wanted = (prior["pdf"], prior["pdf_sha256"]) if reused else (row["output"], row["pdf_sha256"])
            require(matches(pdf,wanted), "PDF version mismatch: " + row["code"])
            validate_pdf(pdf)
            page = dict(row, pdf=pdf, pdf_sha256=wanted,
                        printed_from=(prior.get("printed_from",prior.get("saved_sha256",plan["sha256"])) if reused else r["saved_sha256"]))
            if not reused and prior:
                page["difference"] = difference(prior["pdf"], pdf, folder / "pages" / (row["code"] + ".png"))
            delivered.append(page)
        printed = sum(row["action"] == "printed" for row in delivered)
        result = {"schema": VERSION, "state": "READY_FOR_REVIEW", "project": plan["project"], "request_id": plan["request_id"],
                  "step": plan["step"], "stage": plan["stage"], "input_sha256": plan["sha256"], "saved": str(actual),
                  "saved_sha256": r["saved_sha256"], "pages": delivered, "printed": printed, "reused": len(delivered)-printed,
                  "rows": r["rows"], "native_write_this_attempt": bool(submitted and r["wrote"]), "plot_context": context, "resources_complete": plan.get("resources_complete", False),
                  "attempt": str(attempt) if attempt else None, "compiled": built, "module": str(module) if module else None, "elapsed_s": round(perf_counter()-start, 3),
                  "save_readback_ms": r["save_readback_ms"], "plot_ms": r["plot_ms"]}
        result["vector_impact"] = impact
        result["host_mode"] = host.get("mode","independent_process" if attempt else "existing_evidence")
        result["host_attachment"] = host.get("attachment")
        result["pdf_check"] = "A3-interior/1"
        result["printed_this_call"] = sum(p["action"]=="printed" and p["code"] not in completed_before for p in delivered) if submitted else 0
        result["prior_receipt"] = plan.get("prior")
        result["native_starts_this_call"] = starts
        if plan.get("book"):
            result["book"] = replace_pages(plan["book"], delivered, old, folder, matches, digest)
        result["elapsed_s"] = round(perf_counter()-start, 3)
        from datetime import datetime, timezone
        result["request_utc"] = datetime.fromtimestamp(manifest.stat().st_mtime, timezone.utc).isoformat()
        result["ready_utc"] = datetime.now(timezone.utc).isoformat()
        result["revision_events"] = revision_events(receipt,result)
        atomic_new(receipt, result)
        return {**{k: result[k] for k in ("state", "project", "request_id", "step", "saved_sha256", "printed", "reused", "elapsed_s")},
                "receipt": str(receipt), "book": result.get("book",{}).get("path"), "cad_starts_this_call": starts,
                "revision_events": result["revision_events"]}


def cli(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    action = ap.add_mutually_exclusive_group(required=True)
    action.add_argument("--plan", type=Path)
    action.add_argument("--review", type=Path)
    action.add_argument("--close-batch", type=Path, metavar="PLAN", help="Release only the private batch bound to this plan")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--private-tools", type=Path, default=os.environ.get("CAD_PRIVATE_TOOLS"))
    args = ap.parse_args(argv)
    try:
        if args.review:
            result = review(args.review, pages=True)
        else:
            private_tools = args.private_tools
            if not private_tools:
                from cad_runtime import machine
                for base in Path(machine.__file__).resolve().parents:
                    candidate = base / "CAD自动化/绿化插件测试/命令探针"
                    if (candidate / "private_cad.py").is_file():
                        private_tools = candidate
                        break
            require(private_tools and (private_tools / "private_cad.py").is_file(), "Set CAD_PRIVATE_TOOLS to the installed private-desktop adapter")
            if args.close_batch:
                plan=load(args.close_batch)
                location=batch_location(args.out or args.close_batch.parent / "deliveries",plan)
                if not (location/"active.json").is_file():
                    result={"state":"NO_ACTIVE_BATCH"}
                else:
                    profile,_,_=runtime()
                    result=private_batch(location,profile,private_tools).close()
            else:
                result = run(args.plan, args.out or args.plan.parent / "deliveries", private_tools)
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        return 0
    except (KeyError, TypeError, ValueError, RuntimeError, OSError) as error:
        print(json.dumps({"state": "INCOMPLETE", "error": str(error)}, ensure_ascii=False))
        return 2
