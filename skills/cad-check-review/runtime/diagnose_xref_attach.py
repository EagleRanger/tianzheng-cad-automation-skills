"""Dispatch exact failed-attach pair readback; never repeat the attach or clear HOLD."""
import argparse,json,subprocess
from pathlib import Path
from cad_runtime.storage import read,digest,atomic_new
from cad_runtime.common import check
from cad_runtime.host import process_identity
from cad_runtime.bound_edits import require_entry
from cad_runtime.machine import discover
ROOT=Path(__file__).resolve().parent
def prepare(dispatch,build,name,diagnostic=None):
 import re
 check(bool(re.fullmatch(r'[A-Za-z0-9_-]{1,70}',name)),'EXACT_DIAGNOSTIC_NAME')
 old=read(dispatch);folder=Path(old['session_dir']);q=read(old['request']);job=read(q['job_path']);failure=read(job['receipt'])
 check(q['kind'] in ('xref_attach','xref_instantiate') and digest(old['request'])==old['request_sha256'] and digest(q['job_path'])==q['job_sha256'],'ORIGINAL_REQUEST_CHANGED')
 check(failure.get('stage')=='live_readback' and failure.get('status')=='BOUND_MODULE_FAILED' and 'LOCAL_ROOTS_OR_LAYOUTS_CHANGED' in failure.get('error',''),'EXACT_ATTACH_FAILURE_REQUIRED')
 check(process_identity(old['host']['pid'])==old['host'],'HOST_IDENTITY_CHANGED')
 b=read(build);check(digest(b['dll'])==b['sha256'],'BUILD_CHANGED');entry='HLCADXREFATTACHRECOVERV1' if diagnostic else 'HLCADXREFATTACHDIAGV1';require_entry(b['dll'],entry)
 dll=Path(discover(ROOT, acad_exe=old["host"]["image"])['trusted_dll_dir'])/('HLXrefDiag_'+b['sha256'][:12]+'.dll')
 if not dll.exists():
  with dll.open('xb') as f:f.write(Path(b['dll']).read_bytes())
 check(digest(dll)==b['sha256'],'TRUSTED_DLL_CHANGED')
 manifest=folder/(name+'.dispatch.json');receipt=folder/(name+'.receipt.json')
 check(not manifest.exists() and not receipt.exists(),'ALREADY_PREPARED_NO_RETRY')
 m={**old,'dll':str(dll),'dll_sha256':b['sha256'],'entry':entry,'receipt':str(receipt),'failure_sha256':digest(job['receipt']),'snapshot_sha256':digest(job['output']+'.before.dwg'),'emergency_sha256':digest(failure['emergency']),'dispatch_receipt':str(folder/(name+'.dispatch.receipt.json'))}
 if diagnostic:
  proof=read(diagnostic)
  check(proof.get('status')=='ATTACH_FAILURE_PAIR_READ_ONLY' and proof.get('before_state')==proof.get('after_state'),'PERSISTED_PAIR_NOT_EQUAL')
  check(not Path(job['output']).exists(),'OUTPUT_EXISTS_NO_REPLAY')
  m.update(diagnostic=str(Path(diagnostic).resolve()),diagnostic_sha256=digest(diagnostic))
 atomic_new(manifest,m)
 quote=lambda s:"'"+str(s).replace("'","''")+"'"
 script=folder/(name+'.ps1')
 with script.open('x',encoding='utf-8-sig') as f:f.write("$ErrorActionPreference='Stop'\n& "+quote(ROOT/'invoke_bound_cad_module.ps1')+' -Manifest '+quote(manifest)+'\nif($LASTEXITCODE){exit $LASTEXITCODE}\n')
 return {'manifest':str(manifest),'script':str(script),'receipt':str(receipt),'dispatch_receipt':m['dispatch_receipt']}
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--dispatch',required=True);p.add_argument('--build',required=True);p.add_argument('--name',default='xref_attach_diagnostic');p.add_argument('--diagnostic');args=p.parse_args();print(json.dumps(prepare(args.dispatch,args.build,args.name,args.diagnostic),ensure_ascii=False))
