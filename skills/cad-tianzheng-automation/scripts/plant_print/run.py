"""Recompute an entire planting sheet family on a separate copy, re-open and plot."""
from pathlib import Path
import sys, json, hashlib, math, shutil, os, time
HERE=Path(__file__).resolve().parent
skills=HERE.parents[2]
if not (skills/'cad-dimension-annotation/scripts/grid_runtime/grid_host.py').exists():skills=Path.home()/'.codex/skills'
grid=skills/'cad-dimension-annotation/scripts/grid_runtime'
tree=skills/'cad-tree-group-annotation/scripts'
sys.path[:0]=[str(grid),str(grid/'deps'),str(tree),str(skills/'cad-check-review/scripts'),str(HERE)]
import grid_host as host
from plant_vector import solve,check
from verify_after import complete
import plant_materials as materials
from grid_host import load,write,sha
def audit_output(root,cfg):
    proof=complete(root,cfg)
    raw=load(root/'reopen/native.json')
    if cfg.get('paving') and raw.get('paving') is not None:
        paving=materials.print_evidence(cfg,raw,load(root/'reopen/proof.json'),root/'reopen/proof_pdf')
        proof['paving']=paving
        if paving['missing']:
            proof['status']='FAIL'
            proof['errors']['paving']=paving['missing']
    elif cfg.get('paving'):
        # Archived reports measure annotation positions, not material visibility.
        proof['paving']=dict(status='UNVERIFIED_LEGACY',reason='missing native hatch evidence')
    else:
        proof['paving']=dict(status='NO_REGISTERED_PAVING')
    host_issues=[]
    for step in ('write','reopen'):
        meta=load(root/step/'host.json')
        run=meta['result']
        if run['exit_code'] or not run['exited'] or run['timed_out'] or run['private_cad_observed_foreground']:
            host_issues.append(dict(stage=step,result=run))
    proof['host_issues']=host_issues
    if host_issues and proof['status']=='REVIEW_PRINTS':proof['status']='REVIEW_HOST_AND_PRINTS'
    proof['neck_review']=[g['id'] for n in load(root/'plans.json') for g in n['items'] if g.get('pinch')]
    height=proof['body_heights']
    if height['status']!='HEIGHT_ONLY_OK':
        print('CHECK_BODY_HEIGHT',height['low_labels'],len(height['issues']),'viewport-text --job',file=sys.stderr)
        proof['height_followup']='按本次母样及实际视口核正文，先做字高试排，再核邻注、端点及全幅。'
    proof['visual_acceptance']=False
    return proof
def planned_body_heights(native, cfg):
    """Screen bound objects against each node's viewport scales before writing.
    These are sizes at the possible scales, not proof of visibility on a sheet.
    """
    views={x['h']:x for x in native['views']}
    labels={}
    plans=[]
    for node in cfg['nodes']:
        name=node['name']
        owners={g['text']:dict(kind='tree') for g in node['groups']}
        owners.update({a['label']:dict(kind='lawn') for a in node['areas']})
        labels[name]=dict(labels=owners)
        unique={}
        for handle in node['views']:
            unique.setdefault(views[handle]['CustomScale'],handle)
        plans.extend(dict(node=name,view=v,code=None,locations=list(owners)) for v in unique.values())
    from verify_after import read_plant_heights
    result=read_plant_heights(native,plans,labels)
    result['basis']='source body at each distinct listed viewport scale before placement, A3 at 1:1'
    result['requires_reopen']=True
    return result

def reprint(cfgfile,prior,root):
    """A failed post-plot exit never requires regenerating a successfully saved model."""
    cfg=load(cfgfile);record=load(prior/'result.json')
    check(not root.exists() and cfg['sha256']==sha(cfg['drawing'])==record['source'],'changed input or existing destination')
    check(record['files'].get(str(cfgfile.resolve()))==sha(cfgfile),'wrong job')
    src=prior/'write/saved.dwg';key=sha(src)
    first=load(prior/'write/write.json')
    check(key==first['sha256']==record['saved'],'saved drawing does not match write receipt')
    host.ROOT=HERE/'native'
    check(sha(host.ROOT/'GridNative.dll')==load(host.ROOT/'build.json')['sha']==first['module_sha256'],'writer version changed')
    scope=load(prior/'reopen/existing.json')
    check(scope.pop('sha')==key and scope['sheets']==cfg['sheets'],'view scope changed')
    expected=[g['text'] for n in cfg['nodes']for g in n['groups']]+[a['label']for n in cfg['nodes']for a in n['areas']]
    check(scope['labels']==expected,'object scope changed')
    refs=prior/'refs.json'
    check(load(refs)==dict(load(Path(cfg['references'])),source_sha256=key),'references changed')
    root.mkdir(parents=True)
    # Preserve the original write and its identity. Only repeat the read/print stage.
    (root/'write').mkdir()
    for name in ('host.json','write.json','native.json','saved.dwg'):
        shutil.copyfile(prior/'write'/name,root/'write'/name)
    for name in ('refs.json','plans.json','start.json'):
        shutil.copyfile(prior/name,root/name)
    data=host.run_stage(src,root/'reopen','种植',existing=scope,plot=True,references=host.Dependencies(src,key,refs))
    check(sha(src)==key==data['sha256'],'reprint source changed')
    old=load(prior/'reopen/native.json')
    check(all(old[k]==data[k] for k in ('sha256','rows','views')),'different reopened geometry')
    proof=audit_output(root,cfg)
    proof['prior_reopen_host']=load(prior/'reopen/host.json')['result']
    write(root/'独立复核.json',proof)
    write(root/'result.json',dict(record,prior=str(prior.resolve()),new_write=False,
           plots=load(root/'reopen/proof.json')['pages'],review=proof['status'],
           body_height_status=proof['body_heights']['status'],visual_review=False))
    check(proof['status']!='FAIL' and not proof['host_issues'],'inspect reprint status')
    print('REPRINT_SAME_SAVED_DRAWING',key,len(proof['prints']))

def run(cfgfile,root,base,read_only=False,*,from_resize=False):
    cfg=load(cfgfile);src=Path(cfg['drawing']);refs=Path(cfg['references']);root=Path(root)
    check(sha(src)==cfg['sha256'],'new revision')
    check('paving'in cfg and 'layers'in cfg and cfg.get('grass') and cfg.get('sheets'),'incomplete drawing basis')
    check(set(cfg)<=set('drawing sha256 references sheets nodes grass layers paving'.split()),'Unexpected placement overrides')
    for node in cfg['nodes']:
        check(set(node)==set('name views trees groups areas'.split()),'Supply only the verified inventory and viewport bindings')
        check(all(set(g)==set('text lead chain trees'.split()) for g in node['groups']),'Unexpected tree overrides')
        check(all(set(a)==set('label rings area plant'.split()) for a in node['areas']),'Unexpected area overrides')
    check(not root.exists(),'Use a new copy directory')
    root.mkdir(parents=True)
    host.ROOT=HERE/'native'
    check(sha(host.ROOT/'GridNative.dll')==load(host.ROOT/'build.json')['sha'],'native module changed')
    labels=[g['text'] for node in cfg['nodes'] for g in node['groups']]+[a['label'] for node in cfg['nodes'] for a in node['areas']]
    check(len(set(labels))==len(labels),'duplicate label')
    scope=dict(read_trees=True,sheets=cfg['sheets'],ticks=[],tick_layers=[],labels=labels,protect=[],retire=[],**materials.scope(cfg))
    pths=[HERE/'plant_materials.py',skills/'cad-check-review/scripts/viewport_materials.py',
          skills/'cad-check-review/scripts/viewport-materials.json',HERE/'plant_height.py',HERE.parent/'river_notes/viewport_text.py',HERE/'plant_vector.py',HERE/'tree_proximity.py',HERE/'run.py',HERE/'verify_after.py',host.ROOT/'GridNative.dll',grid/'grid_host.py',tree/'planting_inline.py',tree/'tree_turns.py',tree/'visible_groundcover.py',cfgfile,refs]
    state=dict(source=cfg['sha256'],files={str(p):sha(p) for p in pths},count=len(labels))
    write(root/'start.json',state)
    def marks(info,folder):
        required={group[h] for n in cfg['nodes'] for group in n['groups'] for h in ['text','lead','chain']if group[h]}
        required.update(a['label'] for node in cfg['nodes']for a in node['areas'])
        R={v['h']:v for v in info['rows']}
        check(required<=set(R),'Missing source objects')
        layers={R[k]['Layer']for k in required}
        received={k for k,v in R.items() if v['Layer'] in layers and ('v'in v or v.get('rx') in ('TDbText','TDbSymbMultiLeader'))}
        check(required==received,'Incomplete layer scope: '+str(sorted(received-required)))
        body=planned_body_heights(info,cfg)
        write(root/'body-height-before.json',body)
        if body['status']!='HEIGHT_ONLY_OK':
            print('CHECK_BODY_HEIGHT_BEFORE_LAYOUT',body['low_labels'],'body-height-before.json',file=sys.stderr)
            if not read_only:
                check(body['low_labels'] and not from_resize,'verify selected body sizes before any new write')
                return []
        if not read_only or info.get('paving') is not None:
            write(root/'display-changes.json',materials.display_changes(cfg,info))
        plan=solve(info,cfg)
        write(root/'plans.json',plan)
        changes=[ob['mark'] for n in plan for ob in n['items']]
        check(not any(n['missing']for n in plan),str([n['missing']for n in plan]))
        removed={old['text'] for item in changes for old in item.get('sourceGroups',[])[1:]}
        written={x.get('text',x['key']) for x in changes}
        check(set(labels)==written|removed and written.isdisjoint(removed),'incomplete coverage')
        return changes
    if read_only:
        marks(load(base/'native.json'),root)
        return
    dst=host.run_stage(src,root/'write','种植',existing=scope,references=host.Dependencies(src,sha(src),refs),plan=marks)
    if isinstance(dst,dict):
        # No writer was called. The original private scan identified an
        # undersized, coherent source. Stage sizing separately before solving.
        first=load(root/'write/host.json')
        check(first.get('no_change') and first['result']['exited'] and not first['result']['exit_code']
              and not first['result']['private_cad_observed_foreground'],'unverified scan host')
        check(not from_resize and load(root/'body-height-before.json')['low_labels']>0,'no automatic target')
        from plant_height import prepare
        sized=root/'height'
        prepare(cfgfile,sized,root/'write',True,host)
        adjusted=sized/'resized.json'
        sub=root/'layout'
        run(adjusted,sub,None,False,from_resize=True)
        document=load(sub/'result.json')
        check(sha(src)==cfg['sha256'] and document['source']==load(adjusted)['sha256'],'height chain changed')
        check(document['body_height_status']=='HEIGHT_ONLY_OK','new layout still has undersized or unverified labels')
        write(root/'result.json',dict(document,source=cfg['sha256'],resized_source=document['source'],
                                     layout_stage='layout',height_job_sha=sha(adjusted)))
        print('SIZED_AND_RELAID',str(sub.resolve()))
        return
    check(sha(src)==cfg['sha256'],'original changed')
    actual=load(dst.parent/'write.json')
    check(actual['module_sha256']==state['files'][str(host.ROOT/'GridNative.dll')],'unexpected module')
    write(root/'refs.json',dict(load(refs),source_sha256=sha(dst)))
    data=host.run_stage(dst,root/'reopen','种植',existing=scope,plot=True,references=host.Dependencies(dst,sha(dst),root/'refs.json'))
    check(sha(dst)==data['sha256']==actual['sha256'],'output changed')
    state.update(saved=sha(dst),file=str(dst),plots=load(root/'reopen/proof.json')['pages'],visual_review=False)
    proof=audit_output(root,cfg)
    write(root/'独立复核.json',proof)
    if proof.get('edge_issues'):print('CHECK_SHEET_EDGE',proof['edge_issues'])
    state['review']=proof['status']
    state['body_height_status']=proof['body_heights']['status']
    state['paving']=proof['paving']
    write(root/'result.json',state)
    check(proof['status']!='FAIL','Inspect printed evidence. Do not release.')
    if proof['host_issues']:print('CHECK_HOST_EXIT',proof['host_issues'])
    if proof['neck_review']:print('REVIEW_CROWN',proof['neck_review'])
    print('REOPENED_AND_PLOTTED',len(state['plots']),state['saved'])
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',type=Path);p.add_argument('--out',required=True,type=Path);p.add_argument('--plan-from',type=Path);p.add_argument('--audit',type=Path,help='Read a previous run without starting CAD')
    p.add_argument('--prepare-height-from',type=Path,help='Using the same-version native source, resize only the bound planting text in a private copy before layout')
    p.add_argument('--compact-height',action='store_true',help='Use 3.5 mm for a dense sheet, otherwise 4 mm')
    p.add_argument('--reprint-from',type=Path,help='Repeat just the print of a saved revision after host failure')
    p.add_argument('--restore-paving',type=Path,help='Restore registered hatches on the already annotated planting copy only')
    a=p.parse_args()
    if a.restore_paving:
        if a.plan_from or a.prepare_height_from or a.reprint_from or a.compact_height:p.error('separate display-only operation')
        if a.out.exists():p.error('use a fresh output directory')
        previous=a.restore_paving.resolve()
        if not a.audit:materials.restore(a.job,previous,a.out.resolve(),host)
        result=materials.verify_restore(a.job,previous,(a.audit or a.out).resolve(),host)
        a.out.mkdir(exist_ok=True,parents=True)
        write(a.out/'paving-review.json',result)
        print(result['status'],len(result['changes']),result['paving']['visible_occurrences'],result['saved'])
        raise SystemExit(0)
    if a.reprint_from:
        if a.plan_from or a.audit or a.prepare_height_from or a.compact_height:p.error('separate reprint step')
        reprint(a.job,a.reprint_from,a.out)
        raise SystemExit(0)
    if a.prepare_height_from:
        if a.audit or a.plan_from:p.error('separate sizing and layout stages')
        from plant_height import prepare
        prepare(a.job,a.out.resolve(),a.prepare_height_from,a.compact_height,host)
        raise SystemExit(0)
    if a.compact_height:p.error('compact height only applies to --prepare-height-from')
    if a.audit:
        if a.plan_from or a.out.exists():p.error('audit requires a new directory and no plan input')
        cfg=load(a.job)
        check(sha(a.job)==load(a.audit/'start.json')['files'][str(a.job.resolve())],'different job')
        observed=a.audit
        if (observed/'result.json').exists() and load(observed/'result.json').get('layout_stage')=='layout':
            doc=load(observed/'result.json')
            adjusted=observed/'height/resized.json'
            check(doc['source']==cfg['sha256']==sha(cfg['drawing']) and sha(adjusted)==doc['height_job_sha'],'incorrect source chain')
            revised=load(adjusted)
            check(revised['sha256']==doc['resized_source'] and revised['nodes']==cfg['nodes'],'changed planting scope')
            cfg=revised
            observed=observed/'layout'
            check(doc['saved']==sha(observed/'write/saved.dwg'),'different saved copy')
        r=audit_output(observed,cfg);a.out.mkdir(parents=True)
        write(a.out/'recheck.json',r)
        print(r['status'],r['neck_review'],r['host_issues'],r.get('edge_issues',[]))
        if r['status']=='FAIL':sys.exit(2)
    else:run(a.job,a.out,a.plan_from,bool(a.plan_from))
