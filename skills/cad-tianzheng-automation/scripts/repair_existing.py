"""One bounded repair of existing model annotations. Never write to the input document."""
import argparse
from collections import Counter
import copy
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import sys

SKILLS=Path(__file__).resolve().parents[2]
DIM=SKILLS/'cad-dimension-annotation/scripts'
GRID=DIM/'grid_runtime'
TREE=SKILLS/'cad-tree-group-annotation/scripts'
sys.path[:0]=[str(GRID),str(GRID/'deps'),str(DIM),str(TREE),str(SKILLS/'cad-check-review/scripts')]
from grid_host import load,write,sha,run_stage,Dependencies
from dimension_tick_contact import audit as tick_audit


def need(ok, reason):
    if not ok:raise ValueError(reason)


def verify_install():
    info=load(GRID/'repair-build.json')
    need(set(info['sources'])=={'GridNative.cs','ExistingRepair.cs'} and
         all(sha(GRID/p)==d for p,d in info['sources'].items()),'原生源与本机编译清单不符')
    dll=GRID/'GridNative.dll'
    need(sha(dll)==info['assembly'] and all(q in dll.read_bytes() for q in (b'CADREPAIRREAD',b'CADREPAIRWRITE')),'当前模块不含已核旧注返修入口')
    need(sha(Path(load(GRID/'host.json')['acad']).parent/'AcDbMgd.dll')==info['sdk'],'宿主组件不同，需本机适配验证')
    return info['assembly']


def selection(job):
    known={'drawing','sha256','references','tree_scene','ticks','tick_layers','labels','protect','sheets','barrier_layers','combine','road_roles','sides'}
    need(not set(job)-known,'未识别字段 '+str(sorted(set(job)-known)))
    scope={}
    for field in ['ticks','labels','protect','tick_layers','sheets','barrier_layers']:
        vals=job.get(field,[])
        need(isinstance(vals,list) and all(isinstance(x,str) and x.strip() and not set('\r\n\0').intersection(x) for x in vals),'范围字段有误 '+field)
        if field in ('ticks','labels','protect'):
            need(all(re.fullmatch('[a-fA-F0-9]+',x)for x in vals),'需要原生句柄')
            vals=[x.upper() for x in vals]
        need(len(vals)==len(set(vals)),'重复项 '+field)
        scope[field]=vals
    need(scope['ticks'] or scope['tick_layers'] or scope['labels'],'请指定角尺、角尺图层或乔木文字句柄')
    need(not(scope['ticks'] and scope['tick_layers']),'单件范围与全图层范围不能混用')
    need(not (set(scope['ticks']+scope['labels']) & set(scope['protect'])),'选中项与保护项冲突')
    need(scope['sheets'] and scope['sheets']==sorted(scope['sheets']) and all(s.isascii() for s in scope['sheets']),'请按出图顺序提供正式完整图号')
    scope['read_trees']=bool(scope['labels'])
    if scope['read_trees']:need(job.get('tree_scene') and scope['barrier_layers'],'需同版全组树心及障碍实边图层')
    scope['sides']=job.get('sides',{})
    scope['combine']=job.get('combine',[])
    scope['road_roles']=job.get('road_roles',{})
    need(isinstance(scope['sides'],dict) and set(scope['sides'])<=set(scope['labels']) and
        all(t in ('auto','left','right')for t in scope['sides'].values()),'横托方向须按该组文字读向指定')
    touched=set()
    for pair in scope['combine']:
        need(set(pair)=={'keep','remove','max_span','clearance'} and pair['keep'] in scope['labels'] and
             pair['remove'] not in scope['labels'] and pair['remove'] not in scope['protect'] and
             not touched.intersection((pair['keep'],pair['remove'])),'合注范围重复或与保护项冲突')
        touched.update((pair['keep'],pair['remove']))
    scope['retire']=[p['remove'] for p in scope['combine']]
    return scope


def by_handle(scan):
    rows={r['h']:r for r in scan['rows']}
    need(len(rows)==len(scan['rows']),'存在重复根')
    need(all(x['XrefStatus']==1 for x in scan['refs']),'存在未解析的外部参照')
    return rows


def read_tree(scene,raw,version):
    path=raw.parent/scene['path']
    need(sha(path)==scene['sha256'],'树组证据已变')
    data=load(path)
    need(data['drawing_sha256']==version and data.get('basis')=='saved_native_export','树心盘点与底稿不一致')
    return data


def plan_ticks(native,scope):
    layers={x.casefold()for x in scope['tick_layers']}
    selected={h:r for h,r in native.items() if 'angle' in r and
              (h in scope['ticks'] or r['Layer'].casefold() in layers)}
    need(set(scope['ticks'])<=set(selected),'指定角尺缺失或类型不符')
    need(layers<={r['Layer'].casefold()for r in selected.values()},'某个目标图层没有角尺')
    rows=[r for h,r in selected.items() if h not in scope['protect']]
    report=tick_audit(dict(rows=rows))
    return [dict(kind='tick',key=h) for h in report['open_handles']],report


def close(a,b):
    if isinstance(a,(int,float)) and isinstance(b,(int,float)):return abs(a-b)<1e-6
    if type(a)!=type(b):return False
    if isinstance(a,dict):return a.keys()==b.keys() and all(close(a[k],b[k]) for k in a)
    if isinstance(a,list):return len(a)==len(b) and all(close(v,w)for v,w in zip(a,b))
    return a==b


def coverage(note,points,views):
    hits=set()
    for v in views:
        if note['Layer'] in v['frozen'] or not close(v['direction'],[0,0,1]):continue
        s,c=math.sin(v['TwistAngle']),math.cos(v['TwistAngle'])
        def inside(p):
            x,y=p[0]-v['target'][0],p[1]-v['target'][1]
            return (abs(x*c-y*s-v['view'][0])*v['CustomScale']<v['Width']/2 and
                    abs(x*s+y*c-v['view'][1])*v['CustomScale']<v['Height']/2)
        if all(map(inside,points)):hits.add(v['h'])
    return hits



def moved_handles(marks):
    """Each planned change has a separate footprint. An unchanged knee is not a missing write."""
    expected=set()
    for m in marks:
        if m["kind"]=="tick":
            expected.add(m["key"])
        else:
            if not close(m["delta"],[0.,0.]) or not close(m["shelfEnd"],m["old"][-1]):
                expected.add(m["key"])
            if m.get("merged") or not close(m["textShift"],[0.,0.]):
                expected.add(m["text"])
            if m.get("merged"):expected.add(m["chain"])
    return expected

def check_text(old,new,m,knee):
    # Native digits can have different advances even at the same character count.
    dx,dy=m['textShift']
    advance=0.
    need(len(old)==len(new)>0,'正文片数变化')
    for u,v in zip(old,new):
        need(all(close(u[k],v[k]) for k in ('Height','Rotation')),'字高或方向变化')
        box=[q+p for q,p in zip(u['b'],[dx+advance,dy,dx+advance,dy])]
        if m.get('merged') and u['s'].strip().isdigit() and v['s'].strip().isdigit():
            diff=(v['b'][2]-v['b'][0])-(u['b'][2]-u['b'][0])
            if abs(diff)>1e-6:
                need(abs(math.remainder(v['Rotation'],2*math.pi))<1e-8,'非水平方向数量字宽变化需复核')
                box[2]+=diff
                advance+=diff
        else:need(u['s']==v['s'],'品名或单位变化')
        need(close(box,v['b']),'正文与横托没有整体移动')
    if all(abs(math.remainder(v['Rotation'],2*math.pi))<1e-8 for v in new):
        lo,hi=sorted([knee[0],m['shelfEnd'][0]])
        need(close(knee[1],m['shelfEnd'][1]) and all(lo<=v['b'][0]<v['b'][2]<=hi and
             v['b'][1]>knee[1] for v in new),'正文越过横托或侵线')


def verify(before,after,marks,scene,bind,initial,scope):
    orig=by_handle(before);final=by_handle(after)
    retired={m[f]for m in marks if m.get('merged')for f in ['retiredText','retiredLine','retiredChain']}
    need(set(orig)-retired==set(final) and close(before['views'],after['views']),'对象清单或原视口变化')
    changed={h for h in final if not close(orig[h],final[h])}
    expected=moved_handles(marks)
    need(changed==expected,'重开差量超出或遗漏 '+str(sorted(changed^expected)[:12]))
    need(not changed.intersection(scope['protect']),'保护对象受影响')
    result=dict(changed=sorted(changed),retired=sorted(retired),issues=[])
    for m in marks:
        a,b=orig[m['key']],final[m['key']]
        if m['kind']=='tick':
            aa,bb=a['angle'],b['angle']
            need(all(close(aa[k],bb[k]) for k in ('first','last','center','text','TextRotation','Measurement','content'))
                 and abs(math.dist(aa['arc'],aa['center'])-math.dist(bb['arc'],bb['center']))<1e-6 and a['Layer']==b['Layer'],'角尺测端、角值、弧半径或字位改变 '+m['key'])
        else:
            old,new=orig[m['text']],final[m['text']]
            dx,dy=m['textShift']
            need(all(close(old[k],new[k])for k in ('rx','Layer','height','scale','Visible'))and
                 len(old['tt'])==len(new['tt'])>0 and a['Layer']==b['Layer'],'乔木样式变化')
            if m.get('merged'):
                need(''.join(v['s'] for v in new['tt']).replace(' ','')==m['newName'].replace(' ',''),'合注后品名或株数不符')
                need(close([v['p'][:2]for v in final[m['chain']]['v']],m['merged']),'计数线未按真树心回读')
            check_text(old['tt'],new['tt'],m,b['v'][1]['p'][:2])
            expected_pts=[m['old'][0],[v+w for v,w in zip(m['old'][1],m['delta'])],m['shelfEnd']]
            need(close([v['p'][:2]for v in b['v']],expected_pts),'引线与作业不符')
    ticks=[m['key']for m in marks if m['kind']=='tick']
    if ticks:
        check=tick_audit(after,ticks)
        need(check['contacts']==len(ticks)and not check['missing'],'端划重开后未贴合')
        result['contact_count']=check['contacts'];result['endpoints']=2*check['contacts']
        result['max_gap']=max(r['maximum']for r in check['items'])
    if scene:
        from old_tree_repair import read_scene,validate_diff,scene_audit,rebind_groups
        actual,_=read_scene(rebind_groups(copy.deepcopy(scene),marks),final,bind)
        actual['drawing_sha256']=after['sha256']
        report=scene_audit(actual)
        validate_diff(initial,report,scope['labels'])
        for g in actual['groups']:
            if g['id'] in scope['labels']:
                pts=g['leader']+[v for poly in g['body']for v in poly]
                need(coverage(final[g['id']],pts,after['views']).intersection(g['views']),'原图位没有完整表达 '+g['id'])
        result.update(trees=report,scene=actual)
    return result



def code_key(trees):
    """Named dependencies, portable across working directories."""
    files=[Path(__file__),GRID/'GridNative.dll',GRID/'grid_host.py',GRID/'grid_references.py',
           DIM/'dimension_tick_contact.py',GRID/'GridNative.cs',GRID/'ExistingRepair.cs',GRID/'PlotHost.dll']
    if trees:files.extend([TREE/'old_tree_repair.py',TREE/'tree_count_links.py',TREE/'tree_turns.py',TREE/'preflight_tree_groups.py',
                          SKILLS/'cad-check-review/scripts/fit_source_edges.py',GRID/'policy.json'])
    return {f.name:sha(f) for f in files}


def evidence(result_path,drawing=None,origin=None):
    """Check a single immutable run, including the native write and a different reopen PID."""
    root=result_path.resolve(strict=True).parent
    result=load(result_path)
    need(result.get('entry')=='repair-existing' and result['status'] in
         ('REOPENED_FOR_REVIEW','CHECK_HOST_EXIT'),'未找到保存和重开证据')
    need(not origin or result['origin']==origin,'来源对话不符')
    required={'start.json','request.json','original/job.json','original/write.json','original/native.json',
              'reopen/native.json','original/started.json','reopen/started.json','original/host.json',
              'reopen/host.json','original/proof.json','reopen/proof.json','prints.json','recheck.json'}
    need(required<=result['files'].keys(),'回执缺件')
    for rel,fingerprint in result['files'].items():
        p=(root/rel).resolve(strict=True)
        need(p.is_relative_to(root) and sha(p)==fingerprint,'证据文件变化 '+rel)
    start=load(root/'start.json');trace=load(root/'original/write.json')
    req=load(root/'request.json');mode=selection(req)
    if mode["read_trees"]:
        need('source_scene.json' in result['files'] and 'saved_scene.json' in result['files'],'缺全树组证据')
    jobs=load(root/'original/job.json')
    need(req['sha256']==result['input']==start['input']==trace['input']==jobs['sha'] and
         result['module']==trace['module_sha256']==start['module'] and trace['status']=='SAVED'
         and trace['job_sha256']==result['files']['original/job.json'],'作业未与实写绑定')
    need(len(jobs['marks'])==len(trace['rows'])==result['writes']>0 and
         [(v['key'],v['kind']) for v in jobs['marks']]==[(v['key'],v['kind']) for v in trace['rows']],'实写对象不全')
    need(result['sha256']==trace['sha256']==sha(root/'original/saved.dwg')==sha(drawing or result['output']),'保存稿不符')
    pids=[];record=[]
    for folder,stamp in [('original',result['input']),('reopen',result['sha256'])]:
        pid=load(root/folder/'started.json')['pid'];pids.append(pid)
        host=load(root/folder/'host.json')['result']
        need(host['pid']==pid and host['exited'] and not host['timed_out'] and
             not host['private_cad_observed_foreground'],'宿主未正常收回')
        proof=load(root/folder/'proof.json')
        need(proof['sha256']==stamp==load(root/folder/'native.json')['sha256'] and
             [p['code'] for p in proof['pages']]==mode['sheets'],'图号或版本不符')
        for p in proof['pages']:
            pdf=Path(p['file']).resolve(strict=True)
            need(pdf.is_relative_to(root/folder),'出图目录与当前回执不符')
            record.append(dict(phase=folder,page=p['code'],path=str(pdf),sha256=sha(pdf)))
    need(trace['pid']==pids[0]!=pids[1] and record==load(root/'prints.json'),'实印或重开身份不符')
    need(result['status']!='REOPENED_FOR_REVIEW' or all(load(root/d/'host.json')['result']['exit_code']==0 for d in ('original','reopen')),'不能忽略宿主异常')
    return dict(route='prebuilt_repair',source_match=start.get('code')==code_key(mode['read_trees']) and result['module']==verify_install(),
                origin=result['origin'],entry=result['entry'],saved=True,drawing_sha256=result['sha256'],
                status=result['status'],reviewed=False,replay=False)


def replay(result_path):
    """Re-evaluate the old failure and saved outcome. Never writes a DWG or accepts a sheet."""
    fact=evidence(result_path)
    root=result_path.parent
    request=load(root/'request.json')
    scope=selection(request)
    original=load(root/'original/native.json');after=load(root/'reopen/native.json')
    marks=load(root/'original/job.json')['marks']
    before=by_handle(original)
    scene=None;binding=None;initial=None
    planned,old=plan_ticks(before,scope)
    if scope['read_trees']:
        from old_tree_repair import plan_trees
        scene=load(root/'source_scene.json')
        m,binding,initial,_=plan_trees(scene,before,scope)
        planned.extend(m)
    check=verify(original,after,marks,scene,binding,initial,scope)
    fact.update(replay=True,matched_plan=close(json.loads(json.dumps(planned)),marks),
                changed=check['changed'],endpoints=check.get('endpoints',0),
                remaining=check.get('trees',{}).get('issues',[]),
                broadened_scope=False,host_starts=0,visual_acceptance=False)
    return fact


def make_regression(job,result,cache,check):
    obs=cache.get('initial') or {}
    return dict(schema=1,source=job['sha256'],result=result['sha256'],route=result['entry'],
                before_issues=obs.get('issues',[]),after_issues=check.get('trees',{}).get('issues',[]),
                changed=check['changed'],protected=job.get('protect',[]),tick_contacts=check.get('contact_count'),
                status="candidate",promoted=False,independent_approval=None,
                replay="cad.py repair-existing --replay result.json")

def execute(jobfile,out):
    jobfile=jobfile.resolve(strict=True);request=load(jobfile)
    scope=selection(request);source=(jobfile.parent/request['drawing']).resolve(strict=True)
    need(source.suffix.lower()=='.dwg' and sha(source)==request['sha256'],'底稿或版本不同')
    scene=read_tree(request['tree_scene'],jobfile,request['sha256']) if scope['read_trees'] else None
    module=verify_install()
    refs=Dependencies(source,request['sha256'],jobfile.parent/request['references'] if request.get('references')else None)
    refs.confirm()
    out=out.resolve();out.mkdir(parents=True,exist_ok=False)
    write(out/'request.json',request)
    if scene:write(out/'source_scene.json',scene)
    intent={'code':code_key(bool(scene)),'job_sha256':sha(jobfile),'input':request['sha256'],'module':module,'runtime':sha(Path(__file__))}
    write(out/'start.json',intent)
    cache={}
    def make_plan(native,folder):
        rows=by_handle(native);marks,obs=plan_ticks(rows,scope)
        cache.update(before=native,marks=marks,bind=None,initial=None)
        if scope['tick_layers'] or scope['ticks']:write(out/'angle_before.json',obs)
        if scene:
            from old_tree_repair import plan_trees
            selected,bind,initial,predicted=plan_trees(scene,rows,scope)
            marks.extend(selected)
            cache.update(bind=bind,initial=initial)
            write(out/'trees_before.json',initial);write(out/'trees_plan.json',predicted)
            write(out/'bindings.json',bind)
        need(intent['job_sha256']==sha(jobfile) and code_key(bool(scene))==intent['code'],'任务或入口发生变化')
        return marks
    src=run_stage(source,out/'original','',plan=make_plan,plot=True,references=refs,existing=scope)
    if isinstance(src,dict):
        report=dict(status='NO_CHANGE',not_written=True,visual_acceptance=False,
                    uncertain_tips=load(out/'angle_before.json')['review_handles'] if (out/'angle_before.json').exists() else [])
    else:
        saved=load(out/'original/write.json')
        need(saved['module_sha256']==module and saved['job_sha256']==sha(out/'original/job.json'),'执行程序或参数不符')
        post=run_stage(src,out/'reopen','',plot=True,references=refs,existing=scope)
        first=load(out/'reopen/host.json')['result']
        retried=False
        if first['exit_code'] and first['exited'] and not first['timed_out']:
            # Preserve the first proof and re-open only the exact saved bytes. Never resubmit a write.
            failed=out/'first_exit'
            need(not failed.exists() and (out/'reopen').resolve().parent==out,'重开备份冲突')
            (out/'reopen').rename(failed)
            retried=True
            post=run_stage(src,out/'reopen','',plot=True,references=refs,existing=scope)
        check=verify(cache['before'],post,cache['marks'],scene,cache['bind'],cache['initial'],scope)
        if scene:write(out/'saved_scene.json',check.pop('scene'))
        write(out/'recheck.json',check)
        need(sha(source)==request['sha256'] and sha(src)==post['sha256'] and
             sha(jobfile)==intent['job_sha256'] and verify_install()==module and code_key(bool(scene))==intent['code'],'后验版本变化')
        hosts=[load(out/path/'host.json')['result'] for path in ['original','reopen']]
        need(len({x['pid'] for x in hosts})==2 and all(x['exited'] for x in hosts),'独立宿主退出证据不足')
        release=out/'result';release.mkdir()
        for key in refs.files:
            dst=release/key;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(out/'reopen'/key,dst)
            need(sha(dst)==refs.files[key],'附图引用变化')
        dest=release/(source.stem+'_repaired.dwg')
        need(not dest.exists(),'输出与参照重名')
        shutil.copyfile(src,dest);need(sha(dest)==post['sha256'],'交付副本不同')
        printset=[]
        for phase in ['original','reopen']:
            folder=out/phase
            proof=load(folder/'proof.json')
            for page in proof['pages']:
                pdf=Path(page['file']).resolve(strict=True)
                need(pdf.is_relative_to(folder)and pdf.stat().st_size>0,'缺本次实印')
                printset.append(dict(phase=phase,page=page['code'],sha256=sha(pdf),path=str(pdf)))
        write(out/'prints.json',printset)
        names=['start.json','request.json','original/job.json','original/native.json','original/host.json',
               'original/write.json','original/started.json','original/proof.json','reopen/native.json',
               'reopen/host.json','reopen/started.json','reopen/proof.json','prints.json','recheck.json']
        if retried:names+=['first_exit/host.json','first_exit/native.json','first_exit/proof.json']
        if scene:names+=['source_scene.json','saved_scene.json','trees_before.json','bindings.json']
        report=dict(status='CHECK_HOST_EXIT' if any(h['exit_code'] for h in hosts)else 'REOPENED_FOR_REVIEW',
             entry='repair-existing',first_reopen_exit=first['exit_code'],rechecked=retried,input=sha(source),output=str(dest),sha256=sha(dest),module=module,
             origin=__import__('os').getenv('CODEX_THREAD_ID'),writes=len(cache['marks']),endpoints=check.get('endpoints',0),
             outstanding_tree_issues=len(check.get('trees',{}).get('issues',[])),visual_acceptance=False,
             files={name:sha(out/name)for name in names})
        write(out/'regression.json',make_regression(request,report,cache,check))
        report['files']['regression.json']=sha(out/'regression.json')
    write(out/'result.json',report)
    return report


def main():
    p=argparse.ArgumentParser(description='已保存图的旧角尺端划和乔木组引线返修。只另存，重开复查并按指定图号出图。')
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--job',type=Path,help='目标与保护范围 JSON')
    mode.add_argument('--replay',type=Path,help='重放既有 result.json，不启动 CAD')
    p.add_argument('--out',type=Path,help='新目录，不复用旧结果')
    a=p.parse_args()
    try:
        if a.replay:
            need(not a.out,'重放不需要输出目录')
            result=replay(a.replay.resolve(strict=True))
            print(json.dumps(result,ensure_ascii=False))
            return 0 if result['matched_plan'] and result['source_match'] and result['status']=='REOPENED_FOR_REVIEW' else 2
        need(a.out,'请提供新目录 --out')
        r=execute(a.job,a.out)
        print(json.dumps({k:v for k,v in r.items()if k!='files'},ensure_ascii=False))
        return 3 if r['status']=='CHECK_HOST_EXIT' else 0
    except Exception as e:
        print(json.dumps(dict(status="REVIEW_REQUIRED",reason=str(e)[:560],out=str(a.out)),ensure_ascii=False))
        return 2

if __name__=="__main__":sys.exit(main())
