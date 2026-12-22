"""Check the provenance of drawing instructions before reviewing execution."""
from pathlib import Path
import re, json,hashlib


def read(path):return json.loads(Path(path).read_bytes())


def evaluate(path,task=None,codes=None):
    try:
        raw=Path(path).read_bytes()
        doc=json.loads(raw)
        if task and task!=doc['task_id']:raise ValueError('要求与原单不一致')
        errors=[];missing=[];sources={};refs={};matrix=[];checked={}
        def evidence(name):
            if name not in refs:
                ref=doc['evidence'].get(name)
                if not ref or not Path(ref['path']).is_file():
                    missing.append('缺依据 '+str(name));refs[name]=None
                else:
                    data=Path(ref['path']).read_bytes()
                    if hashlib.sha256(data).hexdigest()!=ref['sha256']:
                        missing.append('依据版本已变化 '+name);refs[name]=None
                    else:refs[name]=data
            return refs[name]
        duties=[q for q in doc['checks'] if not codes or set(codes).intersection(q.get('codes',()))]
        claims=[q for q in doc.get('management',[]) if not codes or not q.get('codes') or set(codes).intersection(q['codes'])]
        relevant={s for q in duties+claims for s in q.get('basis',[])+q.get('derived_from',[])}
        roles={q['target'] for q in duties+claims}
        for statement in doc['sources']:
            if codes and statement['id'] not in relevant and statement['target'] not in roles:continue
            sid=statement['id']
            if sid in sources:raise ValueError('原话身份重复')
            proof=evidence(statement['evidence'])
            quote=statement.get("quote","").strip()
            if not proof or not quote or statement.get('from_role')!='user':
                missing.append('不能用转述充当原话 '+sid);continue
            source=json.loads(proof)
            hits=[x for x in source['entries'] if x['at']==statement['observed_at'] and quote in x['message']]
            if len(hits)!=1:
                missing.append('原话及时间未匹配 '+sid);continue
            sources[sid]=statement
        def match(obj):
            named=obj.get("basis",[])
            key=obj['target']
            basis=[sources[i]for i in named if i in sources]
            if not basis or len(named)!=len(basis):
                missing.append('缺直接对象依据 '+key);return
            if any(s['target']!=key for s in basis):
                errors.append('原话归属不清，转述扩大对象 '+key)
            if not any(s['target']==key and s['intent']==obj['intent']for s in basis):
                errors.append('要求动作与用户依据不符 '+key)
            changes=[s for s in sources.values() if s['target']==key and s['intent'] in ('preserve','absent','present')]
            if changes:
                latest=max(changes,key=lambda r:r['observed_at'])
                if obj['intent']!=latest['intent']:errors.append('与最新明确要求冲突 '+key)
        for obj in doc['checks']:
            if not obj.get("codes"):missing.append('缺职责图号');continue
            if codes and not set(codes).intersection(obj['codes']):continue
            if obj.get('intent')=='linked_review':
                if not obj.get('derived_from') or not any(sid in sources for sid in obj['derived_from']):
                    missing.append('联动复验缺触发依据 '+obj['target'])
                if not obj.get('review_only'):errors.append('联动复验不能作为新增作图授权')
            else:match(obj)
            if (not all(obj.get(k)for k in ('family','target','required','forbidden','points_to','evidence'))
                    or not isinstance(obj.get('exceptions'),list)):
                missing.append('图种或对象判据不全 '+obj['target'])
            for name in obj.get('evidence',[]):evidence(name)
            for code in obj['codes']:
                pair=(code,obj['target'])
                if pair in checked and checked[pair]!=obj['intent']:errors.append('同图同对象要求冲突 '+code)
                checked[pair]=obj['intent']
            matrix.append(dict(obj,codes=[c for c in obj['codes'] if not codes or c in codes]))
        for claim in claims:
            if claim.get('intent')=='linked_review':
                if not claim.get('review_only'):errors.append('联动复验被扩大成执行授权')
            else:match(claim)
            if not any(o['target']==claim['target'] and o['intent']==claim['intent'] and
                       (not claim.get('codes') or set(o['codes']).intersection(claim['codes'])) for o in matrix):
                errors.append('管理要求无对应职责 '+claim['target'])
            if claim.get('evidence'):evidence(claim['evidence'])
        if not matrix:missing.append("本次未绑定适用图种和对象")
        for duty in matrix:
            for c in duty['codes']:
                if not any(k.get('target')==duty['target'] and (not k.get('codes') or c in k['codes']) for k in claims):
                    missing.append('管理转述未核 '+c+'/'+duty['target'])
        if codes:
            missing.extend('缺图位依据 '+c for c in sorted(set(codes)-{k[0]for k in checked}))
        return dict(status='CONFLICT' if errors else 'UNVERIFIED' if missing else 'MATCHED_SCOPE',
                    task_id=doc['task_id'],sha256=hashlib.sha256(raw).hexdigest(),source=str(path),
                    evidence={k:doc['evidence'][k]['path'] for k in refs if refs[k]},
                    conflicts=sorted(set(errors)),missing=sorted(set(missing)),checks=matrix,
                    covered_codes=sorted({c for c,_ in checked}),unbound_codes=sorted(set(codes or [])-{c for c,_ in checked}),
                    review_note='只覆盖列出的图位和对象。管理补充、转述或临时改法未列入时需独立核原话及同址母样，不能沿用本次匹配。',
                    quotes=[{k:v[k]for k in ('id','quote','target','observed_at')}for v in sources.values()],
                    formal_pass=False)
    except (OSError,KeyError,TypeError,ValueError,AttributeError)as e:
        return dict(status='UNVERIFIED',reason=str(e)[:181],formal_pass=False)


def from_record(record,raw,task,codes=None):
    active=raw.partition('<!-- HISTORY_BEGIN -->')[0]
    pointers=re.findall(r'<!--\s*CAD_REVIEW_BASIS\s+(\{.*?\})\s*-->',active)
    if not pointers:
        return dict(status='UNVERIFIED',reason='未附原话对象清单，先核用户原话、同址母样与实际图种，不能把管理转述单独当验收依据',formal_pass=False)
    if len(pointers)!=1:return dict(status='UNVERIFIED',reason='多份依据待消歧',formal_pass=False)
    try:
        p=Path(record).parent/json.loads(pointers[0])['path']
        return evaluate(p,task,codes)
    except (OSError,ValueError,KeyError,TypeError)as exc:
        return dict(status='UNVERIFIED',reason=str(exc)[:120],formal_pass=False)


def first_look(basis,codes,plan=None):
    # Do not prime the first visual inspection with the producer's verdict.
    standard=sheet_rules(plan or {},codes)
    return dict(pages=list(codes or next((step.get('ordered_pages') for step in (plan or {}).get('steps',[]) if step.get('id')=='release'),None) or basis.get('covered_codes',[])),
                sheet_standard=standard,
                user_words=[r['quote'] for r in basis.get('quotes',[])],
                views=list(dict.fromkeys(r['family'] for r in basis.get('checks',[]))),
                attention='试行将六成独审精力用于图面阅读与审美，非分数或计时要求',
                before_self_check=[
                    '先按本图图名和职责列应有、禁有、标注标准、真实目标及允许例外。全页从实物查到应标，再由标注反查实物。',
                    '先看同址原稿、圈图及当前整页。读主线、层次、留白和图种表达，记录第一眼最难读之处。',
                    '再看局部。文字能否认出所属对象，尺寸是否成带，引线是否绕远，跨窗与同类页是否一致。',
                    '对照用户原话和实物。有没有漏画、多画、指错对象或管理转述扩大范围。'],
                decision='影响识读或违背明确样式可直接退回，给图号、位置、影响及应有结果。只有偏好差异时不强制返修。最后再对执行自检。',
                formal_pass=False)

# These are visible outcomes. Parameter selection and numeric calculations
# stay with the executor. A role only applies when the source requires it.
STANDARD={
 'overview':('总平面','范围、实际措施、节点、方向、比例及本图承担的分幅或索引','名称、图号、图名与目录一致；指北针按原图方向。分幅框覆盖真实图窗，专业内容按批准样图。'),
 'navigation':('总览与分幅索引','本专业实际范围、取景框、分幅号、承接页和索引真指向','同排有序，边线和搭接可读，框、编号与实际视口互相对应。总览不照搬详幅的逐点标注。'),
 'division':('分幅','分幅范围、幅号、承接关系、北向和搭接','实际取景反投，边框、索引尖和目标图号对应；同类图窗显示规则一致。'),
 'vertical':('竖向与索引','实际设计面上的控制标高、真实坡向和本幅承担的做法与剖切索引','看三角真尖、数字读向和字高，核剖切两端及看向。索引须落在真实构件并能找到详图。'),
 'dimensions':('网格尺寸定位','按任务深度核网格、间距与单位、主路和广场独立控制段、路宽、角度、半径及控制坐标','从真段找应标，再由标注查所指。角尺居中、连贯且精度一致，R 字归杆且齐尾，坐标真锚和引线关系清楚。'),
 'plant':('种植平面','实际树组、树种规格与株数、地被分区和面积、适用的图例或苗表','串线过真实树心、组内不漏不重；组名和株数方向可读，地被引出对应净区，跨窗不重复计量。'),
 'section':('断面','平面切位与断面号、现状及设计线、实际构件材料、标高、总尺和分段尺','按对应横竖比例与断面母样核文字实墨高度、尺寸链和分段。总分尺相符，窄格不缩小字高。'),
 'detail':('构造详图','构件、节点层次、材料、必要尺寸及承接索引','核实物、比例、文字单位和索引上下格，同一构件应可从平面定位。'),
 'table':('表格','项目、规格、单位、分项数量及合计','表头与正文对应，按同版实体复核数量、单位和合计，跨页不重复。'),
 'reference':('引用页','目录要求的正式引用图、页码、图签与版本','核来源及缩印可读性，不能照自绘图要求擅加标注。')
}

def sheet_rules(plan,codes=None):
    import runpy
    reader=runpy.run_path(str(Path(__file__).with_name('cad_sheet_template.py')))
    source=reader['library']()
    rules=reader['issue_standard']
    templates=plan.get("sheet_templates",{})
    definitions=plan.get("sheet_template_definitions",{})
    order=next((step.get("ordered_pages")for step in plan.get("steps",[])if step.get("id")=="release"),None) or list(templates)
    referenced={s.get("code") if isinstance(s,dict) else s for st in plan.get("steps",[]) if st.get("operation")=="external" for s in st.get("sheets",[])}
    groups={};missing=[];ambiguities=[]
    titles=[card.get("fields",{}).get("title","").strip() for card in templates.values()]
    numbered=re.compile(r'[（(]\s*\d+\s*[/／]\s*\d+\s*[)）]$')
    series={numbered.sub("",t).strip() for t in titles if numbered.search(t)}
    chosen_codes=list(dict.fromkeys(codes or order))
    for code in chosen_codes:
        card=templates.get(code,{})
        d=definitions.get(card.get("definition"),card)
        role=d.get("annotation_roles") or {}
        family=d.get("family")
        title=card.get("fields",{}).get("title","")
        if code in referenced and not family:family="reference"
        navigation=role.get("families")==["navigation"]
        index_title="索引" in title or "分幅" in title
        if family=="plant" and navigation and not index_title and title.strip() not in series:
            ambiguities.append(dict(code=code,registered="navigation",inspect="单幅种植图没有对应分幅序列，按原图核实树组和地被，不能只查导航"))
        elif family=="overview" and index_title and "种植" in title:
            if not navigation:ambiguities.append(dict(code=code,registered=role.get('families'),inspect="种植总览先核索引及承接页，不得按详幅补注"))
            family="navigation"
        elif navigation or (family=="overview" and index_title):family="navigation"
        if family not in STANDARD and family not in source["families"]:
            missing.append(code);continue
        key=(family,role.get('depth'),tuple(role.get('families',())) if family not in ('navigation','reference') else ())
        if key not in groups:
            if family in STANDARD:
                label,expected,standard=STANDARD[family]
            else:
                spec=source["families"][family]
                label,expected,standard=spec["title"],spec["content"],spec["check"]
            output=rules(family,source)
            groups[key]=dict(family=family,name=label,codes=[],expected=expected,annotation_standard=standard,
                             issue_standard=output,
                             conditional="限本幅承担的实际对象，按原话、同址母样与出图比例核；例外另列")
            if family=='dimensions':
                groups[key]['depth']=role.get('depth') or '核当前任务'
                if role.get('depth') in ('light','lightweight'):
                    groups[key]['expected']='按轻量范围核网格、已定路宽和主控点，完整放样按原任务'
            if family=='vertical' and 'detail_index' not in (role.get('families') or []):
                groups[key]['expected']='设计面控制标高、实际坡向及明确交办的索引'
            if role.get('forbidden'):groups[key]['forbidden_roles']=role['forbidden']
        groups[key]["codes"].append(code)
    return dict(issue_standard=rules(None,source),by_type=list(groups.values()),missing_templates=missing,role_conflicts=ambiguities,
                principle="先按该页图种和职责列应有、禁有及标注标准，再看图面。缺项、错指、错值或明确违反母样的内容单独退回，不能用美观抵消。")


def plan_from_record(raw,task):
    plans=[]
    for line in raw.partition("<!-- HISTORY_BEGIN -->")[0].splitlines():
        text=line.strip()
        if text.startswith("<!-- CAD_DRAWING_PLAN ") and text.endswith("-->"):
            p=json.loads(text[len("<!-- CAD_DRAWING_PLAN "):-3])
            if p.get("task_id")==task:plans.append(p)
    return plans[0] if len(plans)==1 else {}
