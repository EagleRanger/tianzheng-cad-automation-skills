"""Complete an already-opened reference switch rejected by terrain validation."""
import argparse, json, re, shutil, subprocess
from pathlib import Path
from cad_runtime.storage import read, digest, atomic_new, lock, same
from cad_runtime.common import check
from cad_runtime.host import process_identity
from cad_runtime.bound_edits import require_entry
ROOT = Path(__file__).resolve().parent

def validate_failure(q, job, failure, saved):
    check(q['kind'] == 'switch', 'SWITCH_REQUIRED')
    check(failure['status'] == 'HOLD' and failure['error'].startswith('System.InvalidOperationException: TERRAIN_NOT_RESOLVED')
          and 'V736BaseSession.ResolveTerrain(' in failure['error'] and 'V736BaseSession.SwitchDocument(' in failure['error'], 'EXACT_POST_OPEN_TERRAIN_FAILURE')
    check(same(failure['live'], job['next_path']), 'OPENED_REFERENCE_REQUIRED')
    check(saved['status'] == 'CURRENT_SAVED_BEFORE_SWITCH' and same(saved['saved'], job['save_path'])
          and same(saved['next'], job['next_path']), 'PREVIOUS_SAVED_SWITCH_REQUIRED')

def validate_saved_lineage(q, job, receipt, known, pid):
    """A saved descendant must link to a proven input digest, not just a live name."""
    parent = next((p for p in known if same(p, job['input'])), None)
    check(parent is not None and known[parent] == job['input_sha256'], 'UNPROVEN_SAVE_PARENT')
    check(receipt['pid'] == pid, 'SAVE_HOST_MISMATCH')
    if q['kind'] == 'switch':
        check(receipt['status'] == 'CURRENT_SAVED_BEFORE_SWITCH' and same(receipt['saved'], job['save_path'])
              and same(receipt['next'], job['next_path']), 'SAVE_LINEAGE_RECEIPT')
        path = job['save_path']
    else:
        check(receipt['status'] == 'SAVED_STILL_OPEN' and same(receipt['output'], job['output']), 'SAVE_LINEAGE_RECEIPT')
        path = job['output']
    check(not same(path, parent), 'SAVE_OVERWRITE_NOT_LINEAGE')
    return path, receipt['sha256']

def validate_viewport_failure(q, job, failure, saved):
    check(q['kind']=='viewport_camera','CAMERA_RECOVERY_REQUIRED')
    check(failure.get('status')=='VIEWPORT_SIDE_FAILED' and failure.get('active_document_changed') is True
          and failure.get('candidate_exists') is True and same(failure['candidate_path'],job['output'])
          and failure.get('source_sha256')==job['input_sha256'],'SAVED_ACTIVE_CAMERA_CANDIDATE_REQUIRED')
    error=failure.get('error','')
    check(error.startswith('System.InvalidOperationException: TERRAIN_NOT_RESOLVED')
          and 'V736BaseSession.ResolveTerrain(' in error and 'V736BaseSession.SwitchDocument(' in error,'EXACT_CAMERA_POST_OPEN_TERRAIN_FAILURE')
    check(saved.get('status')=='CURRENT_SAVED_BEFORE_SWITCH' and same(saved['saved'],job['output']+'.pre_replace.dwg')
          and same(saved['next'],job['output']),'CAMERA_PREVIOUS_SAVED_REQUIRED')

def saved_chain(folder, target, registrations, pid):
    """Find one existing receipt chain to a registered root; no newly invented role."""
    roots={}
    for path in registrations:
        r=read(path);check(same(Path(path).resolve().parent,folder) and r['status']=='SOURCE_REGISTERED_NO_DRAWING_CHANGE'
            and r['role']=='reference' and r['pid']==pid and r['document_unchanged'] and not r['dwg_written'],'REGISTERED_REFERENCE_REQUIRED')
        check(digest(r['registered_path'])==r['registered_sha256'],'REFERENCE_CHANGED');roots[str(Path(r['registered_path']).resolve()).lower()]=r['registered_path']
    rows={}
    for path in folder.glob('request_*.json'):
        q=read(path);j=read(q['job_path']);receipt=Path(j['receipt'])
        if not j.get('output') or not receipt.is_file():continue
        r=read(receipt)
        if r.get('status')!='SAVED_STILL_OPEN':continue
        key=str(Path(j['output']).resolve()).lower();check(key not in rows,'AMBIGUOUS_SAVED_LINEAGE');rows[key]=(path,q,j,r)
    reverse=[];current=str(Path(target).resolve()).lower();seen=set()
    while current not in roots:
        check(current not in seen and current in rows,'SAVED_LINEAGE_ROOT_MISSING');seen.add(current);path,q,j,r=rows[current]
        check(same(Path(q['job_path']).parent,folder) and same(Path(j['receipt']).parent,folder) and digest(q['job_path'])==q['job_sha256'],'LINEAGE_FILE_SCOPE_OR_JOB_CHANGED')
        check(r['pid']==pid and same(r['output'],j['output']) and digest(j['output'])==r['sha256'] and digest(j['input'])==j['input_sha256'],'LINEAGE_SAVED_IDENTITY')
        reverse.append({'request':str(path),'request_sha256':digest(path),'receipt_sha256':digest(j['receipt'])});current=str(Path(j['input']).resolve()).lower()
    return roots[current],list(reversed(reverse))

def run_viewport(state, build, request, name='viewport_switch_recovery', registrations=()):
    """Read back the existing saved/live candidate; finish metadata only, never replay."""
    check(re.fullmatch(r'[A-Za-z0-9_-]{1,80}',name) is not None,'INVALID_RECOVERY_NAME')
    binding=read(state)['session_client'];folder=Path(binding['session_dir'])
    with lock(folder):
        check(process_identity(binding['host']['pid'])==binding['host'],'HOST_IDENTITY')
        request=Path(request).resolve();check(same(request.parent,folder),'REQUEST_SCOPE');q=read(request);job=read(q['job_path'])
        check(same(Path(q['job_path']).parent,folder) and digest(q['job_path'])==q['job_sha256'],'JOB_IDENTITY')
        failure=Path(job['receipt']);switch=Path(str(failure)+'.switch.json');resolution=Path(str(failure)+'.resolution.json')
        check(same(failure.parent,folder) and not resolution.exists(),'RECOVERY_SCOPE_OR_ALREADY_RECORDED')
        f=read(failure);saved=read(switch);validate_viewport_failure(q,job,f,saved)
        check(saved['pid']==binding['host']['pid'] and digest(saved['saved'])==saved['sha256'],'SWITCH_SAVE_IDENTITY')
        check(not (folder/'session_failure.json').exists() and not (folder/'request.json').exists(),'NATIVE_SESSION_FAILURE_OR_QUEUE')
        s=read(folder/'session_status.json');check(same(s['last_saved'],job['input']) and s['last_sha256']==job['input_sha256'],'OLD_SAVED_CHECKPOINT')
        check(digest(job['input'])==job['input_sha256'] and digest(job['source'])==job['source_sha256'],'INPUT_SOURCE_CHANGED')
        root,lineage=saved_chain(folder,job['input'],registrations,binding['host']['pid'])
        b=read(build);check(digest(b['dll'])==b['sha256'],'BUILD_CHANGED');entry='HLCADVIEWPORTSWITCHRECOVERV2';require_entry(b['dll'],entry)
        dll=Path(binding['loaded_dll']).parent/('HLFixed_'+b['sha256'][:12]+'.dll')
        if not dll.exists():shutil.copyfile(b['dll'],dll)
        check(digest(dll)==b['sha256'],'TRUSTED_BINARY_CHANGED');manifest=folder/(name+'.dispatch.json')
        check(not manifest.exists(),'ALREADY_DISPATCHED_DO_NOT_REPLAY')
        atomic_new(manifest,{**binding,'request':str(request),'request_sha256':digest(request),'failure':str(failure),'failure_sha256':digest(failure),
            'resolution':str(resolution),'candidate_sha256':digest(job['output']),'switch_receipt':str(switch),'switch_sha256':digest(switch),'lineage_root':root,'saved_lineage':lineage,
            'document':job['output'],'saved_path':s['last_saved'],'source_sha256':s['last_sha256'],
            'dll':str(dll),'dll_sha256':b['sha256'],'entry':entry,'dispatch_receipt':str(folder/(name+'.dispatch.receipt.json'))})
        quote=lambda value:"'"+str(value).replace("'","''")+"'";script=manifest.with_suffix('.ps1')
        with script.open('x',encoding='utf-8-sig') as out:out.write("$ErrorActionPreference='Stop'\n& "+quote(ROOT/'invoke_bound_cad_module.ps1')+' -Manifest '+quote(manifest)+'\nif($LASTEXITCODE){exit $LASTEXITCODE}\n')
        result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(ROOT/'run_private_cad_script.ps1'),'-Desktop','HLBase736_'+binding['base_job_sha256'][:12],'-Script',str(script)],capture_output=True,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        check(result.returncode==0,'RECOVERY_DISPATCH_FAILED_CHECK_RECEIPT_NO_REPLAY')
        return {'status':'RECOVERY_DISPATCHED_PENDING_RECEIPT','receipt':str(resolution),'replayed':False,'helper':result.stdout.decode(errors='replace')}

def run(state, build, request, registrations, saved_requests=(), name='reference_switch_recovery'):
    check(re.fullmatch(r'[A-Za-z0-9_-]{1,80}', name) is not None, 'INVALID_RECOVERY_NAME')
    binding = read(state)['session_client']; folder = Path(binding['session_dir'])
    with lock(folder):
        check(process_identity(binding['host']['pid']) == binding['host'], 'HOST_IDENTITY')
        request = Path(request).resolve(); check(same(request.parent, folder), 'REQUEST_SCOPE')
        q=read(request);job=read(q['job_path']);check(digest(q['job_path'])==q['job_sha256'],'JOB_IDENTITY')
        failure=folder/'session_failure.json'; f=read(failure); saved=read(job['receipt'])
        validate_failure(q,job,f,saved)
        check(f['pid']==binding['host']['pid'] and digest(job['next_path'])==job['next_sha256'] and digest(job['save_path'])==saved['sha256'],'SAVED_IDENTITIES')
        s=read(folder/'session_status.json'); check(s['last_sha256']==job['input_sha256'] and same(s['last_saved'],job['input']),'EXPECTED_OLD_CHECKPOINT')
        proofs=[]; paths=[]; known={}; lineage=[]
        config=read(binding['base_job'])
        for rpath in registrations:
            rpath=Path(rpath).resolve();check(same(rpath.parent,folder),'REGISTRATION_SCOPE');r=read(rpath)
            check(r['status']=='SOURCE_REGISTERED_NO_DRAWING_CHANGE' and r['role']=='reference' and r['pid']==binding['host']['pid'] and r['document_unchanged'] and not r['dwg_written'],'REGISTERED_REFERENCE_REQUIRED')
            check(not any(same(r['registered_path'],config[k]) for k in ('garden','planting','terrain')),'PRIMARY_DOCUMENT_NOT_REFERENCE')
            check(same(Path(r['registered_path']).parent,folder) and digest(r['registered_path'])==r['registered_sha256'],'REFERENCE_CHANGED')
            proofs.append({'receipt':str(rpath),'sha256':digest(rpath)});paths.append(r['registered_path']);known[r['registered_path']]=r['registered_sha256']
        for spath in saved_requests:
            spath=Path(spath).resolve();check(same(spath.parent,folder),'LINEAGE_REQUEST_SCOPE');sq=read(spath)
            check(same(Path(sq['job_path']).parent,folder) and digest(sq['job_path'])==sq['job_sha256'],'LINEAGE_JOB_IDENTITY')
            sj=read(sq['job_path']);check(same(Path(sj['receipt']).parent,folder),'LINEAGE_RECEIPT_SCOPE');sr=read(sj['receipt'])
            path,sha=validate_saved_lineage(sq,sj,sr,known,binding['host']['pid'])
            check(same(Path(path).parent,folder) and not any(same(path,config[k]) for k in ('garden','planting','terrain')),'LINEAGE_TARGET_SCOPE')
            check(digest(sj['input'])==sj['input_sha256'] and digest(path)==sha,'LINEAGE_FILE_CHANGED')
            known[path]=sha;paths.append(path);lineage.append({'request':str(spath),'request_sha256':digest(spath),'receipt_sha256':digest(sj['receipt'])})
        check(any(same(p,job['next_path']) for p in paths),'CURRENT_REFERENCE_PROOF_REQUIRED')
        b=read(build);check(digest(b['dll'])==b['sha256'],'BUILD_CHANGED');entry='HLCADREFERENCESWITCHRECOVERV3' if 'HLCADREFERENCESWITCHRECOVERV3' in b.get('commands',[]) else 'HLCADREFERENCESWITCHRECOVERV2';require_entry(b['dll'],entry)
        dll=Path(binding['loaded_dll']).parent/('HLFixed_'+b['sha256'][:12]+'.dll')
        if not dll.exists():shutil.copyfile(b['dll'],dll)
        check(digest(dll)==b['sha256'],'TRUSTED_BINARY_CHANGED')
        manifest=folder/(name+'.dispatch.json');check(not manifest.exists(),'ALREADY_DISPATCHED_DO_NOT_REPLAY')
        resolution=folder/(name+'.receipt.json')
        atomic_new(manifest,{**binding,'request':str(request),'request_sha256':digest(request),'failure':str(failure),'failure_sha256':digest(failure),
            'resolution':str(resolution),'archive':str(folder/('session_failure.'+name+'.archived.json')),'registrations':proofs,'saved_lineage':lineage,
            'document':job['next_path'],'saved_path':s['last_saved'],'source_sha256':s['last_sha256'],
            'dll':str(dll),'dll_sha256':b['sha256'],'entry':entry,'dispatch_receipt':str(folder/(name+'.dispatch.receipt.json'))})
        quote=lambda s:"'"+str(s).replace("'","''")+"'"
        script=manifest.with_suffix('.ps1')
        with script.open('x',encoding='utf-8-sig') as w:w.write("$ErrorActionPreference='Stop'\n& "+quote(ROOT/'invoke_bound_cad_module.ps1')+' -Manifest '+quote(manifest)+'\nif($LASTEXITCODE){exit $LASTEXITCODE}\n')
        p=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(ROOT/'run_private_cad_script.ps1'),'-Desktop','HLBase736_'+binding['base_job_sha256'][:12],'-Script',str(script)],capture_output=True,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        check(p.returncode==0,'RECOVERY_DISPATCH_FAILED_CHECK_RECEIPT_NO_REPLAY')
        return {'status':'RECOVERY_DISPATCHED_PENDING_RECEIPT','receipt':str(resolution),'replayed':False}

def run_terrain_alias(state, build, request, terrain_alias, name='terrain_alias_recovery'):
    """Correct a same-byte dependency path after a saved/opened switch; no DWG edits."""
    check(re.fullmatch(r'[A-Za-z0-9_-]{1,80}',name) is not None,'INVALID_RECOVERY_NAME')
    binding=read(state)['session_client'];folder=Path(binding['session_dir'])
    with lock(folder):
        check(process_identity(binding['host']['pid'])==binding['host'],'HOST_IDENTITY')
        request=Path(request).resolve();check(same(request.parent,folder),'REQUEST_SCOPE')
        q=read(request);job=read(q['job_path']);check(same(Path(q['job_path']).parent,folder) and digest(q['job_path'])==q['job_sha256'],'JOB_IDENTITY')
        failure=folder/'session_failure.json';f=read(failure);saved=read(job['receipt']);validate_failure(q,job,f,saved)
        check(f['pid']==binding['host']['pid'] and saved['pid']==binding['host']['pid'] and digest(saved['saved'])==saved['sha256'] and digest(job['next_path'])==job['next_sha256'],'SAVED_AND_OPEN_SOURCE_IDENTITY')
        alias=Path(terrain_alias).resolve();config=read(binding['base_job'])
        check(same(alias.parent,folder) and not same(alias,config['terrain']) and digest(alias)==digest(config['terrain'])==config['terrain_sha256'],'IDENTICAL_TERRAIN_ALIAS_REQUIRED')
        point=read(folder/'session_status.json');b=read(build);check(digest(b['dll'])==b['sha256'],'BUILD_CHANGED');entry='HLCADREFERENCESWITCHRECOVERV3';require_entry(b['dll'],entry)
        dll=Path(binding['loaded_dll']).parent/('HLFixed_'+b['sha256'][:12]+'.dll')
        if not dll.exists():shutil.copyfile(b['dll'],dll)
        check(digest(dll)==b['sha256'],'TRUSTED_BINARY_CHANGED');manifest=folder/(name+'.dispatch.json');resolution=folder/(name+'.receipt.json')
        check(not manifest.exists() and not resolution.exists(),'ALREADY_DISPATCHED_DO_NOT_REPLAY')
        atomic_new(manifest,{**binding,'request':str(request),'request_sha256':digest(request),'failure':str(failure),'failure_sha256':digest(failure),'resolution':str(resolution),'archive':str(folder/('session_failure.'+name+'.archived.json')),'terrain_path':str(alias),'terrain_sha256':digest(alias),'document':job['next_path'],'saved_path':point['last_saved'],'source_sha256':point['last_sha256'],'dll':str(dll),'dll_sha256':b['sha256'],'entry':entry,'dispatch_receipt':str(folder/(name+'.dispatch.receipt.json'))})
        quote=lambda value:"'"+str(value).replace("'","''")+"'";script=manifest.with_suffix('.ps1')
        with script.open('x',encoding='utf-8-sig') as out:out.write("$ErrorActionPreference='Stop'\n& "+quote(ROOT/'invoke_bound_cad_module.ps1')+' -Manifest '+quote(manifest)+'\nif($LASTEXITCODE){exit $LASTEXITCODE}\n')
        result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(ROOT/'run_private_cad_script.ps1'),'-Desktop','HLBase736_'+binding['base_job_sha256'][:12],'-Script',str(script)],capture_output=True,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        check(result.returncode==0,'RECOVERY_DISPATCH_FAILED_CHECK_RECEIPT_NO_REPLAY')
        return {'status':'RECOVERY_DISPATCHED_PENDING_RECEIPT','receipt':str(resolution),'replayed':False}

def run_protected_close(state, build, request, name='held_reference_close'):
    """Dispatch the existing protected lifecycle against an exact held switch.

    This does not clear HOLD or replay the switch. The native close receipt must
    confirm every document closed before the existing normal window-close helper.
    """
    check(re.fullmatch(r'[A-Za-z0-9_-]{1,80}',name) is not None,'INVALID_RECOVERY_NAME')
    binding=read(state)['session_client'];folder=Path(binding['session_dir'])
    with lock(folder):
        check(process_identity(binding['host']['pid'])==binding['host'],'HOST_IDENTITY')
        request=Path(request).resolve();check(same(request.parent,folder),'REQUEST_SCOPE')
        q=read(request);job=read(q['job_path'])
        check(same(Path(q['job_path']).parent,folder) and digest(q['job_path'])==q['job_sha256'],'JOB_IDENTITY')
        failure=folder/'session_failure.json';f=read(failure);saved=read(job['receipt']);validate_failure(q,job,f,saved)
        check(f['pid']==binding['host']['pid'] and saved['pid']==binding['host']['pid']
              and digest(saved['saved'])==saved['sha256'] and digest(job['next_path'])==job['next_sha256'],'SAVED_AND_OPEN_SOURCE_IDENTITY')
        check(not (folder/'request.json').exists(),'PENDING_REQUEST')
        point=read(folder/'session_status.json');b=read(build)
        check(digest(b['dll'])==b['sha256'],'BUILD_CHANGED');entry='HLCADHELDREFERENCECLOSEV1';require_entry(b['dll'],entry)
        dll=Path(binding['loaded_dll']).parent/('HLFixed_'+b['sha256'][:12]+'.dll')
        if not dll.exists():shutil.copyfile(b['dll'],dll)
        check(digest(dll)==b['sha256'],'TRUSTED_BINARY_CHANGED')
        manifest=folder/(name+'.dispatch.json');resolution=folder/(name+'.receipt.json')
        close_receipt=folder/(name+'.close.json');recovery_dir=folder/(name+'_protected')
        check(not any(p.exists() for p in [manifest,resolution,close_receipt,recovery_dir]),'ALREADY_DISPATCHED_DO_NOT_REPLAY')
        atomic_new(manifest,{**binding,'request':str(request),'request_sha256':digest(request),
            'failure':str(failure),'failure_sha256':digest(failure),'resolution':str(resolution),
            'close_receipt':str(close_receipt),'recovery_dir':str(recovery_dir),
            'document':job['next_path'],'saved_path':point['last_saved'],'source_sha256':point['last_sha256'],
            'dll':str(dll),'dll_sha256':b['sha256'],'entry':entry,'dispatch_receipt':str(folder/(name+'.dispatch.receipt.json'))})
        quote=lambda value:"'"+str(value).replace("'","''")+"'";script=manifest.with_suffix('.ps1')
        with script.open('x',encoding='utf-8-sig') as out:
            out.write("$ErrorActionPreference='Stop'\n& "+quote(ROOT/'invoke_bound_cad_module.ps1')+' -Manifest '+quote(manifest)+'\nif($LASTEXITCODE){exit $LASTEXITCODE}\n')
        result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(ROOT/'run_private_cad_script.ps1'),'-Desktop','HLBase736_'+binding['base_job_sha256'][:12],'-Script',str(script)],capture_output=True,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        check(result.returncode==0,'CLOSE_DISPATCH_FAILED_CHECK_RECEIPT_NO_REPLAY')
        return {'status':'PROTECTED_CLOSE_DISPATCHED_PENDING_RECEIPT','receipt':str(resolution),'close_receipt':str(close_receipt),'binding_manifest':str(manifest),'desktop':'HLBase736_'+binding['base_job_sha256'][:12],'replayed':False,'process_exit_verified':False}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('state','build','request'):p.add_argument('--'+n,required=True)
    p.add_argument('--registration',action='append',default=[])
    p.add_argument('--terrain-alias',help='Exact resolved same-content terrain path; preserves DWG reference name')
    p.add_argument('--viewport',action='store_true',help='Saved/open viewport candidate; metadata completion only')
    p.add_argument('--protect-close',action='store_true',help='Protect and close the exact post-open terrain HOLD; retains failure and requires separate normal window-close verification')
    p.add_argument('--saved-request',action='append',default=[])
    p.add_argument('--name',default='reference_switch_recovery')
    a=p.parse_args()
    if a.protect_close and (a.terrain_alias or a.viewport):p.error('--protect-close cannot be combined with other recovery modes')
    result=run_protected_close(a.state,a.build,a.request,a.name) if a.protect_close else (run_terrain_alias(a.state,a.build,a.request,a.terrain_alias,a.name) if a.terrain_alias else (run_viewport(a.state,a.build,a.request,a.name,a.registration) if a.viewport else run(a.state,a.build,a.request,a.registration,a.saved_request,a.name)))
    print(json.dumps(result,ensure_ascii=False))
