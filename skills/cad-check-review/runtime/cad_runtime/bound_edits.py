"""Dispatch tested, fixed native extensions through the existing bound private host.

Uses the original request/receipt registry and lock, not a second queue or scheduler.
"""
from pathlib import Path
import subprocess,uuid,re,time
from datetime import datetime,timezone
from .common import check, ClientError
from .storage import read,digest,atomic_new
from .machine import load_profile

RUNTIME=Path(__file__).resolve().parent.parent
RELEASE=RUNTIME/'BoundCadEditsV1.release.json'

def require_entry(dll, entry):
    """Catch a stale source command name before anything reaches the CAD host."""
    check(bool(re.fullmatch(r'HLCAD[A-Z0-9]+',entry)), 'INVALID_FIXED_ENTRY')
    commands={b.decode('ascii') for b in re.findall(rb'HLCAD[A-Z0-9]+',Path(dll).read_bytes())}
    check(entry in commands, 'MODULE_ENTRY_NOT_FOUND: '+entry+'; available='+','.join(sorted(commands)))
    return sorted(commands)

def release_path(kind=None,params=None):
    path=RUNTIME/'BaseReplaceV1.release.json' if kind=='base_replace' else (RUNTIME/'BoundViewportOpsV1.release.json' if kind in ('viewport_camera','viewport_layers') else (RUNTIME/'PresentationOpsV1.release.json' if kind in ('paper_copy','paper_note','entity_display','layer_patch') else RELEASE))
    if kind in ("native_details","viewport_details"):path=RUNTIME/"NativeDetailsV1.release.json"
    if kind=="viewport_layers":path=RUNTIME/"ViewportLayersV1.release.json"
    if kind=='viewport_layers' and params and any('transparency_alpha' in x for x in params.get('layer_pairs',[])):path=RUNTIME/'ViewportLayersAlphaV1.release.json'
    if kind=="coord_create":path=RUNTIME/"NativeCoordCreateV1.release.json"
    if kind=="coord_update":path=RUNTIME/"NativeCoordUpdateV1.release.json"
    if kind=="plant_layers":path=RUNTIME/"PlantLayerSplitV1.release.json"
    if kind=='viewport_freeze':path=RUNTIME/'PresentationPatchV1.release.json'
    if kind=='switch':path=RUNTIME/'NativeDocumentSwitchV1.release.json'
    if kind=='model_import':path=RUNTIME/'NativeModelImportV1.release.json'
    if kind=='text_patch':path=RUNTIME/'NativeTextPatchV1.release.json'
    if kind=='paper_transform':path=RUNTIME/'NativePaperTransformV1.release.json'
    if kind=='entity_display':path=RUNTIME/'EntityDisplayV2.release.json'
    if kind=='inspect':path=RUNTIME/'NativeViewV1.release.json'
    if kind=='hatch':path=RUNTIME/'HatchWorkplaneV2.release.json'
    if kind=="groundcover_create":path=RUNTIME/"NativeGroundcoverV1.release.json"
    if kind in ("native_details","table_read"):path=RUNTIME/"NativePlantDetailsV1.release.json"
    if kind=="table_patch":path=RUNTIME/"NativeTablePatchV1.release.json"
    if kind=="table_read":path=RUNTIME/"NativeTableReadV1.release.json"
    if kind=="groundcover_update":path=RUNTIME/"NativeGroundcoverUpdateV1.release.json"
    if kind in ("text_read","text_format","text_style_import","erase"):path=RUNTIME/"NativeTextFormatV1.release.json"
    if kind=='table_expand':path=RUNTIME/'NativeTableExpandV1.release.json'
    if kind=='table_rows_move':path=RUNTIME/'NativeTableRowsMoveV1.release.json'
    if kind=='paper_patch':path=RUNTIME/'NativePaperPatchV1.release.json'
    if kind in ('paper_roots_copy','paper_roots_activate'):path=RUNTIME/'NativePaperRootsCopyV1.release.json'
    if kind=='paper_leaders_copy':path=RUNTIME/'NativePaperLeadersCopyV1.release.json'
    if kind=='paper_index_create':path=RUNTIME/'NativePaperIndexCreateV1.release.json'
    if kind=='source_register':path=RUNTIME/'NativeSourceRegisterV1.release.json'
    if kind=='page_map':path=RUNTIME/'NativePageMapV1.release.json'
    if kind=='native_annotation_update':path=RUNTIME/'NativeAnnotationUpdateV1.release.json'
    if kind in ('composing_text','composing_scale'):path=RUNTIME/'NativeComposingTextV1.release.json'
    if kind=='composing_bearing':path=RUNTIME/'NativeComposingBearingV1.release.json'
    if kind=='model_copy_translate':path=RUNTIME/'NativeModelCopyV1.release.json'
    if kind=='dimension_endpoints':path=RUNTIME/'NativeDimensionEndpointsV1.release.json'
    if kind=='annotation_layout':path=RUNTIME/'NativeAnnotationLayoutV1.release.json'
    if kind=='dimension_text_move':path=RUNTIME/'NativeDimensionTextMoveV1.release.json'
    if kind=='linear_dimension_create':path=RUNTIME/'NativeLinearDimensionCreateV1.release.json'
    if kind in ("layout_import","purge_unused","viewport_restore","layout_delete"):path=RUNTIME/"NativeLayoutOpsV1.release.json"
    if kind=='viewport_restore':path=RUNTIME/'NativeViewportRestoreV2.release.json'
    if kind=='xref_bind':path=RUNTIME/'NativeXrefBindV1.release.json'
    if kind=='reference_read':path=RUNTIME/'NativeReferenceReadV1.release.json'
    if kind=='image_repath':path=RUNTIME/'NativeImageRepathV1.release.json'
    if kind=='frame_space_copy':path=RUNTIME/'NativeFrameSpaceCopyV1.release.json'
    if kind=='xref_attach':path=RUNTIME/'NativeXrefAttachV1.release.json'
    if kind=='xref_instantiate':path=RUNTIME/'NativeXrefInstantiateV1.release.json'
    if kind=="block_endpoint_move":path=RUNTIME/"NativeBlockEndpointMoveV1.release.json"
    if kind=="shared_block_text":path=RUNTIME/"NativeSharedBlockTextV1.release.json"
    if kind=="model_block_move":path=RUNTIME/"NativeModelBlockMoveV1.release.json"
    if kind=="model_roots_copy":path=RUNTIME/"NativeModelRootsCopyV1.release.json"
    if kind=="model_roots_copy_scaled":path=RUNTIME/"NativeModelRootsScaledCopyV1.release.json"
    return path

def supports_reuse(kind, entry):
    reuse=kind in ('native_annotation_update','text_read','text_format','text_style_import','erase','annotation_layout','groundcover_update','groundcover_create','composing_text','composing_scale','composing_bearing','model_copy_translate','text_patch','viewport_camera','dimension_endpoints','dimension_text_move','native_details','linear_dimension_create','viewport_restore','reference_read','xref_bind','image_repath','entity_display')
    reuse = reuse or (kind in ('xref_attach','frame_space_copy','block_endpoint_move','shared_block_text','model_block_move','model_roots_copy','model_roots_copy_scaled','paper_patch','model_import','xref_instantiate'))
    reuse = reuse or (kind=='viewport_layers' and entry=='HLCADVIEWPORTALPHAV1')
    return reuse


def receiver_record(binding, route, kind):
    if not binding.get("environment") or not kind:
        return None
    profile = load_profile(binding["environment"])
    return RUNTIME / "receiver-releases" / profile["backend"] / route.stem / (kind+".json")


def needed_display_entry(kind, params):
    if not params:
        return None
    if kind=="inspect" and params.get("polyline_widths"):
        return "HLCADNATIVEVIEWV3"
    if kind=="entity_display":
        old_types={"AcDbPolyline","AcDbArc","AcDbLine","AcDbHatch","TDbSymbCoord"}
        for edit in params.get("entities",()):
            t=edit["target"]["type"]
            if "polyline_width" in edit or (t not in old_types and not (t=="AcDbBlockReference" and "definition" in edit)):
                return "HLCADENTITYDISPLAYV31"
    return None


def verified_release(binding,kind=None,params=None):
    path=release_path(kind,params)
    local=receiver_record(binding,path,kind)
    if local is not None and local.is_file():
        path=local
    try:
        release=read(path)
    except FileNotFoundError as exc:
        raise ClientError('BOUND_RELEASE_MISSING: '+path.name) from exc
    # Reused native methods need not repeat a separate CAD-host rehearsal.
    # A compiled integration remains explicitly unverified until its real save/readback.
    reuse = release.get('status') == 'COMPILED_NATIVE_READBACK_REQUIRED' and supports_reuse(kind, release.get('entry'))
    if reuse:
        proof=release.get('reuse_evidence',{});build=release.get('build_receipt')
        check(bool(proof) and all(Path(p).is_file() and digest(p)==sha for p,sha in proof.items()),'NATIVE_REUSE_EVIDENCE_CHANGED')
        built=read(build);check(built.get('sha256')==release.get('sha256'),'NATIVE_REUSE_BUILD_MISMATCH')
    check(release.get('status')=='ISOLATED_NATIVE_VERIFIED' or (kind in ('source_register','native_details','reference_read') and release.get('status')=='NATIVE_METADATA_VERIFIED') or reuse,'BOUND_MODULE_NOT_VALIDATED')
    check(not release.get('kinds') or kind in release['kinds'],'BOUND_OPERATION_NOT_RELEASED')
    if kind == 'viewport_freeze':
        check(bool(re.fullmatch(r'HLCADVIEWPORTFREEZEV[0-9]+', release.get('entry', ''))),
              'VIEWPORT_FREEZE_REQUIRES_DEDICATED_ENTRY')
    if release.get('adapter_contract'):
        check(release['adapter_contract']=='V736_NATIVE_EXTENSION_V1','UNKNOWN_ADAPTER_CONTRACT')
    else:
        check(binding['loaded_dll_sha256'] in release['compatible_adapters'],'BOUND_ADAPTER_NOT_VALIDATED')
    check(digest(release['dll'])==release['sha256'],'BOUND_MODULE_BINARY_CHANGED')
    capability=needed_display_entry(kind,params)
    if capability:
        require_entry(release["dll"],capability)
    require_entry(release['dll'],release.get('entry','HLCADBOUNDAPPLYV1'))
    return release

def publish(binding,envelope,job_path,point,release=None):
    if release is None:release=verified_release(binding,envelope['kind'],read(job_path)) if envelope['kind']=='viewport_layers' else verified_release(binding,envelope['kind'])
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
        f.write("$ErrorActionPreference='Stop'\n& "+q(RUNTIME/'invoke_bound_cad_module.ps1')+' -Manifest '+q(manifest_path)+'\nif($LASTEXITCODE){exit $LASTEXITCODE}\n')
    # These timestamps bracket the existing transport invocation, not native
    # acceptance/start/save or the internal COM SendCommand call.
    transport_started_utc=datetime.now(timezone.utc).isoformat().replace("+00:00","Z")
    transport_started_ns=time.monotonic_ns()
    result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',
        str(RUNTIME/'run_private_cad_script.ps1'),'-Desktop','HLBase736_'+binding['base_job_sha256'][:12],'-Script',str(script)],
        capture_output=True,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    transport_elapsed_ms=(time.monotonic_ns()-transport_started_ns)/1_000_000
    transport_returned_utc=datetime.now(timezone.utc).isoformat().replace('+00:00','Z')
    check(result.returncode==0,'BOUND_DISPATCH_FAILED: 已登记请求，禁止重发；检查其dispatch回执')
    return {'transport':'bound_native_extension','request':str(request),'dispatch':str(manifest_path),'replayed':False,
            'caller_transport':{'client_request_id':request_id,
                'owner_host':binding['host'],'input_version':point.get('last_sha256'),
                'started_utc':transport_started_utc,'returned_utc':transport_returned_utc,
                'elapsed_monotonic_ms':transport_elapsed_ms,'clock_scope':'caller_transport_invocation'}}
