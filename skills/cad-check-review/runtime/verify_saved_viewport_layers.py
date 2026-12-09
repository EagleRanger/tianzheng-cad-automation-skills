"""Verify an existing native layer candidate; no CAD write, activation, or visual acceptance."""
import argparse,json
from pathlib import Path
from cad_runtime.common import check
from cad_runtime.storage import read,digest,atomic_new

def verify_fields(job,d):
    check(d['status']=='SAVED_LAYERS_READ_ONLY' and d['dwg_written'] is False and d['production_modified'] is False,'NATIVE_READ_ONLY_REQUIRED')
    before,after=d['before'],d['after']
    check(before['model']==after['model'],'MODEL_CHANGED')
    check(before['system_viewports']==after['system_viewports'],'LAYOUT_VIEWPORT_IDENTITIES_CHANGED')
    systems={x['first'] for x in before['system_viewports'] if x['first']}
    def rows(values):
        parsed={}
        for row in values:
            layout,handle,kind,layer,data=row.split('|',4)
            check(handle not in parsed,'PAPER_HANDLE_DUPLICATE')
            v=json.loads(data)
            if handle in systems:
                check(kind=='AcDbViewport','SYSTEM_VIEWPORT_TYPE')
                # These are the layout editor's own display geometry, not a plotted floating viewport.
                for key in ('center','width','height','camera'):v.pop(key,None)
            parsed[handle]=(layout,kind,layer,v)
        return parsed
    check(rows(before['paper'])==rows(after['paper']),'PAPER_OBJECT_OR_FLOATING_VIEW_CHANGED')
    old={x['handle']:x for x in before['views']};new={x['handle']:x for x in after['views']};sources={x['handle']:x for x in d['source']}
    check(set(old)==set(new)=={p['target']['handle'] for p in job['pairs']},'TARGET_VIEWS_CHANGED')
    check(not (systems & set(new)),'SYSTEM_VIEWPORT_NOT_A_LAYER_TARGET')
    for pair in job['pairs']:
        a,b=old[pair['target']['handle']],new[pair['target']['handle']]
        check({k:v for k,v in a.items() if k not in ('frozen','layers')}=={k:v for k,v in b.items() if k not in ('frozen','layers')},'TARGET_CAMERA_CHANGED')
        source={x['layer']:x for x in sources[pair['source']['handle']]['layers']}
        old_layers={x['layer']:x for x in a['layers']};new_layers={x['layer']:x for x in b['layers']}
        check(set(old_layers)==set(new_layers)=={p['target'] for p in job['layer_pairs']},'LAYER_SET_CHANGED')
        frozen=set(a['frozen'])
        for p in job['layer_pairs']:
            check(p['target'] not in job['protected_layers'],'PROTECTED_LAYER_SELECTED')
            src=source[p['source']];expected=dict(old_layers[p['target']])
            color=str(p['color']) if p.get('color') is not None else src['color']
            expected.update(color=color,color_override=color is not None,
                            weight=src['weight'],weight_override=src['weight'] is not None,
                            transparency=src['transparency'],transparency_override=src['transparency'] is not None)
            check(src['linetype'] is None and src['plotstyle'] is None,'NAMED_OVERRIDE_NEEDS_NATIVE_MAPPING_PROOF')
            expected.update(linetype=None,linetype_override=False)
            check(expected==new_layers[p['target']],'LAYER_OVERRIDE_DIFFERS:'+p['target'])
            if p.get('frozen',src['frozen']):frozen.add(p['target'])
            else:frozen.discard(p['target'])
        check(frozen==set(b['frozen']),'FROZEN_LAYER_DIFFERS')
    return {'model_unchanged':True,'all_paper_objects_and_floating_views_unchanged':True,
            'system_viewport_handles':sorted(systems),'target_view_count':len(new),
            'mapped_layer_count_per_view':len(job['layer_pairs']),'requested_overrides_match':True}

def verify(job_path,diagnostic,report):
    job=read(job_path);d=read(diagnostic)
    check(digest(job['input'])==job['input_sha256']==d['input_sha256'] and digest(job['source'])==job['source_sha256']==d['source_sha256'] and digest(job['output'])==d['candidate_sha256'],'FILES_CHANGED')
    checks=verify_fields(job,d)
    r=dict(status='SAVED_LAYER_CANDIDATE_TECHNICALLY_VERIFIED',candidate=job['output'],candidate_sha256=d['candidate_sha256'],job=str(job_path),job_sha256=digest(job_path),diagnostic=str(diagnostic),diagnostic_sha256=digest(diagnostic),checks=checks,activated=False,dwg_written=False,visual_verified=False)
    atomic_new(report,r);return r

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--job',required=True);p.add_argument('--diagnostic',required=True);p.add_argument('--report',required=True);a=p.parse_args();print(json.dumps(verify(a.job,a.diagnostic,a.report),ensure_ascii=False))
