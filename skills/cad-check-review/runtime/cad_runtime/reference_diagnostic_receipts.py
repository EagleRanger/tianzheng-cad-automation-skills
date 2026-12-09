"""Recognize exact native reference diagnostics; never dispatch or alter DWGs."""
from pathlib import Path
from .storage import read,digest,same,atomic_new
from .common import check

def verify(request,job,r,kind):
    check(r['operation']==kind and same(r['request'],request) and digest(request)==r['request_sha256'],'XREF_RECEIPT_REQUEST')
    req=read(request)
    check(req['job_sha256']==digest(req['job_path'])==r['job_sha256'],'XREF_RECEIPT_JOB')
    for k in ('manifest','native_receipt'):
        check(digest(r[k])==r[k+'_sha256'],'XREF_RECEIPT_EVIDENCE')
    m=read(r['manifest']);native=read(r['native_receipt'])
    check(same(m['request'],request) and m['request_sha256']==r['request_sha256'] and digest(m['dll'])==m['dll_sha256'] and m['host']['pid']==native['pid'],'XREF_RECEIPT_NATIVE_BINDING')
    check(digest(job['input'])==job['input_sha256'],'XREF_INPUT_CHANGED')
    check(kind=='reference_layer_diag' and req['kind']=='reference_read' and m['entry']=='HLCADREFLAYERDIAGV1' and native['status']=='NATIVE_REFERENCES_READ' and native['read_only'] is True and native['dwg_written'] is False and same(native['source'],job['input']) and native['source_sha256']==job['input_sha256'],'XREF_DIAGNOSTIC_INVALID')
    return native

def settle(manifest,native_receipt,kind):
    m=read(manifest);req=read(m['request']);job=read(req['job_path'])
    r=dict(operation=kind,request=m['request'],request_sha256=digest(m['request']),job_sha256=req['job_sha256'],manifest=str(manifest),manifest_sha256=digest(manifest),native_receipt=str(native_receipt),native_receipt_sha256=digest(native_receipt))
    verify(m['request'],job,r,kind)
    out=Path(job['receipt']+'.interface-resolution.json')
    if out.exists():check(read(out)==r,'RESOLUTION_EXISTS')
    else:atomic_new(out,r)
    return str(out)
