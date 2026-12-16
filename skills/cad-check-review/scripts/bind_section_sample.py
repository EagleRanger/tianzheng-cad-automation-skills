"""Bind a historical section's derived dimensions to reopened native geometry."""
import argparse,hashlib,json,math
from pathlib import Path


def sha(f):
    with Path(f).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def bind(packet,original):
    base=Path(packet).resolve().parent
    evidence=json.loads(Path(packet).read_bytes())
    reopened=json.loads(Path(original).read_bytes())
    def close(a,b):return math.dist(a[:2],b[:2])<1e-5
    sources=evidence["sources"]
    if (not all(sha(s['path'])==s['sha256'] for s in sources.values()) or
            sources['native']['sha256']!=reopened['source'] or
            evidence["paper"]["viewport"]!=reopened["view"]["h"] or not reopened["view"]["On"] or
            abs(evidence["paper"]["paperMmPerPresentationDrawingUnit"]-reopened["view"]["CustomScale"])>1e-7):
        raise ValueError("母样来源或实际视口不一致")
    if not all(sha(base/name)==sig for name,sig in evidence["products"].items()):
        raise ValueError("提取样件发生变化，须从同版重新验证")
    roots=[o for o in reopened["items"] if o['Visible'] and not o['error']]
    matched=[]
    for dim in evidence['dimensions']:
        start,end=dim["measureEnds"]
        hits=[]
        for obj in roots:
            if obj["rx"]!="TDbDimension2":continue
            for i,p in enumerate(obj["parts"]):
                if p["rx"]!="AcDbAlignedDimension":continue
                if any(close(p["first"],a) and close(p["last"],b) for a,b in [(start,end),(end,start)]):
                    hits.append((obj,i,p))
        if len(hits)!=1:raise ValueError("量端无法唯一回到原生对象 "+dim["handle"])
        obj,i,p=hits[0]
        if p['text']!=dim['override'] or abs(p['height']-dim['derivedPaperTextHeight'])>1e-5:
            raise ValueError("派生尺寸的覆盖文字或高度不符")
        matched.append(dict(t3=dim['handle'],root=obj['h'],index=i,style=obj['dimStyle'],rx=obj['rx'],
                            actual=p['measurement'],display=dim["display"],override=p["text"],copy_value=False))
    total,*parts=matched
    if not parts or abs(sum(d["actual"]for d in parts)-total["actual"])>.01:
        raise ValueError("分尺总长未闭合")
    x=evidence['leader']
    leaders=[d for d in roots if d['rx']=='TDbSymbMultiLeader' and len(d['grips'])>=3
             and close(d['grips'][0],x['elbow']) and close(d['grips'][1],x['support'][1])]
    if len(leaders)!=1:raise ValueError("原生引出的折点与承托端未唯一匹配")
    leader=leaders[0];trial=evidence['trial']
    segments=[d for d in trial['dimensions']if d['role']=='segments']
    overall=next(d for d in trial['dimensions']if d['role']=='total')
    if (sum(d['expectedMm'] for d in segments)!=overall['expectedMm'] or
            any(d['reopened']['override'] not in ('','<>') or
                abs(d['reopened']['spanPaperDrawingMm']*evidence['paper']['scaleDenominator']-d['expectedMm'])>.01
                for d in trial['dimensions'])):raise ValueError("试样测段有缺口或沿用旧数值")
    for plant in trial["vegetation"]:
        # Tree crowns and root strokes may extend below the trunk insertion point.
        a,b=plant["trialSupport"]
        foot=plant["trialGroundAnchor"]
        if abs(math.dist(a,foot)+math.dist(foot,b)-math.dist(a,b))>1.e-5:
            raise ValueError("接地基点离开有限地面")
        if plant["followsSlope"]:
            if abs(plant["reopenedLowestSignedClearanceMm"])>.001:raise ValueError("草脚未落坡")
        elif abs(plant["trialRotationDegrees"])>1.e-5:raise ValueError("直立树随坡转动")
    return dict(source=evidence['section'],provenance=evidence['provenance'],source_sha=reopened['source'],
                dimensions=matched,leader=dict(root=leader['h'],style=leader['style'],text_source="T3",
                  root_anchor=leader['grips'][2],derived_anchor=x['anchor'],
                  anchor_delta=math.dist(leader['grips'][2][:2],x['anchor'][:2])),
                trial_total_mm=overall['expectedMm'],trial_segments=len(segments),
                insertions=[dict(block=m['normalizedBlock'],anchor=m['trialGroundAnchor'],slope=m['followsSlope'])
                          for m in trial['vegetation']],hatch=trial['hatch']['pattern'],production_change=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('receipt','native','out'):parser.add_argument('--'+key,type=Path,required=True)
    a=parser.parse_args()
    result=bind(a.receipt,a.native)
    with a.out.open('x',encoding='utf-8') as f:json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps({k:result[k]for k in ('source','trial_total_mm','trial_segments','production_change')},ensure_ascii=False))

if __name__=='__main__':main()
