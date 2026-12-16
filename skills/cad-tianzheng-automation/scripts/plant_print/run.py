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
from grid_host import load,write,sha
def audit_output(root,cfg):
    proof=complete(root,cfg)
    host_issues=[]
    for step in ('write','reopen'):
        meta=load(root/step/'host.json')
        run=meta['result']
        if run['exit_code'] or not run['exited'] or run['timed_out'] or run['private_cad_observed_foreground']:
            host_issues.append(dict(stage=step,result=run))
    proof['host_issues']=host_issues
    if host_issues and proof['status']=='REVIEW_PRINTS':proof['status']='REVIEW_HOST_AND_PRINTS'
    proof['neck_review']=[g['id'] for n in load(root/'plans.json') for g in n['items'] if g.get('pinch')]
    proof['visual_acceptance']=False
    return proof
def run(cfgfile,root,base,read_only=False):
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
    scope=dict(read_trees=True,sheets=cfg['sheets'],ticks=[],tick_layers=[],labels=labels,protect=[],retire=[])
    pths=[HERE/'plant_vector.py',HERE/'tree_proximity.py',HERE/'run.py',HERE/'verify_after.py',host.ROOT/'GridNative.dll',grid/'grid_host.py',tree/'planting_inline.py',tree/'tree_turns.py',tree/'visible_groundcover.py',cfgfile,refs]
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
    write(root/'result.json',state)
    check(proof['status']!='FAIL','Inspect printed evidence. Do not release.')
    if proof['host_issues']:print('CHECK_HOST_EXIT',proof['host_issues'])
    if proof['neck_review']:print('REVIEW_CROWN',proof['neck_review'])
    print('REOPENED_AND_PLOTTED',len(state['plots']),state['saved'])
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',type=Path);p.add_argument('--out',required=True,type=Path);p.add_argument('--plan-from',type=Path);p.add_argument('--audit',type=Path,help='Read a previous run without starting CAD')
    a=p.parse_args()
    if a.audit:
        if a.plan_from or a.out.exists():p.error('audit requires a new directory and no plan input')
        cfg=load(a.job)
        check(sha(a.job)==load(a.audit/'start.json')['files'][str(a.job.resolve())],'different job')
        r=audit_output(a.audit,cfg);a.out.mkdir(parents=True)
        write(a.out/'recheck.json',r)
        print(r['status'],r['neck_review'],r['host_issues'],r.get('edge_issues',[]))
        if r['status']=='FAIL':sys.exit(2)
    else:run(a.job,a.out,a.plan_from,bool(a.plan_from))
