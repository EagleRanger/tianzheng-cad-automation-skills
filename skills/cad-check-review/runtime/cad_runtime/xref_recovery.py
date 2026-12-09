"""Recognize a hash-bound native recovery without replaying the failed attach."""
from pathlib import Path
from .common import check
from .storage import read, digest, same, atomic_new


def verify(request, job, failure, resolution):
    r = resolution
    check(r.get('status') == 'SAVED_STILL_OPEN' and r.get('replayed') is False,
          'XREF_RECOVERY_FLAGS')
    req = read(request)
    check(req['kind'] in ('xref_attach','xref_instantiate') and same(r['request'], request)
          and digest(request) == r['request_sha256']
          and digest(req['job_path']) == req['job_sha256'] == r['job_sha256']
          and digest(job['receipt']) == r['failure_sha256'], 'XREF_RECOVERY_REQUEST')
    check(failure.get('status') == 'BOUND_MODULE_FAILED'
          and failure.get('stage') == 'live_readback'
          and failure.get('error', '').splitlines()[0] == 'System.InvalidOperationException: LOCAL_ROOTS_OR_LAYOUTS_CHANGED', 'XREF_RECOVERY_FAILURE')
    for key in ('manifest', 'recovery_receipt', 'diagnostic', 'states'):
        check(digest(r[key]) == r[key + '_sha256'], 'XREF_RECOVERY_EVIDENCE:' + key)
    m, saved, diag, states = [read(r[k]) for k in ('manifest', 'recovery_receipt', 'diagnostic', 'states')]
    check(m['entry'] == 'HLCADXREFATTACHRECOVERV1'
          and same(m['request'], request) and m['request_sha256'] == r['request_sha256']
          and same(m['receipt'], r['recovery_receipt'])
          and m['failure_sha256'] == r['failure_sha256']
          and digest(m['dll']) == m['dll_sha256']
          and saved['pid'] == m['host']['pid'] == r['pid'], 'XREF_RECOVERY_MANIFEST')
    check(digest(job['input']) == job['input_sha256'] == m['source_sha256']
          and digest(job['output'] + '.before.dwg') == m['snapshot_sha256']
          and digest(failure['emergency']) == m['emergency_sha256'], 'XREF_RECOVERY_PROTECTION')
    check(same(m['diagnostic'], r['diagnostic']) and m['diagnostic_sha256'] == r['diagnostic_sha256']
          and diag['status'] == 'ATTACH_FAILURE_PAIR_READ_ONLY'
          and diag['before_state'] == diag['after_state']
          and states['before'] == states['saved_after'] == states['live_after'] == diag['before_state'],
          'XREF_RECOVERY_PROTECTED_STATES')
    check(saved['status'] == 'SAVED_STILL_OPEN'
          and saved['recovery'] == 'EXISTING_NATIVE_ATTACH_STATE_SAVED_NO_REPLAY'
          and same(saved['original_failure'], job['receipt'])
          and same(saved['output'], job['output']) and same(r['output'], job['output'])
          and digest(job['output']) == saved['sha256'] == r['sha256'], 'XREF_RECOVERY_SAVED_OUTPUT')
    changes = saved['changes']; state = changes['state']
    check(changes['operation'] == req['kind']
          and changes['persisted_before_after_and_live_equal'] is True
          and changes['native_attach_replayed'] is False
          and state['status'] == 'Resolved' and state['name'] == job['name']
          and state['path'] == job['relative_path'] and state['layer'] == job['layer']
          and state['matrix'] == [1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1], 'XREF_RECOVERY_NATIVE_STATE')


def reconcile(manifest):
    m = read(manifest); req = read(m['request']); job = read(req['job_path'])
    saved = read(m['receipt'])
    r = dict(status='SAVED_STILL_OPEN', replayed=False, visual_verified=False,
             request=m['request'], request_sha256=digest(m['request']),
             job_sha256=req['job_sha256'], failure_sha256=digest(job['receipt']),
             output=saved['output'], sha256=saved['sha256'], pid=saved['pid'])
    for key, path in [('manifest', str(manifest)), ('recovery_receipt', m['receipt']),
                      ('diagnostic', m['diagnostic']), ('states', m['receipt'] + '.states.json')]:
        r[key] = path; r[key + '_sha256'] = digest(path)
    verify(m['request'], job, read(job['receipt']), r)
    sidecar = Path(job['receipt'] + '.resolution.json')
    if sidecar.exists():
        check(read(sidecar) == r, 'XREF_RECOVERY_RESOLUTION_EXISTS')
    else:
        atomic_new(sidecar, r)
    return {'resolution': str(sidecar), 'state': 'RECEIPTED', 'replayed': False}
