"""Prepare or settle an exact already-open switch failure; never replays Open or Save."""
import argparse,json,re,shutil
from pathlib import Path
from cad_runtime.storage import read,digest,atomic_new
from cad_runtime.common import check
from cad_runtime.document_switch import verify_recovered
from cad_runtime.machine import discover
ROOT=Path(__file__).resolve().parent

def prepare(dispatch,build,name,absent):
    check(bool(re.fullmatch(r'[A-Za-z0-9_-]{1,70}',name)), 'EXACT_RECOVERY_NAME')
    old=read(dispatch);req=read(old['request']);job=read(req['job_path']);folder=Path(old['session_dir'])
    failure=job['receipt']+'.open-failure.json';failed=read(failure);saved=read(job['receipt'])
    check(req['kind']=='switch' and digest(old['request'])==old['request_sha256'] and digest(req['job_path'])==req['job_sha256'], 'ORIGINAL_SWITCH_CHANGED')
    check(failed['status']=='NATIVE_SWITCH_FAILED' and failed['started'] is True and failed['replayed'] is False
          and absent in job['required_layers'] and 'EXPECTED_LAYER_MISSING:'+absent in failed['error'], 'EXACT_LAYER_ASSERTION_FAILURE')
    check(saved['status']=='CURRENT_SAVED_BEFORE_SWITCH' and digest(job['save_path'])==saved['sha256'], 'PROTECTED_SAVE_CHANGED')
    b=read(build);check(digest(b['dll'])==b['sha256'],'RECOVERY_BUILD_CHANGED')
    dll=Path(discover(ROOT, acad_exe=old["host"]["image"])['trusted_dll_dir'])/('HLSwitchFinish_'+b['sha256'][:12]+'.dll')
    if not dll.exists():shutil.copyfile(b['dll'],dll)
    check(digest(dll)==b['sha256'],'RECOVERY_DLL_CHANGED')
    m={**old,'document':job['next_path'],'dll':str(dll),'dll_sha256':b['sha256'],
       'entry':'HLCADDOCUMENTSWITCHFINALIZEV1','failure_sha256':digest(failure),'protection_sha256':saved['sha256'],
       'native_receipt':job['receipt']+'.open-recovered.native.json','absent_layer_assertions':[absent],
       'original_dispatch':str(Path(dispatch).resolve()),'original_dispatch_sha256':digest(dispatch),
       'dispatch_receipt':str(folder/(name+'.dispatch.receipt.json'))}
    manifest=folder/(name+'.dispatch.json');script=folder/(name+'.run.ps1')
    check(not manifest.exists() and not script.exists() and not Path(m['native_receipt']).exists(),'RECOVERY_ALREADY_PREPARED')
    atomic_new(manifest,m)
    quote=lambda s:"'"+str(s).replace("'","''")+"'"
    with script.open('x',encoding='utf-8-sig') as f:
        f.write("$ErrorActionPreference='Stop'\n& "+quote(ROOT/'invoke_bound_cad_module.ps1')+' -Manifest '+quote(manifest)+'\nif($LASTEXITCODE){exit $LASTEXITCODE}\n')
    return {'manifest':str(manifest),'script':str(script),'native_receipt':m['native_receipt']}

def settle(manifest):
    m=read(manifest);req=read(m['request']);job=read(req['job_path'])
    r=dict(status='SWITCH_LAYER_ASSERTION_RECOVERED',request=m['request'],request_sha256=m['request_sha256'])
    for key,path in [('manifest',str(Path(manifest).resolve())),('native_receipt',m['native_receipt']),
                     ('original_dispatch',m['original_dispatch']),('original_failure',job['receipt']+'.open-failure.json')]:
        r[key]=path;r[key+'_sha256']=digest(path)
    out=Path(job['receipt']+'.open-resolution.json')
    # Verify in-memory candidate before publishing the one immutable sidecar.
    verify_recovered(Path(m['request']),req,job,read(job['receipt']),r)
    if out.exists():check(read(out)==r,'RESOLUTION_CHANGED')
    else:atomic_new(out,r)
    return {'resolution':str(out),'state':'RECEIPTED','replayed':False}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
    q=sub.add_parser('prepare');q.add_argument('--dispatch',required=True);q.add_argument('--build',required=True);q.add_argument('--name',required=True);q.add_argument('--absent',required=True)
    q=sub.add_parser('settle');q.add_argument('--manifest',required=True);a=p.parse_args()
    print(json.dumps(prepare(a.dispatch,a.build,a.name,a.absent) if a.action=='prepare' else settle(a.manifest),ensure_ascii=False))
