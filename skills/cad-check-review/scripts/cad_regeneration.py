"""Regenerate from the design first. Compare saved native output with prior work second."""
from collections import defaultdict, Counter
import hashlib,json,re,math
from pathlib import Path


def requested(text):
    q=re.sub(r'\s+','',str(text))
    if re.search(r'(?:别|不必|不要|不用|无需|取消|暂停)(?:再|做|进行|专门)*(?:全量|重新生成|重画|重绘|全部重做)',q):return False
    if re.search(r'只(?:看|改|查|核)(?:这一|本|指定|局部)',q):return False
    check=re.search(r'核[查对验]|重核|复核|校审|检查|筛查|比对|对比|重审',q)
    total=re.search(r'全量|整套|全套|全部图纸|全要素|全图纸|重[新]?[画绘](?:一遍|一套)|重做的?标准|重画的?标准|重新生成.*旧稿',q)
    return bool(check and total and re.search(r'全量|从头|从源|重新|重画|重绘|重做|全要素|全套图',q))


STAGES=[
    '按用户最新要求、认可源图、手调控制与目录确定范围。旧成图只作比较对象。',
    '在隔离稿从源生成地形参照、红线、路网、双缘、铺装与种植等适用实物。独立从真构件生成对应关系。',
    '逐图种生成分幅、图框、图例、说明及应有标注。尺寸图按连续尺寸与路宽、半径、坐标依次排，每步审美。剖面、表格与索引随实物重算。',
    '先保存新稿并读回。再和旧稿双向比对，定位新增、改动、旧稿多出和未变。缺源单列，不以旧稿补生成范围。',
    '只合入核实的差异，保护已确认手调。改前改后两侧追依赖，未变复用。独审比成稿和重生稿，逐项核上游和实印。'
]


def plan_hint():
    return dict(status='REGENERATE_THEN_COMPARE',mode='regenerate_compare',
        next='--assemble-project <按原目录的项目输入.json>',steps=STAGES,
        before_plot='project-audit --compare-model <新稿原生输入.json> --against <旧稿输入.json> --out <原生差量.json>',
        compare='project-audit --relations <新生成稿联查输入.json> --against <旧稿联查输入.json> --out <新结果.json>',
        reuse='仅限新生成后比对一致的实体及其未变依赖，未决不自动删除',
        read_only=True,executed=False,grants_runtime_authority=False)


def _norm(v):
    if isinstance(v,dict):return {k:_norm(a) for k,a in v.items() if k not in ('h','handle','bh')}
    if isinstance(v,list):return [_norm(a)for a in v]
    if type(v)in (int,float):
        if not math.isfinite(v):raise ValueError('非有限坐标')
        return int(v) if float(v).is_integer() else round(v,9) or 0
    return v


def _sig(v):
    return hashlib.sha256(json.dumps(_norm(v),sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def groups(rows):
    out=defaultdict(list)
    for space,kind,handle,payload in rows:
        out[space,kind,_sig(payload)].append(handle)
    return out


def match(target,prior):
    """One-to-one by physical content including position. Handles alone are not identity."""
    keep=[];need=[];extra=[]
    for key in sorted(target.keys()|prior.keys()):
        a=sorted(target.get(key,[]));b=sorted(prior.get(key,[]))
        n=min(len(a),len(b));space,kind,_=key
        keep.extend((space,kind,x,y) for x,y in zip(a[:n],b[:n]))
        need.extend((space,kind,x) for x in a[n:])
        extra.extend((space,kind,x)for x in b[n:])
    return dict(same_candidates=keep,generated_only=need,prior_only=extra)


def read_snapshot(plan):
    import paving_links as p
    import linked_annotation_audit as ann
    for k in ('dwg','survey','scan'):
        if p.digest(plan[k])!=plan[k+'_sha256']:raise ValueError('比较输入不符 '+k)
    scan=p.filedata(plan['scan']);survey=p.filedata(plan['survey'])
    if (scan['sha256'].lower()!=plan['dwg_sha256'] or survey.get('errors') or
        survey.get('sha256',plan.get('survey_dwg_sha256','')).lower()!=plan['dwg_sha256']):
        raise ValueError('比较实物版次不符或读取不完整')
    cfg=plan.get('annotation_check') or {}
    for k in ('anchors','children'):
        if not cfg.get(k) or p.digest(cfg[k])!=cfg[k+'_sha256'] or p.digest(Path(cfg[k]).with_name('input.bak'))!=plan['dwg_sha256']:
            raise ValueError('缺同版原生标注 '+k)
    roots=ann.read_roots(cfg,survey)
    def items():
        for o in survey['rows']:
            h=o['h']
            yield 'model',o['type'],h,[o,roots.get(h)]
        for r in scan['rows']:
            yield r['layout'],r['rx'],r['h'],r
        for r in scan['layers']:
            yield 'layers','layer',r['Name'],r
        for r in scan.get('planting',[]):
            yield 'planting',r['rx'],r['h'],r
        if plan.get('planting'):
            file=plan['planting']
            plant=p.filedata(file['path'])
            if p.digest(file['path'])!=file['sha'] or plant['sha'].lower()!=plan['dwg_sha256']:
                raise ValueError('图例版本不符')
            for key in ('blocks','tables','hatches'):
                for x in plant.get(key,[]):yield 'planting',key,x.get('h') or x['handle'],x
        for row in plan['sheets']:
            yield 'catalogue','sheet',row['code'],{k:row.get(k)for k in ('code','layout','page','window','title','source_kind')}
    return groups(items())


def from_controls(approved):
    """Translate accepted design paths into finite construction controls, without a drawing inventory."""
    from fit_source_edges import geometry
    goal=[]
    for ref,shape in approved.get('polylines',{}).items():
        points=shape['xyb']
        if len(points)<2:raise ValueError('无有效控制路径 '+ref)
        path=points+[points[0]] if shape['closed'] and points[0][:2]!=points[-1][:2] else points
        for i,(a,b) in enumerate(zip(path,path[1:])):
            p,q=a[:2],b[:2]
            curve=geometry(p,q,a[2])
            item=dict(source=ref,segment=i,start=p,end=q,bulge=a[2],layer=shape['layer'])
            if curve:
                center,radius,angle,sweep=curve
                item.update(kind='arc',center=list(center),radius=radius,
                    included_angle_deg=abs(math.degrees(sweep)),length=abs(sweep)*radius,
                    arc_midpoint=[center[0]+radius*math.cos(angle+sweep/2),center[1]+radius*math.sin(angle+sweep/2)])
            else:item.update(kind='line',length=math.dist(p,q))
            goal.append(item)
    return dict(spans=goal,levels=approved.get('elevations',[]),fills=approved.get('fills',{}),
        omit=approved.get('omit',[]),scope='独立设计控制子集。按各图种做法取舍，不能以本子集替代全图重生。')


def verify_control_paths(controls,survey):
    # The measured segment, not a previous handle or its old dimensions, is the correspondence key.
    from collections import defaultdict
    seen=defaultdict(list)
    def key(layer,a,b,bulge):
        return (layer,tuple(round(float(x),6) for x in a[:2]+b[:2]),round(float(bulge),9))
    for row in survey['rows']:
        if row.get('type')!='PL' or not row.get('Visible'):continue
        v=row['vertices']
        for i,(a,b) in enumerate(zip(v,v[1:]+v[:int(row['Closed'])])):
            seen[key(row['Layer'],a['p'],b['p'],a['bulge'])].append([row['h'],i])
    checks=[]
    for x in controls['spans']:
        a,b=x['start'],x['end'];lay=x['layer'];t=x['bulge']
        matches=seen[key(lay,a,b,t)]+seen[key(lay,b,a,-t)]
        checks.append(dict(source=x['source'],segment=x['segment'],matches=matches))
    return checks


def compare(fresh,previous):
    import paving_links as p
    # Do not enumerate the previous file to determine what the target must contain.
    controls=from_controls(fresh.get('approved_changes') or {})
    target=read_snapshot(fresh)
    new_paths=verify_control_paths(controls,p.filedata(fresh['survey']))
    old=p.filedata(previous)
    if old['project_id']!=fresh['project_id']:raise ValueError('新旧稿不属同一工程')
    if old['dwg_sha256']==fresh['dwg_sha256'] or Path(old['dwg']).resolve()==Path(fresh['dwg']).resolve():
        raise ValueError('同稿不能自证重新生成')
    data=match(target,read_snapshot(old))
    old_paths=verify_control_paths(controls,p.filedata(old['survey']))
    data.update(generated=fresh['dwg_sha256'],prior=old['dwg_sha256'],
        controls=controls,generated_paths=new_paths,prior_paths=old_paths,prior_input=p.digest(previous),
        counts={k:len(v) for k,v in data.items()},
        instructions='同内容仅列复用候选，异项按实物与用途配对核改，旧稿多出先核手调及合法例外。另核源依据、未生成项与实印。',
        automatic_deletion=False,full_acceptance=False)
    return data
