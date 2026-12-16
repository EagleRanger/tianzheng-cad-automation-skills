"""Build a native job from parameters and the bound checkpoint; no writes."""
from pathlib import Path
import os,re
from .common import check
from .storage import read,same,digest
from .protocol import validate,MUTATING_KINDS
from .receipts import request_records

def approved_sources(binding, records=None):
    config = read(binding["base_job"])
    result = {os.path.normcase(str(Path(config[k]).resolve())): config[k + "_sha256"] for k in ("garden", "planting")}
    for path,value in config.get('references',{}).items():
        check(same(Path(path).parent,binding['session_dir']),'REFERENCE_OUTSIDE_SESSION')
        result[os.path.normcase(str(Path(path).resolve()))]=value
    if records is None:
        records = request_records(Path(binding["session_dir"]))
    for rec in records:
        if rec["state"] != "RECEIPTED": continue
        receipt = read(rec["receipt"])
        if rec['kind']=='source_register':
            # Only the same live adapter can consume its in-memory registration.
            dispatch=read(Path(binding['session_dir'])/(rec['id']+'.dispatch.json'))
            if dispatch['host']==binding['host'] and dispatch['loaded_dll_sha256']==binding['loaded_dll_sha256']:
                registered=receipt['registered_path']
                check(same(Path(registered).parent,binding['session_dir']),'REFERENCE_OUTSIDE_SESSION')
                result[os.path.normcase(str(Path(registered).resolve()))]=receipt['registered_sha256']
        saved = receipt.get("output") or receipt.get("saved")
        if saved: result[os.path.normcase(str(Path(saved).resolve()))] = receipt["sha256"]
        if rec['kind'] in ('base_replace','model_import'):
            changes=receipt.get('changes',{});baseline=changes.get('input_snapshot')
            if baseline and same(Path(baseline).parent,binding['session_dir']):result[os.path.normcase(str(Path(baseline).resolve()))]=changes['input_snapshot_sha256']
    return result

def build_job(binding, kind, params, request_id, snap):
    validate(kind, params)
    check(re.fullmatch(r"[A-Za-z0-9_-]{1,72}", request_id) is not None, "REQUEST_ID: 使用本批稳定ID，同一动作不要换ID重试")
    check(snap["can_submit"], "SESSION_NOT_READY:" + ";".join(snap["issues"]))
    folder = Path(binding["session_dir"]); status = snap["saved_checkpoint"]
    job = {"input": status["last_saved"], "input_sha256": status["last_sha256"],
           "receipt": str(folder / (request_id + ".receipt.json"))}
    # 不重复哈希已被CAD独占的DWG；原生CheckLive仍逐次验同一输入/哈希/内存文档。
    job.update(params)
    if kind in ('xref_attach','xref_instantiate'):
        source=folder/params['relative_path'][2:]
        check(source.is_file() and digest(source)==params['xref_sha256'],'XREF_FILE_CHANGED')
        check(not same(source,status['last_saved']),'XREF_CANNOT_REFERENCE_SELF')
    if kind=='image_repath':
        image_path=folder/params['relative_path'][2:]
        check(image_path.is_file() and digest(image_path)==params['image_sha256'],'IMAGE_FILE_CHANGED')
    if kind=='xref_bind':
        job['xrefs']=[dict(x) for x in params['xrefs']]
        for x in job['xrefs']:
            x['path']=str(Path(x['path']).resolve())
            check(same(Path(x['path']).parent,folder),'XREF_OUTSIDE_SESSION')
            check(digest(x['path'])==x['sha256'],'XREF_FILE_CHANGED')
    if kind=='source_register':
        job['path']=str(Path(params['path']).resolve())
        check(same(Path(job['path']).parent,folder),'REFERENCE_OUTSIDE_SESSION')
        check(digest(job['path'])==params['expected_sha256'],'SOURCE_HASH_CHANGED')
    if kind == "groundcover_update":
        job["items"]=[{"template_handle":i["handle"],"layer":i["layer"],"expected":i["expected"],**{k:i[k] for k in ("grips","up_text","down_text","scale","layout","text_grip","rotation","display_delta","side_template") if k in i}} for i in params["items"]]
    if kind == "inspect":
        job.pop("space")
        if "view" in job:
            job.update(job.pop("view")); job["image"] = str(folder / (request_id + ".png"))
    if kind in MUTATING_KINDS:
        job["output"] = str(folder / (request_id + ".dwg"))
    if kind in ("layout_import", "viewport_restore", "paper_roots_copy", "frame_space_copy", "paper_leaders_copy", "transfer", "switch", "paper_read", "paper_copy", "paper_entities_copy", "paper_note", "polyline_sync", "base_replace","model_import","viewport_camera","viewport_layers") or (kind in ("text_read","text_style_import") and "source" in params):
        key = "next_path" if kind == "switch" else "source"
        path = str(Path(job[key]).resolve()); allowed = approved_sources(binding, snap.get("requests")); lookup = os.path.normcase(path)
        check(lookup in allowed and same(Path(path).parent, folder), "SOURCE_NOT_ALLOWLISTED")
        job[key] = path; job["next_sha256" if kind == "switch" else "source_sha256"] = allowed[lookup]
    if kind == "switch":
        job["save_path"] = str(folder / (request_id + ".dwg"))
        job["required_layers"] = list(params.get("required_layers", ["0"]))
        job["switch_contract"] = "NATIVE_OPEN_WITHOUT_SECOND_RESOLVE_V1"
    if kind == "model_import":
        check(not same(job["source"],job["input"]),"CROSS_DWG_SOURCE_REQUIRED")
        job.update(preserve_layer_names=True,purge_unused=False)
    if kind == "close": job["recovery_dir"] = str(folder / (request_id + ".recovery"))
    for key in ("receipt", "output", "image", "save_path", "recovery_dir"):
        if key in job: check(not Path(job[key]).exists(), "OUTPUT_EXISTS:" + job[key])
    return job
