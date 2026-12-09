"""Verify native Open completion separately from the preceding protected save."""
from pathlib import Path
import re
from .storage import read, digest, same
from .common import check


def verify_opened(request, req, job, saved):
    if Path(job['receipt'] + '.open-resolution.json').is_file():
        return verify_recovered(request, req, job, saved)
    opened_path = Path(job['receipt'] + '.opened.json')
    if Path(job['receipt'] + '.open-failure.json').exists() or not opened_path.exists():
        return False
    dispatch = read(request.parent / (req['client_request_id'] + '.dispatch.json'))
    check(dispatch['entry'] == 'HLCADDOCUMENTSWITCHV1'
          and digest(dispatch['dll']) == dispatch['dll_sha256']
          and same(dispatch['request'], request)
          and dispatch['request_sha256'] == digest(request), 'SWITCH_OPEN_DISPATCH_IDENTITY')
    opened = read(opened_path)
    check(saved['pid'] == opened['pid'] == dispatch['host']['pid']
          and same(saved['saved'], job['save_path'])
          and bool(re.fullmatch(r'[a-f0-9]{64}', saved['sha256']))
          and Path(saved['saved']).is_file()
          and same(saved['next'], job['next_path'])
          and same(opened['source_protected'], job['save_path']), 'SWITCH_PROTECTION_IDENTITY')
    check(opened['status'] == 'OPENED_NATIVE_WITHOUT_SECOND_RESOLVE'
          and same(opened['target'], job['next_path'])
          and opened['sha256'] == job['next_sha256']
          and opened['dwg_target_written'] is False, 'SWITCH_OPEN_TARGET_IDENTITY')
    check(opened['required_layer_count'] == len(job['required_layers'])
          and type(opened['layer_count']) is int and opened['layer_count'] >= 1
          and type(opened['dependent_layer_count']) is int
          and 0 <= opened['dependent_layer_count'] <= opened['layer_count'], 'SWITCH_LAYER_READBACK_INVALID')
    return True


def verify_recovered(request, req, job, saved, resolution=None):
    if resolution is None:
        resolution = read(job['receipt'] + '.open-resolution.json')
    check(resolution['status'] == 'SWITCH_LAYER_ASSERTION_RECOVERED'
          and same(resolution['request'], request) and resolution['request_sha256'] == digest(request), 'SWITCH_RECOVERY_REQUEST')
    for key in ('manifest', 'native_receipt', 'original_dispatch', 'original_failure'):
        check(digest(resolution[key]) == resolution[key+'_sha256'], 'SWITCH_RECOVERY_EVIDENCE:' + key)
    m=read(resolution['manifest']); native=read(resolution['native_receipt']); old=read(resolution['original_dispatch'])
    failed=read(resolution['original_failure'])
    check(old['entry']=='HLCADDOCUMENTSWITCHV1' and old['dll_sha256']=='38a1b7c98771b6c2ba4d8f239a1b09d44f7f49299a43b8d85aee90a6ed5be31f'
          and same(old['request'],request) and old['request_sha256']==resolution['request_sha256'], 'SWITCH_RECOVERY_ORIGINAL_DISPATCH')
    check(m['entry']=='HLCADDOCUMENTSWITCHFINALIZEV1'
          and m['dll_sha256']=='d80ed0d34548ff1d0c7b3b3b9fce5560777d9efd67c3c4e591309a423ef9ef40'
          and digest(m['dll'])==m['dll_sha256'] and m['host']==old['host']
          and same(m['request'],request) and m['request_sha256']==resolution['request_sha256'], 'SWITCH_RECOVERY_NATIVE_BINDING')
    check(same(resolution['original_failure'],job['receipt']+'.open-failure.json')
          and failed['status']=='NATIVE_SWITCH_FAILED' and failed['started'] is True and failed['replayed'] is False,
          'SWITCH_RECOVERY_FAILURE_STAGE')
    absent=m['absent_layer_assertions']
    check(len(absent)==1 and absent[0] in job['required_layers'] and 'EXPECTED_LAYER_MISSING:'+absent[0] in failed['error']
          and native['absent_layer_assertions']==absent
          and set(native['verified_required_layers'])==set(job['required_layers'])-set(absent), 'SWITCH_RECOVERY_ASSERTION_SCOPE')
    check(native['status']=='OPENED_NATIVE_WITH_INVALID_LAYER_ASSERTION_RECOVERED'
          and native['pid']==saved['pid']==old['host']['pid']
          and same(native['target'],job['next_path']) and native['sha256']==job['next_sha256']==digest(job['next_path'])
          and same(saved['next'],job['next_path'])
          and same(native['source_protected'],job['save_path']) and same(saved['saved'],job['save_path'])
          and native['source_protected_sha256']==saved['sha256']==digest(job['save_path']), 'SWITCH_RECOVERY_TARGET_AND_PROTECTION')
    check(all(native[k] is True for k in ('root_inventory_equal','layer_inventory_equal','reference_inventory_equal','dbmod_unchanged','metadata_only','original_failure_preserved'))
          and all(native[k] is False for k in ('dwg_target_written','replayed','switched_again')), 'SWITCH_RECOVERY_READBACK_FLAGS')
    return True
