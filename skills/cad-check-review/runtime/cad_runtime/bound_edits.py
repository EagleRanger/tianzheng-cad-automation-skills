"""Dispatch tested, fixed native extensions through the existing bound private host.

Uses the original request/receipt registry and lock, not a second queue or scheduler.
"""
from pathlib import Path
import subprocess,uuid,re,time
from datetime import datetime,timezone
from .request_io import RegisteredDispatchError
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


def verified_release(binding,kind=None,params=None,*,native_registry=None):
    path=release_path(kind,params)
    if native_registry is not None:
        if kind=="paper_patch" and any(i.get("action")=="endpoint" for i in (params or {}).get("items",[])):
            path=path.with_name("NativePaperEndpointV19.release.json")
        path=Path(native_registry)/path.name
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
    if kind in ("groundcover_create","groundcover_update") and any("side_template" in x for x in (params or {}).get("items",[])):
        # The previous client can deserialize a new job while ignoring its donor.
        # Check this method only when the job actually asks to use it.
        check(b"PlaceDual\x00" in Path(release["dll"]).read_bytes(), "NATIVE_DUAL_SHELF_METHOD_MISSING")
    capability=needed_display_entry(kind,params)
    if capability:
        require_entry(release["dll"],capability)
    require_entry(release['dll'],release.get('entry','HLCADBOUNDAPPLYV1'))
    return release

def publish(binding,envelope,job_path,point,release=None):
    if release is None:release=verified_release(binding,envelope['kind'],read(job_path)) if envelope['kind']=='viewport_layers' else verified_release(binding,envelope['kind'])
    from .execution_kernel import publish as publish_bound_request
    return publish_bound_request(RUNTIME,binding,envelope,job_path,point,release,load_profile)
