"""Read and reconcile existing native receipts; never submit or mutate CAD."""
from pathlib import Path
import re
from .request_io import checked_job, dispatch_detail
from .common import check, ClientError
from .host import process_identity
from .storage import read,digest,same,atomic_new
from .protocol import SUCCESS,MUTATING_KINDS
from .dispatch_contract import observe_request_timing

def settled(record):
    return record['state'] in ('RECEIPTED','RESOLVED_REJECTED','RESOLVED_PARTIAL')

def verify_linear_partial(path,req,job,failed,resolved):
    check(req['kind']=='linear_dimension_create' and failed.get('status')=='BOUND_MODULE_FAILED' and failed.get('committed') is True and failed.get('write_started') is True and failed.get('replayed') is False and 'CREATED_NATIVE_ENDPOINTS_MISMATCH' in failed.get('error',''),'LINEAR_PARTIAL_FAILURE_STAGE')
    check(resolved.get('status')=='PARTIAL_LINEAR_DIMENSION_RECONCILED' and resolved.get('completed') is False and resolved.get('replayed') is False and all(resolved.get(k) is True for k in ('old_native_dimensions_equal','old_entity_inventory_equal','native_save_reopen_verified')),'LINEAR_PARTIAL_FLAGS')
    check(same(resolved['request'],path) and resolved['request_sha256']==digest(path) and resolved['job_sha256']==req['job_sha256'] and resolved['failure_sha256']==digest(job['receipt']),'LINEAR_PARTIAL_IDENTITY')
    check(len(job['items'])==2 and len(failed['created'])==2 and len(set(failed['created']))==2 and len(failed['completed_items'])==1 and failed['completed_items'][0]['handle']==failed['created'][0] and resolved['kept']==failed['created'][:1] and resolved['erased']==failed['created'][1:] and resolved['remaining_item_indices']==[1],'LINEAR_PARTIAL_SCOPE')
    check(same(resolved['checkpoint'],job['input']) and resolved['checkpoint_sha256']==job['input_sha256']==digest(job['input']) and not Path(job['output']).exists(),'LINEAR_PARTIAL_CHECKPOINT')
    check(same(resolved['emergency'],failed['emergency']) and resolved['emergency_sha256']==digest(failed['emergency']) and resolved['diagnostic_sha256']==digest(resolved['diagnostic']),'LINEAR_PARTIAL_PROTECTION')
    check(same(Path(resolved['output']).parent,path.parent) and not same(resolved['output'],job['input']) and not same(resolved['output'],job['output']) and resolved['sha256']==digest(resolved['output']),'LINEAR_PARTIAL_SAVED_OUTPUT')
    dispatch=read(path.parent/(req['client_request_id']+'.dispatch.json'))
    check(resolved['failed_module_sha256']==dispatch['dll_sha256']=='237de7b703643f1ede8458f866f729c8c6a1fa69e31bffe1ca697d09e546b2f5' and resolved['pid']==dispatch['host']['pid'] and resolved['created']==dispatch['host']['created'] and same(resolved['live_document'],dispatch['document']),'LINEAR_PARTIAL_IMPLEMENTATION')

def verified_page_map_missing_layout(path,req,job,receipt):
    """The released reader rejects a missing layout before any display/data change."""
    if req['kind']!='page_map' or receipt.get('status')!='PAGE_MAP_READ_FAILED':return False
    error=receipt.get('error','')
    if not error.splitlines() or error.splitlines()[0]!='System.InvalidOperationException: LAYOUT_NOT_FOUND:'+str(job.get('layout')) or 'NativePageMapV1.Run()' not in error:return False
    check(receipt.get('dwg_written') is False and receipt.get('source_sha256')==job['input_sha256'] and 'output' not in job,'PAGE_MAP_READ_FAILURE_NOT_PROVEN')
    dispatch=read(path.parent/(req['client_request_id']+'.dispatch.json'))
    check(same(dispatch['request'],path) and dispatch['request_sha256']==digest(path) and same(dispatch['document'],job['input']) and dispatch['source_sha256']==job['input_sha256'],'PAGE_MAP_READ_FAILURE_IDENTITY')
    known='d150fac40c802f134ebe7f3341cf80fa85b4e3b9a687364352a20278bc074bad'
    check(dispatch['entry']=='HLCADPAGEMAPREADV2' and dispatch['dll_sha256']==known and digest(dispatch['dll'])==known,'PAGE_MAP_READ_IMPLEMENTATION_UNKNOWN')
    return True

def verify_composing_rollback(path,req,job,failed,resolved):
    known={'dac79bf6099f916ace16331509202816af8c3c6a87b36a906a0843ba4be24a20':'COMPOSING_BEARING_OR_ANCHOR_MISMATCH:1','cef5dd6332d7060c3bda3e74ace63a9637cb3c9a5dfda8c026cc74d5e7220564':'TEXT_OR_PROTECTED_GEOMETRY_READBACK'}
    error=known.get(resolved.get('failed_module_sha256'))
    check(req['kind']=='composing_bearing' and failed.get('status')=='BOUND_MODULE_FAILED' and failed.get('committed') is False and failed.get('write_started') is True and error and error in failed.get('error',''),'COMPOSING_ROLLBACK_STAGE')
    check(resolved.get('status')=='NATIVE_COMPOSING_ROLLBACK_VERIFIED' and all(resolved.get(k) is False for k in ('completed','replayed','dwg_written')) and resolved.get('native_target_equal_in_live_source_emergency') is True,'COMPOSING_ROLLBACK_NOT_PROVEN')
    check(same(resolved['request'],path) and resolved['request_sha256']==digest(path) and resolved['job_sha256']==req['job_sha256'] and resolved['failure_sha256']==digest(job['receipt']),'COMPOSING_ROLLBACK_IDENTITY')
    check(same(resolved['checkpoint'],job['input']) and resolved['checkpoint_sha256']==job['input_sha256']==digest(job['input']) and not Path(job['output']).exists(),'COMPOSING_ROLLBACK_CHECKPOINT')
    check(same(resolved['emergency'],failed['emergency']) and resolved['emergency_sha256']==digest(failed['emergency']),'COMPOSING_ROLLBACK_PROTECTION')
    dispatch=read(path.parent/(req['client_request_id']+'.dispatch.json'))
    check(resolved['failed_module_sha256']==dispatch['dll_sha256'] and dispatch['dll_sha256'] in known and resolved['pid']==dispatch['host']['pid'] and resolved['created']==dispatch['host']['created'] and same(resolved['live_document'],dispatch['document']),'COMPOSING_ROLLBACK_IMPLEMENTATION')

def verify_dimension_rollback(path,req,job,failed,resolved):
    known={'f12e15345b3f8591e67db02cd8bf184712670c1a771cc92e32c681c6e42b2766':'DIMENSION_PROTECTED_GRIP_MOVED:0',
           '92a0e76549df13dd23c493c4b88bb04c6b2e7591d23f763964db7c4357e27882':'DIMENSION_NATIVE_VALUE_SCALE_OR_STYLE_MISMATCH'}
    module=resolved.get('failed_module_sha256');error=known.get(module)
    check(req['kind']=='dimension_endpoints' and failed.get('status')=='BOUND_MODULE_FAILED' and failed.get('committed') is False and failed.get('write_started') is True and error and error in failed.get('error',''),'DIMENSION_FAILURE_STAGE')
    check(resolved.get('status')=='NATIVE_DIMENSION_ROLLBACK_VERIFIED' and all(resolved.get(k) is False for k in ('completed','replayed','dwg_written')) and all(resolved.get(k) is True for k in ('native_target_equal_in_live_source_emergency','entity_inventory_equal')),'DIMENSION_ROLLBACK_NOT_PROVEN')
    check(same(resolved['request'],path) and resolved['request_sha256']==digest(path) and resolved['job_sha256']==req['job_sha256'] and resolved['failure_sha256']==digest(job['receipt']),'DIMENSION_ROLLBACK_IDENTITY')
    check(same(resolved['checkpoint'],job['input']) and resolved['checkpoint_sha256']==job['input_sha256']==digest(job['input']) and not Path(job['output']).exists(),'DIMENSION_ROLLBACK_CHECKPOINT')
    check(same(resolved['emergency'],failed['emergency']) and resolved['emergency_sha256']==digest(failed['emergency']),'DIMENSION_ROLLBACK_PROTECTION')
    dispatch=read(path.parent/(req['client_request_id']+'.dispatch.json'))
    check(same(resolved['live_document'],dispatch.get('document',job['input'])),'DIMENSION_ROLLBACK_LIVE_DOCUMENT')
    check(module==dispatch['dll_sha256'] and resolved['pid']==dispatch['host']['pid'] and resolved['created']==dispatch['host']['created'],'DIMENSION_ROLLBACK_IMPLEMENTATION')

def verify_offset_dispatch_rejection(path,req,job,receipt):
    """Consume a bound native comparison; never infer no write from COM failure alone."""
    check(req['kind']=='polyline_offset' and same(receipt['request'],path) and digest(path)==receipt['request_sha256'] and req['job_sha256']==receipt['job_sha256'],'OFFSET_REJECTION_IDENTITY')
    check(receipt['source_sha256']==job['input_sha256'],'OFFSET_REJECTION_SOURCE')
    check(all(receipt.get(k) is True for k in ('read_only','model_object_set_equal','source_polylines_equal','output_absent')) and all(receipt.get(k) is False for k in ('replayed','offset_committed')),'OFFSET_REJECTION_NOT_PROVEN')
    dispatch=read(receipt['dispatch']);failed=read(receipt['preserved_dispatch'])
    check(digest(receipt['dispatch'])==receipt['dispatch_sha256'] and same(dispatch['request'],path) and dispatch['request_sha256']==digest(path),'OFFSET_DISPATCH_IDENTITY')
    check(same(dispatch['dispatch_receipt'],receipt['preserved_dispatch']) and digest(receipt['preserved_dispatch'])==receipt['failure_sha256'] and same(failed['request'],path),'OFFSET_FAILURE_IDENTITY')
    check(failed.get('status')=='BOUND_DISPATCH_FAILED' and failed.get('stage')=='send_command' and failed.get('send_attempted') is True and '80010001' in str(failed).lower(),'OFFSET_FAILURE_NOT_CALL_REJECTED')
    known='dfe072f2dab51ae329085403f46ef8b3cf6a45225b7c660e8472dfd3fdcd7002'
    check(receipt['failed_module_sha256']==dispatch['dll_sha256']==known and digest(dispatch['dll'])==known,'OFFSET_IMPLEMENTATION_UNKNOWN')
    check(receipt['pid']==dispatch['host']['pid'] and receipt['created']==dispatch['host']['created'],'OFFSET_HOST_IDENTITY')

def verified_legacy_paper_read_failure(path,req,job,receipt):
    """Two released read-only modules emitted generic failure instead of rejection.
    Preserve original receipts; settle only the source-Database ReadPaper path.
    """
    if req['kind']!='paper_read' or receipt.get('status')!='BOUND_MODULE_FAILED':return False
    check(receipt.get('write_started') is False and receipt.get('committed') is False and receipt.get('emergency') is None and 'BoundCadEditsV1.ReadPaper(' in receipt.get('error','') and 'output' not in job,'READ_ONLY_FAILURE_STAGE_UNKNOWN')
    dispatch=read(path.parent/(req['client_request_id']+'.dispatch.json'))
    check(same(dispatch['request'],path) and digest(path)==dispatch['request_sha256'] and dispatch['source_sha256']==job['input_sha256'],'READ_ONLY_FAILURE_IDENTITY')
    known={'b62bd2658ff2db9e506451e3e62a78b162dc8896ca7125cc0b13c5e97e88727a','152351a69b2b8768e00f21d52362c15fc9a1cf440fd5e8492b68504b0e6aabb4'}
    check(dispatch['dll_sha256'] in known and digest(dispatch['dll'])==dispatch['dll_sha256'],'READ_ONLY_IMPLEMENTATION_UNKNOWN')
    return True

def verify_viewport_restore_recovery(path,req,job,failed,resolved):
    check(req['kind']=='viewport_restore' and failed.get('status')=='BOUND_MODULE_FAILED' and failed.get('committed') is True and failed.get('write_started') is True and failed.get('stage')=='restore_viewport' and 'ObjectIdCollection.get_Item' in failed.get('error','') and 'NativeViewportRestoreV1.Apply' in failed.get('error',''),'VIEWPORT_RESTORE_FAILURE_STAGE')
    check(resolved.get('status')=='VIEWPORT_RESTORE_CHECKPOINT_RECOVERED' and all(resolved.get(k) is False for k in ('completed','replayed','failed_candidate_adopted')) and all(resolved.get(k) is True for k in ('live_saved_before_switch','original_failure_preserved','source_layout_retained')),'VIEWPORT_RESTORE_NOT_RECOVERED')
    check(same(resolved['request'],path) and resolved['request_sha256']==digest(path) and resolved['job_sha256']==req['job_sha256'] and resolved['failure_sha256']==digest(job['receipt']),'VIEWPORT_RESTORE_RECOVERY_IDENTITY')
    check(same(resolved['checkpoint'],job['input']) and resolved['checkpoint_sha256']==job['input_sha256']==digest(job['input']) and same(resolved['reference'],job['source']) and resolved['reference_sha256']==job['source_sha256']==digest(job['source']) and not Path(job['output']).exists(),'VIEWPORT_RESTORE_RECOVERY_CHECKPOINT')
    dispatch=read(path.parent/(req['client_request_id']+'.dispatch.json'))
    check(resolved['failed_module_sha256']==dispatch['dll_sha256']=='7ab2d4f1f2bc960fe818181af2d97a66b5ae8bff31a68ad93b79dc6b0107955b' and resolved['pid']==dispatch['host']['pid'] and resolved['created']==dispatch['host']['created'] and same(resolved['previous_live_document'],dispatch['document']) and same(resolved['live_document'],job['input']),'VIEWPORT_RESTORE_RECOVERY_IMPLEMENTATION')
    sw=read(resolved['switch_receipt'])
    check(digest(resolved['switch_receipt'])==resolved['switch_receipt_sha256'] and digest(resolved['protection'])==resolved['protection_sha256'] and sw.get('status')=='CURRENT_SAVED_BEFORE_SWITCH' and sw['sha256']==resolved['protection_sha256'] and same(sw['saved'],resolved['protection']) and same(sw['next'],job['input']) and same(sw['source'],dispatch['document']) and sw['pid']==resolved['pid'],'VIEWPORT_RESTORE_NATIVE_PROTECTION')

def verify_paper_resolution(request,job,failed,resolved,failure_path):
    check(failed.get('status')=='BOUND_MODULE_FAILED' and failed.get('write_started') is True and 'UNSELECTED_OBJECT_MODIFIED_AT_COMMIT:' in failed.get('error',''),'PAPER_FAILURE_NOT_MATCHED')
    check(resolved.get('status')=='SAVED_STILL_OPEN' and same(resolved['request'],request) and resolved['request_sha256']==digest(request) and resolved['job_sha256']==read(request)['job_sha256'],'PAPER_RESOLUTION_IDENTITY')
    check(same(resolved['failure'],failure_path) and resolved['failure_sha256']==digest(failure_path) and resolved['source_sha256']==job['input_sha256'],'PAPER_FAILURE_PROTECTION')
    check(same(resolved['output'],job['output']) and resolved['sha256']==digest(job['output']) and resolved['sha256']==digest(failed['emergency']),'PAPER_RECOVERED_OUTPUT_CHANGED')
    recovery=resolved.get('recovery',{});check(recovery.get('status')=='COMMITTED_PAPER_TRANSFORM_RECOVERED' and recovery.get('replayed') is False and recovery.get('production_entities_modified') is False and recovery.get('original_failure_preserved') is True,'PAPER_RECOVERY_FLAGS')

def verify_groundcover_resolution(request,job,failed,resolved,failure_path):
    """Adopt native readback of a committed update; preserve failure, never replay."""
    check(failed.get('status')=='BOUND_MODULE_FAILED' and failed.get('write_started') is True and failed.get('committed') is True and failed.get('replayed') is False and 'UPDATE_SAVE_REOPEN_MISMATCH' in failed.get('error',''),'GROUNDCOVER_FAILURE_NOT_MATCHED')
    q=read(request)
    check(q['kind']=='groundcover_update' and resolved.get('status')=='SAVED_STILL_OPEN' and same(resolved['request'],request) and resolved['request_sha256']==digest(request) and resolved['job_sha256']==q['job_sha256'],'GROUNDCOVER_RESOLUTION_IDENTITY')
    check(same(resolved['failure'],failure_path) and resolved['failure_sha256']==digest(failure_path) and resolved['source_sha256']==job['input_sha256']==digest(job['input']),'GROUNDCOVER_SOURCE_PROTECTION')
    check(same(resolved['output'],job['output']) and resolved['sha256']==digest(job['output']) and resolved['emergency_sha256']==digest(failed['emergency']) and resolved['expected_sha256']==digest(resolved['expected']),'GROUNDCOVER_SAVED_EVIDENCE_CHANGED')
    recovery=resolved.get('recovery',{})
    check(recovery.get('status')=='COMMITTED_GROUNDCOVER_UPDATE_RECOVERED' and recovery.get('replayed') is False and recovery.get('production_entities_modified') is False and recovery.get('original_failure_preserved') is True and recovery.get('working_database_context_corrected') is True,'GROUNDCOVER_RECOVERY_FLAGS')
    changes=resolved.get('changes',{})
    check(changes.get('created')==[] and changes.get('updated')==[i['template_handle'] for i in job['items']] and changes.get('native_save_reopen_verified') is True,'GROUNDCOVER_RECOVERY_TARGETS')

def verify_preclone_resolution(path,job,receipt,resolution):
    """Original copy module proved rejection before its first clone; no replay."""
    check(receipt.get('status')=='BOUND_MODULE_FAILED' and receipt.get('committed') is False,'COPY_FAILURE_NOT_REJECTED')
    check(resolution.get('status')=='REJECTED_BEFORE_CLONE_RECOVERED' and resolution.get('stage')=='source_identity_before_any_clone','COPY_FAILURE_STAGE_UNKNOWN')
    check(all(resolution.get(k) is False for k in ('completed','replayed','cad_entities_modified')),'COPY_RESOLUTION_NOT_REJECTION')
    check(same(resolution['request'],path) and digest(path)==resolution['request_sha256'] and digest(job['receipt'])==resolution['failure_sha256'],'COPY_FAILURE_IDENTITY')
    request=read(path)
    check(resolution['job_sha256']==request['job_sha256'] and resolution['source_sha256']==job['input_sha256'] and resolution['reference_sha256']==job['source_sha256'],'COPY_RESOLUTION_SOURCE')
    check(resolution['failed_module_sha256']=='9796207639d7744af79e4dc92748ca23da352aae77bb241e2ebee82bc0182f71','COPY_FAILURE_IMPLEMENTATION_UNKNOWN')
    check(len(job['source_targets'])==1 and job['source_targets'][0]['type']=='TDbText' and receipt['error'].startswith('System.InvalidOperationException: TARGET_BOUNDS_CHANGED:'+job['source_targets'][0]['handle']+'\r\n'),'COPY_FAILURE_STAGE_MISMATCH')
    check(same(resolution['emergency'],receipt['emergency']) and digest(resolution['emergency'])==resolution['emergency_sha256'],'COPY_PROTECTION_CHANGED')

def verify_failed_base_resolution(path,job,receipt,resolution):
    kind=read(path)['kind']
    expected={'base_replace':'BASE_REPLACE_FAILED','model_import':'BASE_REPLACE_FAILED','viewport_camera':'VIEWPORT_SIDE_FAILED','viewport_layers':'VIEWPORT_SIDE_FAILED','paper_roots_copy':'PAPER_ROOTS_COPY_FAILED'}.get(kind)
    check(expected is not None and receipt.get('status')==expected and receipt.get('active_document_changed') is False and receipt.get('source_sha256')==job['input_sha256'],'BASE_FAILURE_NOT_SAFE_TO_RESOLVE')
    check(resolution.get('status')=='FAILED_WITH_LIVE_DOCUMENT_UNCHANGED' and resolution.get('completed') is False and resolution.get('replayed') is False,'BASE_RESOLUTION_NOT_FAILURE')
    check(digest(job['receipt'])==resolution['failure_sha256'] and same(resolution['request'],path),'BASE_FAILURE_IDENTITY')
    probe=read(resolution['idle_observation'])
    check(digest(resolution['idle_observation'])==resolution['idle_observation_sha256'] and probe.get('status')=='BOUND_HOST_READ_ONLY' and probe.get('cmdactive')==0 and same(probe['request'],path) and probe.get('source_sha256')==job['input_sha256'],'BASE_FAILURE_IDLE_EVIDENCE')
    request=read(path);dispatch=read(path.parent/(request['client_request_id']+'.dispatch.json'))
    check(same(dispatch['request'],path) and probe.get('pid')==dispatch['host']['pid'] and probe.get('created')==dispatch['host']['created'] and same(probe['document'],dispatch['document']),'BASE_FAILURE_LIVE_IDENTITY')
    check(digest(job['input'])==job['input_sha256'],'BASE_FAILURE_INPUT_CHANGED')
    # A failed candidate may exist but is never approved or substituted for the live document.
    check(resolution['candidate_exists']==Path(job['output']).is_file(),'BASE_FAILURE_CANDIDATE_EVIDENCE')
    if resolution['candidate_exists']:check(resolution['candidate_sha256']==digest(job['output']),'BASE_FAILED_CANDIDATE_CHANGED')

def verify_viewport_save_resolution(path,job,failed,resolved):
    """Adopt an already-saved camera candidate; never repeat the camera write."""
    check(failed.get('status')=='VIEWPORT_SIDE_FAILED' and failed.get('active_document_changed') is False
          and failed.get('candidate_exists') is True and failed.get('source_sha256')==job['input_sha256']
          and failed.get('error','').startswith('System.InvalidOperationException: NATIVE_SAVE_CHANGED'),
          'VIEWPORT_SAVE_FAILURE_NOT_MATCHED')
    q=read(path)
    check(q['kind']=='viewport_camera' and resolved.get('status')=='SAVED_STILL_OPEN'
          and same(resolved['request'],path) and resolved['request_sha256']==digest(path)
          and resolved['job_sha256']==q['job_sha256'],'VIEWPORT_SAVE_REQUEST_IDENTITY')
    check(same(resolved['failure'],job['receipt']) and resolved['failure_sha256']==digest(job['receipt'])
          and resolved['source_sha256']==job['input_sha256']==digest(job['input'])
          and resolved['reference_sha256']==job['source_sha256']==digest(job['source']),'VIEWPORT_SAVE_SOURCES_CHANGED')
    check(same(resolved['output'],job['output']) and same(resolved['live_document'],job['output'])
          and resolved['sha256']==digest(job['output']),'VIEWPORT_SAVE_CANDIDATE_CHANGED')
    check(same(resolved['baseline'],job['output']+'.input.dwg') and resolved['baseline_sha256']==digest(resolved['baseline']),
          'VIEWPORT_SAVE_BASELINE_CHANGED')
    recovery=resolved.get('recovery',{})
    check(recovery.get('status')=='SAVED_CAMERA_SAVE_NORMALIZATION_RECOVERED' and recovery.get('replayed') is False
          and recovery.get('candidate_rewritten') is False and recovery.get('prior_live_protection_saved') is True
          and recovery.get('original_failure_preserved') is True and recovery.get('width_height_tolerance')==1e-9
          and recovery.get('live_system_paper_ui_only') is True
          and recovery.get('all_other_paper_fields_exact') is True and recovery.get('source_camera_verified') is True
          and recovery.get('model_unchanged') is True,'VIEWPORT_SAVE_RECOVERY_FLAGS')
    for key in ('system_viewports_before','system_viewports_after'):
        rows=recovery.get(key)
        check(isinstance(rows,list) and rows and all(row.get('native_number')==1
              and row.get('native_first_viewport_confirmed') is True
              and row.get('fields')==['width','height','camera.center','camera.scale'] for row in rows),'VIEWPORT_SAVE_SYSTEM_WINDOW_PROOF')
    lineage=recovery.get('reference_lineage',{})
    check(lineage.get('root_native_role_verified') is True and lineage.get('metadata_only') is True
          and lineage.get('saved_lineage') and lineage.get('root_sha256')==digest(lineage['root']),
          'VIEWPORT_SAVE_REFERENCE_ROOT_PROOF')
    parent=lineage['root']
    for proof in lineage['saved_lineage']:
        rq=read(proof['request'])
        check(same(Path(proof['request']).parent,path.parent) and digest(proof['request'])==proof['request_sha256']
              and digest(rq['job_path'])==rq['job_sha256'],'VIEWPORT_SAVE_LINEAGE_REQUEST_CHANGED')
        sj=read(rq['job_path']);sr=read(sj['receipt'])
        check(same(sj['input'],parent) and sj['input_sha256']==digest(parent)
              and proof['receipt_sha256']==digest(sj['receipt']) and sr['pid']==resolved['pid'],
              'VIEWPORT_SAVE_LINEAGE_PARENT_CHANGED')
        next_path=sj['save_path'] if rq['kind']=='switch' else sj['output']
        status='CURRENT_SAVED_BEFORE_SWITCH' if rq['kind']=='switch' else 'SAVED_STILL_OPEN'
        field='saved' if rq['kind']=='switch' else 'output'
        check(sr.get('status')==status and same(sr[field],next_path) and sr['sha256']==digest(next_path)
              and not same(parent,next_path),'VIEWPORT_SAVE_LINEAGE_OUTPUT_CHANGED')
        parent=next_path
    check(same(parent,job['input']),'VIEWPORT_SAVE_LINEAGE_END_CHANGED')
    if recovery.get('finalization_only'):
        check(recovery.get('document_switched') is False and recovery.get('dwg_written') is False
              and recovery.get('dbmod_unchanged') is True,'VIEWPORT_FINALIZE_MUST_NOT_REPLAY_OR_WRITE')
        prior=read(resolved['prior_recovery_failure'])
        check(resolved['prior_recovery_failure_sha256']==digest(resolved['prior_recovery_failure'])
              and prior.get('status')=='SAVED_CAMERA_RECOVERY_FAILED'
              and prior.get('error','').startswith('System.InvalidOperationException: LIVE_SAVED_CAMERA_CHANGED'),
              'VIEWPORT_FINALIZE_PRIOR_SWITCH_FAILURE_REQUIRED')
    check(resolved.get('failed_module_sha256')=='1156b657c8583561033cb2b8cd9cca0b562ec4b6db309657c15b3b3cabb7f083',
          'VIEWPORT_SAVE_FAILED_COMPONENT_UNKNOWN')
    sw=read(resolved['switch_receipt'])
    check(resolved['switch_receipt_sha256']==digest(resolved['switch_receipt'])
          and sw.get('status')=='CURRENT_SAVED_BEFORE_SWITCH' and same(sw['next'],job['output'])
          and same(sw['saved'],resolved['protection']) and sw['sha256']==resolved['protection_sha256']==digest(resolved['protection'])
          and sw['pid']==resolved['pid'],'VIEWPORT_SAVE_PROTECTION_CHANGED')

def verify_viewport_switch_resolution(path,job,failed,resolved):
    from recover_cad_reference_switch import validate_viewport_failure
    q=read(path);sw=read(resolved['switch_receipt']);validate_viewport_failure(q,job,failed,sw)
    check(resolved.get('status')=='SAVED_STILL_OPEN' and same(resolved['request'],path) and resolved['request_sha256']==digest(path)
          and resolved['job_sha256']==q['job_sha256'],'VIEWPORT_RESOLUTION_IDENTITY')
    check(same(resolved['failure'],job['receipt']) and resolved['failure_sha256']==digest(job['receipt'])
          and resolved['source_sha256']==job['input_sha256']==digest(job['input']) and resolved['reference_sha256']==job['source_sha256']==digest(job['source']),'VIEWPORT_RESOLUTION_SOURCES')
    check(same(resolved['output'],job['output']) and same(resolved['live_document'],job['output']) and digest(job['output'])==resolved['sha256'],'VIEWPORT_RESOLUTION_CANDIDATE')
    check(same(resolved['switch_receipt'],job['receipt']+'.switch.json') and digest(resolved['switch_receipt'])==resolved['switch_receipt_sha256']
          and sw['pid']==resolved['pid'] and same(sw['saved'],resolved['previous_saved']) and digest(sw['saved'])==sw['sha256']==resolved['previous_sha256'],'VIEWPORT_RESOLUTION_PROTECTION')
    r=resolved.get('recovery',{})
    check(r.get('status')=='SAVED_VIEWPORT_SWITCH_RECOVERED' and all(r.get(k) is False for k in ('replayed','dwg_written'))
          and all(r.get(k) is True for k in ('dbmod_unchanged','original_failure_preserved','parent_reference_role_proven','model_inventory_and_paper_windows_equal','source_camera_matches_saved_and_live')),'VIEWPORT_RESOLUTION_NATIVE_READBACK')

def resolve_failed_base(folder,request_id,probe_path):
    matches=[r for r in request_records(folder) if r.get('id')==request_id]
    check(len(matches)==1 and matches[0]['kind'] in ('base_replace','model_import','viewport_camera','viewport_layers','paper_roots_copy'),'EXACT_BASE_REQUEST_REQUIRED')
    record=matches[0];path=Path(record['request']);job=read(record['job']);receipt=read(record['receipt'])
    check(record['state']=='RECEIPT_REQUIRES_RECONCILIATION','BASE_REQUEST_NOT_UNSETTLED_FAILURE')
    probe_path=Path(probe_path).resolve();check(same(probe_path.parent,folder),'PROBE_OUTSIDE_SESSION')
    check(probe_path.stat().st_mtime_ns>=Path(job['receipt']).stat().st_mtime_ns,'PROBE_PREDATES_FAILURE')
    output=Path(job['output']);resolution={'status':'FAILED_WITH_LIVE_DOCUMENT_UNCHANGED','request':str(path),'failure_sha256':digest(job['receipt']),'idle_observation':str(probe_path),'idle_observation_sha256':digest(probe_path),'candidate_exists':output.is_file(),'candidate_sha256':digest(output) if output.is_file() else None,'completed':False,'replayed':False}
    verify_failed_base_resolution(path,job,receipt,resolution)
    sidecar=Path(job['receipt']+'.resolution.json');atomic_new(sidecar,resolution)
    return {'state':'RESOLVED_REJECTED','resolution':str(sidecar),'completed':False,'replayed':False}

def verified_closed_host(req, job, receipt):
    """Settle a protected close once the exact writer is gone."""
    if req['kind'] != 'close' or receipt.get('status') != 'DOCUMENTS_CLOSED_AWAITING_ORDINARY_WINDOW_CLOSE':
        return False
    host = (req.get('timeline') or {}).get('owner_host') or {}
    pid = host.get('pid')
    if not isinstance(pid, int) or pid <= 0 or not host.get('created') or receipt.get('pid') != pid:
        return False
    documents = receipt.get('documents') or []
    if not documents or not all(
        d.get('closed') is True
        and same(Path(d['snapshot']).parent, job['recovery_dir'])
        and digest(d['snapshot']) == d['sha256']
        for d in documents
    ):
        return False
    if not same(receipt.get('result') or '', job['input']) or (
        receipt.get('result_hash') != job['input_sha256'] or digest(job['input']) != job['input_sha256']
    ):
        return False
    try:
        return process_identity(pid)['created'] != host['created']
    except ClientError as error:
        return 'HOST_EXITED' in str(error)


def request_records(folder, *, routing_handles=None, routing_reader=None):
    records = []
    def names():
        return {p.name for p in folder.glob("request*.json") if p.name == "request.json" or p.name.startswith("request_")}
    before = names(); files = [folder / n for n in before]
    for path in sorted(files):
        try:
            req = read(path)
            check(isinstance(req, dict), "REQUEST_OBJECT_REQUIRED")
            job_path = Path(req["job_path"])
            check(same(job_path.parent, folder), "JOB_OUTSIDE_SESSION")
            job = checked_job(job_path, req["job_sha256"])
            receipt_path = Path(job["receipt"])
            check(same(receipt_path.parent, folder), "RECEIPT_OUTSIDE_SESSION")
            try:
                receipt = read(receipt_path)
                check(isinstance(receipt, dict), "RECEIPT_OBJECT_REQUIRED")
            except FileNotFoundError:
                receipt = None
            interface_sidecar=Path(str(receipt_path)+'.interface-resolution.json')
            if req['kind']=='reference_read' and interface_sidecar.is_file():
                from .reference_diagnostic_receipts import verify as verify_xref_interface
                resolution=read(interface_sidecar)
                receipt=verify_xref_interface(path,job,resolution,'reference_layer_diag')
                receipt_path=Path(resolution['native_receipt'])
            outcome = "QUEUED" if path.name == "request.json" else "ACCEPTED_UNSETTLED"
            if receipt:
                outcome = "RECEIPT_REQUIRES_RECONCILIATION"
                expected = SUCCESS.get(req["kind"])
                if expected and receipt.get("status") == expected:
                    if req["kind"] in MUTATING_KINDS:
                        check(same(receipt["output"], job["output"]) and re.fullmatch(r"[a-f0-9]{64}", receipt["sha256"]), "SAVE_RECEIPT_IDENTITY")
                        check(Path(receipt["output"]).is_file(), "SAVED_OUTPUT_MISSING")
                    else:
                        if req["kind"] != "switch":
                            expected_source = job["source_sha256"] if req["kind"] == "text_read" and "source" in job else job["input_sha256"]
                            check(receipt.get("source_sha256") == expected_source, "RECEIPT_SOURCE_IDENTITY")
                    outcome = "RECEIPTED"
                    if req["kind"] == "switch" and job.get("switch_contract") == "NATIVE_OPEN_WITHOUT_SECOND_RESOLVE_V1":
                        from .document_switch import verify_opened
                        if not verify_opened(path, req, job, receipt):
                            outcome = "SWITCH_NOT_SETTLED"
                elif verified_closed_host(req,job,receipt):
                    outcome='RECEIPTED'
                elif receipt.get('status')=='REJECTED_BEFORE_WRITE':
                    check(receipt.get('write_started') is False and receipt.get('committed',False) is False and receipt.get('replayed') is False and receipt.get('emergency') is None and receipt.get('source_sha256')==job['input_sha256'],'PREWRITE_REJECTION_INVALID')
                    outcome='RESOLVED_REJECTED'
                elif verified_legacy_paper_read_failure(path,req,job,receipt):
                    outcome='RESOLVED_REJECTED'
                elif verified_page_map_missing_layout(path,req,job,receipt):
                    outcome='RESOLVED_REJECTED'
                elif req['kind']=='polyline_offset' and receipt.get('status')=='RECONCILED_OFFSET_DISPATCH_REJECTION':
                    verify_offset_dispatch_rejection(path,req,job,receipt)
                    outcome='RESOLVED_REJECTED'
                elif req['kind']=='inspect' and receipt.get('status')=='RECONCILED_READ_ONLY_REJECTION':
                    check(receipt.get('source_sha256')==job['input_sha256'] and receipt.get('reason')=='LAYOUT_INVALID_BEFORE_VIEW_CHANGE' and receipt.get('inspection_completed') is False and receipt.get('replayed') is False,'INVALID_RECONCILED_REJECTION')
                    check(Path(receipt['preserved_failure']).is_file() and Path(receipt['emergency']).is_file(),'RECONCILIATION_PROTECTION_MISSING')
                    outcome='RESOLVED_REJECTED'
                elif req['kind']=='inspect' and receipt.get('status')=='RECONCILED_READ_ONLY_DISPATCH_FAILURE':
                    check(receipt.get('source_sha256')==job['input_sha256'] and receipt.get('inspection_completed') is False and receipt.get('replayed') is False,'DISPATCH_RECONCILIATION_IDENTITY')
                    failed=read(receipt['preserved_dispatch']);probe=read(receipt['idle_observation'])
                    check(failed.get('status')=='BOUND_DISPATCH_FAILED' and same(failed['request'],path),'DISPATCH_FAILURE_EVIDENCE')
                    check(digest(receipt['idle_observation'])==receipt['idle_observation_sha256'] and probe.get('status')=='BOUND_HOST_READ_ONLY' and probe.get('cmdactive')==0 and same(probe['request'],path) and probe.get('source_sha256')==job['input_sha256'],'DISPATCH_IDLE_EVIDENCE')
                    outcome='RESOLVED_REJECTED'
                elif req['kind'] in ('paper_patch','text_patch','paper_index_create','paper_roots_activate','table_expand','xref_bind','frame_space_copy') and Path(str(receipt_path)+'.resolution.json').is_file():
                    r=read(str(receipt_path)+'.resolution.json')
                    check(r.get('status')=='ROLLED_BACK_TO_SAVED_CHECKPOINT' and r.get('completed') is False and r.get('replayed') is False and r.get('failed_candidate_adopted') is False,'PAPER_ROLLBACK_FLAGS')
                    check(r['request_sha256']==digest(path) and same(r['request'],path) and r['job_sha256']==req['job_sha256'] and r['failure_sha256']==digest(receipt_path),'PAPER_ROLLBACK_IDENTITY')
                    check(same(r['checkpoint'],job['input']) and r['checkpoint_sha256']==job['input_sha256']==digest(job['input']),'PAPER_ROLLBACK_CHECKPOINT')
                    check(same(r['emergency'],receipt['emergency']) and digest(r['emergency'])==r['emergency_sha256'] and digest(r['protection'])==r['protection_sha256'],'PAPER_ROLLBACK_PROTECTION')
                    sw=read(r['switch_receipt'])
                    check(digest(r['switch_receipt'])==r['switch_receipt_sha256'] and sw['status']=='CURRENT_SAVED_BEFORE_SWITCH' and same(sw['next'],job['input']) and same(sw['saved'],r['protection']) and sw['sha256']==r['protection_sha256'] and sw['pid']==r['pid'],'PAPER_ROLLBACK_NATIVE_SWITCH')
                    outcome='RESOLVED_REJECTED'
                elif req['kind'] in ('xref_attach','xref_instantiate') and Path(str(receipt_path)+'.resolution.json').is_file():
                    from .xref_recovery import verify
                    resolved_path=Path(str(receipt_path)+'.resolution.json');resolved=read(resolved_path)
                    verify(path,job,receipt,resolved)
                    receipt_path=resolved_path;receipt=resolved;outcome='RECEIPTED'
                elif req['kind']=='viewport_camera' and Path(str(receipt_path)+'.resolution.json').is_file() and read(str(receipt_path)+'.resolution.json').get('status')=='SAVED_STILL_OPEN':
                    resolved_path=Path(str(receipt_path)+'.resolution.json');resolved=read(resolved_path)
                    if resolved.get('recovery',{}).get('status')=='SAVED_CAMERA_SAVE_NORMALIZATION_RECOVERED':
                        verify_viewport_save_resolution(path,job,receipt,resolved)
                    else:
                        verify_viewport_switch_resolution(path,job,receipt,resolved)
                    receipt_path=resolved_path;receipt=resolved;outcome='RECEIPTED'
                elif req['kind'] in ('base_replace','model_import','viewport_camera','viewport_layers','paper_roots_copy') and Path(str(receipt_path)+'.resolution.json').is_file():
                    verify_failed_base_resolution(path,job,receipt,read(str(receipt_path)+'.resolution.json'))
                    outcome='RESOLVED_REJECTED'
                elif req['kind']=='viewport_restore' and Path(str(receipt_path)+'.resolution.json').is_file():
                    verify_viewport_restore_recovery(path,req,job,receipt,read(str(receipt_path)+'.resolution.json'))
                    outcome='RESOLVED_REJECTED'
                elif req['kind']=='dimension_endpoints' and Path(str(receipt_path)+'.resolution.json').is_file():
                    verify_dimension_rollback(path,req,job,receipt,read(str(receipt_path)+'.resolution.json'))
                    outcome='RESOLVED_REJECTED'
                elif req['kind']=='composing_bearing' and Path(str(receipt_path)+'.resolution.json').is_file():
                    verify_composing_rollback(path,req,job,receipt,read(str(receipt_path)+'.resolution.json'))
                    outcome='RESOLVED_REJECTED'
                elif req['kind']=='linear_dimension_create' and Path(str(receipt_path)+'.resolution.json').is_file():
                    resolved_path=Path(str(receipt_path)+'.resolution.json');resolved=read(resolved_path)
                    verify_linear_partial(path,req,job,receipt,resolved)
                    receipt_path=resolved_path;receipt=resolved;outcome='RESOLVED_PARTIAL'
                elif req['kind']=='paper_copy' and Path(str(receipt_path)+'.resolution.json').is_file():
                    verify_preclone_resolution(path,job,receipt,read(str(receipt_path)+'.resolution.json'))
                    outcome='RESOLVED_REJECTED'
                elif req['kind']=='groundcover_update' and Path(str(receipt_path)+'.resolution.json').is_file():
                    resolved_path=Path(str(receipt_path)+'.resolution.json');resolved=read(resolved_path)
                    verify_groundcover_resolution(path,job,receipt,resolved,receipt_path)
                    receipt_path=resolved_path;receipt=resolved;outcome='RECEIPTED'
                elif req['kind']=='paper_transform' and Path(str(receipt_path)+'.resolution.json').is_file():
                    resolved_path=Path(str(receipt_path)+'.resolution.json');resolved=read(resolved_path)
                    verify_paper_resolution(path,job,receipt,resolved,receipt_path)
                    receipt_path=resolved_path;receipt=resolved;outcome='RECEIPTED'
            facts = {}
            if routing_handles and routing_reader is not None:
                facts = routing_reader(receipt, job, routing_handles)
            records.append({**facts,"request": str(path), "id": req.get("client_request_id"), "kind": req["kind"],
                            "job": str(job_path), "receipt": str(receipt_path), "state": outcome,
                            "observed_mtime_ns": (receipt_path if receipt is not None else path).stat().st_mtime_ns,
                            "params_sha256": req.get("params_sha256"), "saved_output": receipt.get("output") if receipt else None,
                            **observe_request_timing(req,job,receipt)})
            record = records[-1]
            if path.name == "request.json" and settled(record):
                record["state"] = "QUEUED_WITH_RECEIPT"
            if (record["state"] == "ACCEPTED_UNSETTLED" and path.name.startswith("request_bound_")
                    and re.fullmatch(r"[A-Za-z0-9_-]{1,72}", record.get("id") or "")):
                detail = dispatch_detail(path, record["id"])
                if detail["stage"] != "transport":
                    record["dispatch_failure"] = detail
        except (OSError, ValueError, KeyError, TypeError) as exc:
            records.append({"request": str(path), "state": "UNREADABLE_REQUEST", "error": str(exc)})
    check(before == names(), "QUEUE_CHANGED_DURING_READ: 原生正在接单；只重读状态，不发请求")
    # Queue archive names contain random IDs. Time orders this diagnostic list only;
    # it must never select a drawing, establish authorization, or prove acceptance.
    return sorted(records, key=lambda r: (r.get("observed_mtime_ns", 0), r["request"]))


def status_view(snap, request_id=None):
    """Bounded status, with all unsettled requests retained and no replay side effect."""
    records = snap["requests"]
    pending = [r for r in records if not settled(r)]
    if request_id is not None:
        check(isinstance(request_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,72}", request_id), "REQUEST_ID_INVALID")
        selected = [r for r in records if r.get("id") == request_id]
        check(selected, "REQUEST_ID_NOT_FOUND: " + request_id + "；未查到不代表未执行，禁止据此重发")
        check(len(selected) == 1, "REQUEST_ID_AMBIGUOUS: " + request_id)
    else:
        selected = [r for r in records if settled(r)][-3:]
    return {**snap, "request_counts": {"total": len(records), "unsettled": len(pending)},
            "requests": pending + [r for r in selected if r not in pending],
            "requested_id": request_id, "replayed": False,
            "ordering": "receipt/request file mtime; display order only, not drawing authority"}
