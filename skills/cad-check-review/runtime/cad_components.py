"""Build/export verified CAD components without copying drawings or live session state."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import subprocess
import sys
import zipfile
from cad_runtime import __version__
from cad_runtime.common import check
from cad_runtime.storage import encode, digest, atomic_new
from cad_runtime.machine import discover, installed_hosts, load_profile, doctor, REFS

ROOT = Path(__file__).resolve().parent
MODULE_SOURCES = {'textformat':['NativeReferencedTextSearchV1.cs','NativeTextStylesV1.cs','NativeTextFormatV1.cs','NativeDetailsReadV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs','CadValueCompareV1.cs'],'table':['NativeTablePatchV1.cs','NativeTableOutlineV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs','CadValueCompareV1.cs'],'groundcover':['GroundcoverSavedRecoveryV1.cs','NativeGroundcoverCreateV1.cs','PaperGroundcoverTestsV1.cs','NativeDetailsReadV1.cs','CadAdapterContractV1.cs','NativeGeometryReadV1.cs','CadValueCompareV1.cs'],'hatch':['HatchWorkplaneV2.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs'],'session':['V736BaseSession.cs','SafeCadSessionLifecycleV42.cs'],
             'offset_dispatch_check':['OffsetDispatchCheckV1.cs','NativeGeometryReadV1.cs','CadValueCompareV1.cs','CadAdapterContractV1.cs'],
             'bound':['NativeAnnotationUpdateV1.cs','IndexAnchorV1.cs','PaperEntitiesTestsV1.cs','CadValueCompareV1.cs','BoundCadEditsV1.cs','BoundCadEditsTestsV1.cs','PolylineEndpointTestsV1.cs','PolylineGeometryV1.cs','PolylineGeometryTestsV1.cs','HatchPatternPatchV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs'],
             'base':['BaseReplaceV3.cs','BaseReplaceTestsV3.cs','BaseReplaceDiagnosticV3.cs','CadAdapterContractV1.cs'],
             'presentation':['EntityScaleTestsV1.cs','NativeDbTextFormatV1.cs','PaperTransformRecoveryV1.cs','PaperTransformOpsV1.cs','NativeTextStylesV1.cs','BoundCadEditsV6.cs','BoundViewportOpsV5.cs','EntityDisplayOpsV1.cs','PresentationTestsV1.cs','CadAdapterContractV1.cs','NativeGeometryReadV1.cs','PresentationPatchV1.cs','NativeTitleTextV1.cs','NativeDetailsReadV1.cs','CadValueCompareV1.cs'],
             'viewport':['NativeDbTextFormatV1.cs','PaperTransformRecoveryV1.cs','PaperTransformOpsV1.cs','NativeTextStylesV1.cs','ViewportDocumentV2.cs','ViewportCameraDataV3.cs','BoundCadEditsV6.cs','BoundViewportOpsV5.cs','EntityDisplayOpsV1.cs','CadAdapterContractV1.cs','NativeGeometryReadV1.cs','PresentationPatchV1.cs','NativeTitleTextV1.cs','NativeDetailsReadV1.cs','CadValueCompareV1.cs'],
             'coord':['NativeCoordUpdateV1.cs','NativeCoordCreateV1.cs','NativeDetailsReadV1.cs','CadAdapterContractV1.cs','NativeGeometryReadV1.cs','CadValueCompareV1.cs'],
             'plant':['PlantLayerSplitV1.cs','CadAdapterContractV1.cs','NativeGeometryReadV1.cs','CadValueCompareV1.cs'],
             'details':['NativeDetailsReadV1.cs','CadAdapterContractV1.cs','NativeGeometryReadV1.cs'],
             'view':['NativeViewV1.cs','CadAdapterContractV1.cs','NativeGeometryReadV1.cs'],
             'geometry':['NativeGeometryReadV1.cs'],
             'source_register':['NativeSourceRegisterV1.cs','CadAdapterContractV1.cs']}

MODULE_SOURCES['image_repath']=['NativeReferenceReadV1.cs','NativeImageRepathV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs','CadValueCompareV1.cs']
MODULE_SOURCES['xref_attach']=['NativeReferenceReadV1.cs','NativeXrefAttachV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs','CadValueCompareV1.cs']
MODULE_SOURCES['xref_instantiate']=MODULE_SOURCES['xref_attach']
MODULE_SOURCES['nested_xref_diagnostic']=MODULE_SOURCES['xref_attach']+['NativeNestedXrefDiagnosticV1.cs']
MODULE_SOURCES['xref_instance_recovery']=MODULE_SOURCES['xref_attach']+['NativeXrefAttachDiagnosticV1.cs']
MODULE_SOURCES['block_endpoint_move']=MODULE_SOURCES['xref_attach']+['NativeBlockEndpointMoveV1.cs']
MODULE_SOURCES['shared_block_text']=MODULE_SOURCES['xref_attach']+['NativeSharedBlockTextV1.cs']
MODULE_SOURCES['model_block_move']=MODULE_SOURCES['xref_attach']+['NativeModelBlockMoveV1.cs']
MODULE_SOURCES['model_roots_copy']=MODULE_SOURCES['model_block_move']+['NativeModelRootsCopyV1.cs']
MODULE_SOURCES['model_roots_copy_scaled']=MODULE_SOURCES['model_block_move']+['NativeModelRootsScaledCopyV1.cs']

MODULE_SOURCES['viewport'].append('PaperViewportWindowCompareV1.cs')
MODULE_SOURCES['viewport'] += ['NativeTDbTextV1.cs','NativeDimensionStateV1.cs']
MODULE_SOURCES['viewport_alpha']=MODULE_SOURCES['viewport']+['ViewportAlphaEntryV1.cs']
MODULE_SOURCES['viewport_save_diff']=['NativeViewportSaveDiffV1.cs']
EXPORT_FILES = [
    "cad_runtime/request_io.py", "cad_runtime/execution_kernel.py", "test_client_recovery.py",
    "cad_session_client.py", "cad_components.py", "cad_geometry_read.py", "V736BaseSession.cs", "SafeCadSessionLifecycleV42.cs",
    "start_cad_module.ps1", "run_private_cad_script.ps1", "capture_private_session.ps1", "handle_cad_startup.ps1",
    "test_cad_session_client.py", "test_cad_components.py", "CAD组件接入.md", "PaperTransformTestsV1.cs", "recover_cad_paper_transform.py", "NativeDbTextFormatTestsV1.cs", "NativeTableReadFormatTestsV1.cs",
    "cad_runtime/__init__.py", "cad_runtime/common.py", "cad_runtime/storage.py", "cad_runtime/host.py",
    "cad_runtime/protocol.py", "cad_runtime/machine.py", "cad_runtime/components.json",
    'cad_runtime/binding.py', 'cad_runtime/receipts.py', 'cad_runtime/session.py', 'cad_runtime/planning.py', 'cad_runtime/submission.py', 'cad_runtime/evidence.py', 'cad_runtime/workflow.py',
    "test_cad_module_steps.py", "test_text_format.py", "test_groundcover_update.py", "test_dual_line_display.py", "test_table_patch.py",
    "cad_runtime/layers.py", "read_cad_layers.ps1", "test_cad_layers.py", "cad_runtime/lifecycle.py", "close_owned_after_receipt_utf8.ps1",
    "BoundCadEditsV1.cs", "BoundCadEditsTestsV1.cs", "BaseReplaceV3.cs", "BaseReplaceTestsV3.cs", "BaseReplaceDiagnosticV3.cs",
    "invoke_bound_cad_module.ps1", "cad_runtime/bound_edits.py", "cad_runtime/project_flow.py", "cad_runtime/review_contract.py", "test_review_contract_20261108.py",
    "test_bound_cad_edits.py", "test_polyline_geometry.py", "test_project_flow.py", "test_supervision.py", "test_finish_check.py", "Session客户端说明.md",
]
MODULE_SOURCES['table_expand'] = ['NativeTableExpandV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs','CadValueCompareV1.cs']
EXPORT_FILES += ["host_com.ps1","cad_runtime/migration.py","cad_runtime/release_entries.json"]
EXPORT_FILES += ['cad_runtime/table_expand.py','test_table_expand.py']
MODULE_SOURCES['paper_patch'] = ['NativePaperPatchV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs','CadValueCompareV1.cs']
MODULE_SOURCES['paper_checkpoint_recovery'] = ['RecoverPaperCheckpointV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs','CadValueCompareV1.cs']
MODULE_SOURCES['table_rows_move'] = ['NativeTableRowsMoveV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs','CadValueCompareV1.cs']
MODULE_SOURCES['layout_native'] = ['CadValueCompareV1.cs','NativeViewportRestoreV1.cs','NativeLayoutDeleteV1.cs','NativeLayoutOpsV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs']
MODULE_SOURCES['viewport_restore_recovery'] = MODULE_SOURCES['layout_native'] + ['ViewportRestoreRecoveryV1.cs']
MODULE_SOURCES['xref_bind'] = ['NativeXrefBindV1.cs','NativeXrefBindTestV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs','CadValueCompareV1.cs']
MODULE_SOURCES['xref_diagnostic'] = ['NativeXrefDiagnosticsV1.cs','NativeGeometryReadV1.cs']
MODULE_SOURCES['base'].append('CadCloneLayerNamesV1.cs')
MODULE_SOURCES['base'].append('NativeProtectedTextV1.cs')
MODULE_SOURCES['model_import']=['BaseReplaceV3.cs','CadCloneLayerNamesV1.cs','NativeProtectedTextV1.cs','CadAdapterContractV1.cs']
MODULE_SOURCES['model_import_layer_diagnostic']=MODULE_SOURCES['model_import']+['NativeReferenceReadV1.cs','NativeGeometryReadV1.cs','NativeImportLayerDiagnosticV1.cs']
MODULE_SOURCES['reference_read'] = ['NativeReferenceReadV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs']
MODULE_SOURCES['document_switch_finalize'] = MODULE_SOURCES['reference_read'] + ['NativeDocumentSwitchFinalizeV1.cs']
MODULE_SOURCES['delivery_verify'] = MODULE_SOURCES['reference_read'] + ['NativeDeliveryVerifyV1.cs','DeliveryOpenLifetimeV2.cs']
EXPORT_FILES += ['test_viewport_restore_recovery.py']
MODULE_SOURCES['paper_roots_copy'] = ['NativePaperRootsCopyV1.cs','NativeFrameSpaceCopyV1.cs','NativePaperLeadersCopyV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs','CadValueCompareV1.cs']
MODULE_SOURCES['frame_space_copy'] = MODULE_SOURCES['paper_roots_copy']
EXPORT_FILES += ['cad_runtime/frame_space_copy.py','cad_runtime/xref_recovery.py','test_frame_space_copy.py','test_xref_recovery_receipt.py']
MODULE_SOURCES['display_state_read'] = ['NativeDisplayStateReadV1.cs','NativeGeometryReadV1.cs']
EXPORT_FILES += ['cad_runtime/paper_roots_copy.py','test_paper_roots_copy.py','test_layout_native.py']
MODULE_SOURCES['paper_index_create'] = ['NativePaperIndexCreateV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs','CadValueCompareV1.cs']
MODULE_SOURCES['reference_switch_recovery'] = ['ReferenceSwitchRecoveryV1.cs','CadAdapterContractV1.cs']
MODULE_SOURCES['held_reference_close'] = ['NativeHeldReferenceCloseV1.cs','CadAdapterContractV1.cs']
MODULE_SOURCES['composing_text'] = ['NativeComposingTextV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs','CadValueCompareV1.cs','ComposingProtectedValueV1.cs']
MODULE_SOURCES['composing_bearing'] = MODULE_SOURCES['composing_text']
MODULE_SOURCES['composing_bearing_recovery'] = ['ComposingBearingRecoveryV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs','CadValueCompareV1.cs']
MODULE_SOURCES['bound'] += ['NativeModelCopyV1.cs','NativeDimensionStateV1.cs','NativeDetailsReadV1.cs','NativeDimensionEndpointsV1.cs','NativeDimensionTextMoveV1.cs']
MODULE_SOURCES['bound'] += ['NativeAnnotationLayoutV1.cs','NativeComposingTextV1.cs','ComposingProtectedValueV1.cs']
MODULE_SOURCES['annotation_layout'] = list(MODULE_SOURCES['bound'])
MODULE_SOURCES['model_copy_translate'] = list(MODULE_SOURCES['bound'])
MODULE_SOURCES['dimension_endpoints'] = list(MODULE_SOURCES['bound'])
MODULE_SOURCES['dimension_text_move'] = list(MODULE_SOURCES['bound'])
MODULE_SOURCES['dimension_recovery'] = MODULE_SOURCES['bound'] + ['NativeDimensionRecoveryV1.cs']
MODULE_SOURCES['dimension_endpoint_test'] = MODULE_SOURCES['bound'] + ['NativeDimensionEndpointTestV2.cs']
MODULE_SOURCES['page_map'] = ['NativePageMapV1.cs','CadAdapterContractV1.cs']
MODULE_SOURCES['linear_dimension_create'] = ['NativeLinearDimensionCreateV1.cs','NativeDimensionStateV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs','CadValueCompareV1.cs']
MODULE_SOURCES['linear_dimension_diagnostic'] = MODULE_SOURCES['linear_dimension_create'] + ['NativeLinearDimensionDiagnosticV1.cs']
MODULE_SOURCES['linear_dimension_partial_recovery'] = ['NativeLinearDimensionPartialRecoveryV1.cs','NativeDimensionStateV1.cs','NativeGeometryReadV1.cs','CadAdapterContractV1.cs','CadValueCompareV1.cs']
EXPORT_FILES += ['recover_cad_reference_switch.py','test_reference_switch_recovery.py']
EXPORT_FILES += ['test_composing_text.py','test_composing_geometry.py']
EXPORT_FILES += ['test_composing_bearing_recovery.py']
EXPORT_FILES += ['cad_runtime/paper_index_create.py','test_paper_index_create.py']
for group in ('presentation','viewport'):
    MODULE_SOURCES[group] += ['NativeTDbTextV1.cs']
MODULE_SOURCES['native_tdbtext_test'] = MODULE_SOURCES['presentation'] + ['NativeTDbTextTestsV1.cs']
MODULE_SOURCES['text_patch'] = MODULE_SOURCES['presentation'] + ['TextPatchDispatchV30.cs']
EXPORT_FILES += ['cad_runtime/table_rows_move.py','test_table_rows_move.py']
EXPORT_FILES += ['cad_runtime/paper_patch.py','test_paper_patch.py']
EXPORT_FILES += ['recover_cad_paper_checkpoint.py','test_viewport_camera_move.py']

MODULE_SOURCES['entity_display'] = MODULE_SOURCES['presentation'] + ['EntityDisplayDispatchV30.cs']
MODULE_SOURCES['viewport_freeze'] = MODULE_SOURCES['presentation'] + ['ViewportFreezeDispatchV1.cs']

MODULE_SOURCES['paper_transfer_test'] = list(dict.fromkeys(MODULE_SOURCES['paper_patch']+MODULE_SOURCES['coord']+['NativeViewportRestoreV1.cs','NativePaperTransferTestsV1.cs']))

# Build and export consume the same dependency list. No module can compile here
# while silently disappearing from the portable source package.
for sources in MODULE_SOURCES.values():
    if 'NativeDetailsReadV1.cs' in sources and 'NativeDimensionStateV1.cs' not in sources:
        sources.append('NativeDimensionStateV1.cs')

EXPORT_FILES += ['cad_runtime/block_endpoint_move.py','cad_runtime/shared_block_text.py','test_composite_native_contracts.py']

EXPORT_FILES += ['cad_runtime/model_block_move.py']

EXPORT_FILES += ['cad_runtime/model_roots_copy.py','test_model_roots_copy.py']

EXPORT_FILES += ['cad_runtime/model_roots_copy_scaled.py','test_model_roots_copy_scaled.py']

EXPORT_FILES += ['cad_runtime/document_switch.py','finalize_document_switch.py','test_document_switch.py','test_model_import.py']
EXPORT_FILES += ['test_xref_instantiate.py']
EXPORT_FILES = sorted(set(EXPORT_FILES) | {name for group in MODULE_SOURCES.values() for name in group} | {"recover_cad_checkpoint.py", "recover_cad_read_hold.py", "test_read_hold_recovery.py", "recover_cad_saved_text.py", "recover_cad_saved_groundcover.py", "inspect_cad_dialogs.ps1", "BoundPreflightRecoveryV1.cs", "cad_module_diagnostic.py", "test_cad_diagnostic.py"})


for _role_sources in MODULE_SOURCES.values():
    if any(n in _role_sources for n in ('NativeTextFormatV1.cs','NativePaperPatchV1.cs')):
        if 'CadReferenceRoleV1.cs' not in _role_sources:_role_sources.append('CadReferenceRoleV1.cs')
if 'CadReferenceRoleV1.cs' not in EXPORT_FILES:EXPORT_FILES.append('CadReferenceRoleV1.cs')


# Keep the standalone export in sync with the portable source and its consumers.
MODULE_SOURCES["document_switch"] = MODULE_SOURCES["reference_read"] + ["NativeDocumentSwitchV1.cs"]
MODULE_SOURCES["reference_layer_diagnostic"] = MODULE_SOURCES["reference_read"] + ["NativeReferenceLayerDiagnosticV1.cs"]
EXPORT_FILES = sorted(set(EXPORT_FILES) | set([
    'EntityDisplayDispatchV29.cs',
    'NativeDocumentSwitchV1.cs',
    'NativeHatchSplitV1.cs',
    'NativeReferenceLayerDiagnosticV1.cs',
    'README.md',
    'cad_hatch_split.py',
    'cad_runtime/dispatch_contract.py',
    'cad_runtime/management_receipts.py',
    'cad_runtime/reference_diagnostic_receipts.py',
    'cad_runtime/scoped_waits.py',
    'cad_runtime/shared_dispatch_contract.py',
    'diagnose_xref_attach.py',
    'test_cad_release_fixture.py',
    'test_correction_continuity.py',
    'test_delivery_lifetime.py',
    'test_dimension_rollback.py',
    'test_dispatch_timing.py',
    'test_elevation_rotation.py',
    'test_index_bearing7.py',
    'test_linear_partial_recovery.py',
    'test_management_receipts.py',
    'test_native_transfer_contracts.py',
    'test_page_map_read_failure.py',
    'test_requirement_revision_scope.py',
    'test_review_coverage.py',
    'test_saved_viewport_layers.py',
    'test_scoped_waits.py',
    'test_viewport_alpha.py',
    'test_viewport_save_precision.py',
    'test_xref_attach_recovery.py',
    'verify_saved_viewport_layers.py',
]) | {name for group in MODULE_SOURCES.values() for name in group})


# Any build using the shared display types or width reader needs the same native contract.
for _group in MODULE_SOURCES.values():
    if any(name in _group for name in ("NativeViewV1.cs","EntityDisplayOpsV1.cs","BoundCadEditsV6.cs")) and "CadPolylineWidths.cs" not in _group:
        _group.append("CadPolylineWidths.cs")
if "CadPolylineWidths.cs" not in EXPORT_FILES:
    EXPORT_FILES.append("CadPolylineWidths.cs")

def build(profile, output, module="session"):
    output = Path(output).resolve()
    check(not output.exists(), "BUILD_OUTPUT_EXISTS")
    check(doctor(profile)["status"] == "DEPENDENCIES_FOUND", "BUILD_DEPENDENCIES_INCOMPLETE")
    refs = ["/reference:" + str(Path(profile["acad_exe"]).parent / n) for n in REFS]
    sources=MODULE_SOURCES[module]
    command = [profile["compiler"], "/nologo", "/target:library", "/out:" + str(output), *refs,
               "/reference:System.Web.Extensions.dll", "/reference:System.Drawing.dll",
               *sources]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=60)
    check(result.returncode == 0 and output.is_file(), "COMPILE_FAILED:" + (result.stdout + result.stderr).decode(errors="replace")[-1800:])
    import re
    commands=sorted({b.decode('ascii') for b in re.findall(rb'HLCAD[A-Z0-9]+',output.read_bytes())})
    proof = {"status":"COMPILED_NOT_LOADED", "backend":profile["backend"], "dll":str(output), "sha256":digest(output), "commands":commands,
             "module":module,"sources":{n:digest(ROOT/n) for n in sources}}
    atomic_new(output.with_suffix(".build.json"), proof)
    return proof

def check_export_imports(payloads):
    """Every explicit local runtime import must ship in the same export, including deferred paths."""
    import ast
    missing = set()
    for name, raw in payloads.items():
        if not name.endswith(".py"):
            continue
        for item in ast.walk(ast.parse(raw.decode("utf-8-sig"), filename=name)):
            if isinstance(item, ast.ImportFrom):
                module = item.module or ""
                if item.level == 1 and name.startswith("cad_runtime/"):
                    module = "cad_runtime" + ("." + module if module else "")
                if module == "cad_runtime":
                    modules = ["cad_runtime." + obj.name for obj in item.names if obj.name != "__version__"]
                else:
                    modules = [module]
            elif isinstance(item, ast.Import):
                modules = [obj.name for obj in item.names]
            else:
                continue
            for module in modules:
                if module.startswith("cad_runtime."):
                    path = module.replace(".", "/") + ".py"
                    if path not in payloads:
                        missing.add(name+" -> "+path)
    check(not missing, "EXPORT_IMPORT_MISSING: " + ", ".join(sorted(missing)))


def export_bundle(profile, destination):
    destination = Path(destination).resolve()
    check(not destination.exists(), "EXPORT_EXISTS")
    from cad_runtime import execution_kernel
    files = {n:ROOT/n for n in EXPORT_FILES}
    files["cad_runtime/execution_kernel.py"]=Path(execution_kernel.__file__).resolve()
    files["vendor/cad_capture_compat.ps1"] = Path(profile["capture_script"])
    check(all(p.is_file() for p in files.values()), "EXPORT_COMPONENT_MISSING")
    # Snapshot exact bytes once; the archive and its hashes must describe the same revision.
    payloads = {n:p.read_bytes() for n,p in files.items()}
    check_export_imports(payloads)
    import hashlib
    manifest = {"schema_version":1, "package":"cad-session-components", "version":__version__,
                "files":{n:hashlib.sha256(v).hexdigest() for n,v in payloads.items()},
                "excluded":["DWG", "live queues", "project/checklist state", "machine profile", "credentials", "licensed Autodesk/Tianzheng binaries"],
                "target_machine_acceptance":"not performed"}
    with zipfile.ZipFile(destination, "x", zipfile.ZIP_DEFLATED) as archive:
        for name,data in payloads.items(): archive.writestr(name,data)
        archive.writestr("package-manifest.json", encode(manifest))
    return {"status":"EXPORTED_NOT_INSTALLED", "path":str(destination), "sha256":digest(destination), "file_count":len(payloads)+1}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    from cad_runtime.protocol import KINDS, validate
    p=subs.add_parser("check-params", help="Validate command JSON offline; no session, release or CAD needed")
    p.add_argument("--kind", choices=sorted(KINDS), required=True);p.add_argument("--params", type=Path, required=True)
    p=subs.add_parser("release-plan", help="Show actual production and test entries; optionally write inert templates")
    p.add_argument("--output", type=Path);p.add_argument("--kind", choices=sorted(KINDS))
    p=subs.add_parser("readback-form", help="Prefill evidence identifiers; no CAD start and no registration")
    p.add_argument("--state",type=Path,required=True);p.add_argument("--id",required=True)
    p.add_argument("--raw",type=Path);p.add_argument("--output",type=Path)
    p=subs.add_parser("qualify", help="Register one completed trial with its independent check")
    p.add_argument("--state",type=Path,required=True);p.add_argument("--id",required=True)
    p.add_argument("--build",type=Path,required=True);p.add_argument("--readback",type=Path,required=True)
    p=subs.add_parser("migration-sample", help="Copy a READY job into a new independent test session")
    p.add_argument("--job",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    subs.add_parser("hosts", help="List installed AutoCAD products without starting them")
    p=subs.add_parser("discover"); p.add_argument("--output", type=Path)
    p.add_argument("--backend", help="AutoCAD year or existing backend identifier")
    p.add_argument("--acad-exe", type=Path, help="Select an exact acad.exe, including a custom installation")
    p.add_argument("--tianzheng-sys", type=Path, help="Select matching Tianzheng ARX directory")
    p=subs.add_parser("profile"); p.add_argument("--environment", required=True)
    p=subs.add_parser("doctor"); p.add_argument("--environment", required=True)
    p=subs.add_parser("build"); p.add_argument("--environment", required=True); p.add_argument("--output", required=True);p.add_argument('--module',choices=list(MODULE_SOURCES),default='session')
    p=subs.add_parser("export"); p.add_argument("--environment", required=True); p.add_argument("--output", required=True)
    args=parser.parse_args()
    try:
        if args.command == "check-params":
            from cad_runtime.storage import read
            from cad_runtime.submission import request_payload, check_planting
            _, repair, planting = request_payload(args.kind, read(args.params))
            check_planting(planting)
            result={"status":"PARAMETERS_VALID","kind":args.kind,"cad_started":False,"submitted":False,
                    "scope":"input only; native object and DWG state are checked on use"}
        elif args.command == "release-plan":
            from cad_runtime.migration import plan
            result=plan(args.output, args.kind)
        elif args.command == "readback-form":
            from cad_runtime.migration import readback_form
            result=readback_form(args.state,args.id,args.raw)
            if args.output: atomic_new(args.output,result)
        elif args.command == "qualify":
            from cad_runtime.migration import qualify
            result=qualify(args.state,args.id,args.build,args.readback)
        elif args.command == "migration-sample":
            from cad_runtime.migration import make_sample
            result=make_sample(args.job,args.output)
        elif args.command == "hosts":
            result={"hosts":installed_hosts(), "starts_cad":False}
        elif args.command == "profile":
            result=load_profile(args.environment)
        elif args.command == "discover":
            profile=discover(ROOT, args.backend, args.acad_exe, args.tianzheng_sys); result={"environment":profile, "preflight":doctor(profile)}
            if args.output: atomic_new(args.output,profile)
        else:
            profile=load_profile(args.environment)
            if args.command=="doctor":result=doctor(profile)
            elif args.command=="build":result=build(profile,args.output,args.module)
            else:result=export_bundle(profile,args.output)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 2 if result.get("status")=="DEPENDENCIES_INCOMPLETE" else 0
    except (ValueError,OSError,TypeError,KeyError,subprocess.SubprocessError) as exc:
        print(json.dumps({"status":"REJECTED", "error":str(exc)},ensure_ascii=False));return 2

if __name__=="__main__": sys.exit(main())

