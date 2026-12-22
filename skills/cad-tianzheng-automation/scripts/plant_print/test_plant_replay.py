"""Replay actual failure and protection cases, without running a CAD host. Input is an evidence directory."""
from pathlib import Path
import sys,json,math
from collections import Counter
import numpy as np
from itertools import combinations
from run import load,sha,solve,check,audit_output
from verify_after import audit
from shapely.geometry import LineString
def pair_errors(state,cfg):
    rows={r['h']:r for r in state['rows']}
    hits=[];cnt=0
    for n in cfg['nodes']:
        strokes={}; own={}
        for g in n['groups']:
            if g['chain']:own[g['lead']]=g['chain']
            for h in (g['lead'],g['chain']):
                if h:strokes[h]=LineString([v['p'][:2]for v in rows[h]['v']])
        for a in n['areas']:
            h=a['label'];strokes[h]=LineString([rows[h]['gg'][i][:2]for i in [2,0,1]])
        for h,j in combinations(strokes,2):
            if own.get(h)==j or own.get(j)==h:continue
            z=strokes[h].intersection(strokes[j])
            if not z.is_empty:
                hits.append([n['name'],h,j]);cnt+=len(z.geoms)if hasattr(z,'geoms')else 1
    return hits,cnt
def replay(root):
    report={}
    for k in ('B','A'):
        cfg=load(root/(k+'完整实物.json')); folder=root/(k+'正式入口')
        before=load(folder/'write/native.json')
        after=load(folder/'reopen/native.json')
        result=audit_output(folder,cfg)
        check(result['status']!='FAIL','new audit failed')
        bad_cases={}
        for example in (('B02','B03','B04') if k=='B' else ('A01','A02')):
            errors=[s for n in audit(root/example,cfg).values()for s in n['errors']]
            bad_cases[example]=list(sorted(set(errors)))
            check(errors,'negative fixture accepted '+example)
        if k=='B':
            check(any('脱托'in s for s in bad_cases['B02']),'lost shelf regression')
            check(all(any('面积未同行'in s for s in bad_cases[z])for z in ('B03','B04')),'lost wrap regression')
        else:
            check(any('压铺装'in s for s in bad_cases['A02']),'lost paving regression')
            check(len(result['neck_review'])==1,'narrow pocket must be flagged')
        orig,n=pair_errors(before,cfg); now,num=pair_errors(after,cfg)
        check((len(orig),n)==((6,7) if k=='B' else (1,1)) and not now,'cross-group test')
        # The historical 3 mm references test grouping, not today's minimum height.
        # Historical outputs are still audited. Test the current solver against the specific updated native fixture.
        latest=root/'最新种植复核.json'
        current={}
        if latest.is_file():
            case=load(latest)[k]; path=root/case['directory']; cf=load(root/case['source'])
            before_live=load(path/'write/native.json')
            check(sha(path/'write/saved.dwg')==case['sha'],'revision mismatch')
            check(solve(before_live,cf)==load(path/'plans.json'),'new placement does not match printed revision')
            live=audit_output(path,cf)
            check(live['status']=='REVIEW_PRINTS' and not live['edge_issues'] and live['total']==case['total'],'new printed surfaces differ')
            check(sum(v['trees']for v in live['details'].values())==case['count'],'missing tree centres')
            check(live['neck_review']==case['preserve'],'crown exceptions drifted')
            current=dict(saved=case['sha'], source=case['source'], total=live['total'],
                         counts=dict(Counter(x['kind'] for row in live['details'].values() for x in row['labels'].values())),
                         occurrences=sum(p['count'] for p in live['prints']),sheets=len(live['prints']),
                         trees=sum(v['trees'] for v in live['details'].values()),
                         height_status=live['body_heights']['status'],low_labels=live['body_heights']['low_labels'],
                         visual_acceptance=False)
            # A replacement reference may have different sizes: compare observations
            # with saved evidence, never impose the historical size on future jobs.
            legacy=sum(v['height_mm']<live['body_heights']['minimum_mm']-1e-7
                       for row in live['details'].values() for v in row['labels'].values())
            check(current['low_labels']>=legacy,'lost small-type detection')
        else:
            check(solve(before,cfg)==load(folder/'plans.json'),'untuned placement differs from native drawing')
        seen=[v for o in result['details'].values()for v in o['labels'].values()]
        check(all(abs(i['height_mm']-3)<.01 and min(i['angle'],i.get('join',180))>=89.9999 for i in seen),'print height or corner')
        check(Counter(i['kind']for i in seen)==({'tree':41,'lawn':22,'dual':4} if k=='B' else {'tree':34,'lawn':18,'dual':5}),'plant count')
        try:solve(before,dict(cfg,sha256='0'*64))
        except ValueError:pass
        else:raise RuntimeError('accepted mismatched work')
        report[k]=dict(verified_reference=current,before_pairs=orig,crossings=n,after_pairs=now,after_crossings=num,sha=after['sha256'],fixtures=bad_cases,coverage=result['total'],pages=len(result['prints']),neck=result['neck_review'],host=result['host_issues'])
    return report
if __name__=='__main__':print(json.dumps(replay(Path(sys.argv[1])),ensure_ascii=False,indent=2))
