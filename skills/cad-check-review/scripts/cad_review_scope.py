"""Read-only first-page checks for a saved drawing consultation. No delivery or signoff."""
from pathlib import Path
import hashlib
import json
import math
import re


def _read(path):
    return json.loads(path.read_bytes())


def _sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def _local(path):
    p=Path(path)
    if not p.is_absolute() or str(p).startswith(chr(92)*2):
        raise ValueError("需要本机同版证据")
    return p.resolve(strict=True)


def _leader_points(r,boxes,parts,lines):
    if r['rx']=='TDbSymbMultiLeader':
        grips=r.get('grips',())
        if len(grips)>=3:return [grips[2],*grips[:2]]
        return []
    # Resolve a unique supporting shelf by native geometry, not handle arithmetic.
    if any(abs(p.get('Rotation',0))>1e-6 for p in parts):return []
    low=min(b[0][0] for b in boxes);high=max(b[1][0] for b in boxes)
    y=min(b[0][1] for b in boxes);height=max(b[1][1] for b in boxes)-y
    matches=[]
    for line in lines.get(r['Layer'],()):
        v=[x['p'] for x in line['vertices']]
        if len(v)<3:continue
        a,b=v[-2:]
        if (abs(a[1]-b[1])<1e-6 and min(a[0],b[0])<=low and max(a[0],b[0])>=high
                and 0<=y-a[1]<=.65*height and abs(a[0]-b[0])<=high-low+3*height):
            matches.append(v)
    return matches[0] if len(matches)==1 else []


def partial_labels(rows, view, physical=()):
    """Look at the whole label, including any line outside this clipping rectangle."""
    if (view.get('direction')!=[0,0,1] or abs(view.get('TwistAngle',0))>1e-8 or
            view.get('PerspectiveOn') or view.get('NonRectClipOn') or view.get('On') is False):
        raise ValueError("旋转、异形或非顶视窗口需按实际投影复核")
    cx,cy=view['model'][:2]
    scale=view['CustomScale']
    if not all(math.isfinite(t) and t>0 for t in (scale,view['Width'],view['Height'])):
        raise ValueError("无效视口")
    dx,dy=view['Width']/(2*scale),view['Height']/(2*scale)
    x,y,X,Y=cx-dx,cy-dy,cx+dx,cy+dy
    hits=[];count=0;owners=[];unknown=[];lines={}
    for item in physical:
        if item.get('type')=='PL' and not item.get('Closed') and item.get('Visible') and item.get('vertices'):
            lines.setdefault(item['Layer'],[]).append(item)
    for r in rows:
        if (r.get('rx') not in ('TDbSymbMultiLeader','TDbText') or not r.get('model')
            or not r.get('Visible') or r.get('IsOff') or r.get('IsFrozen') or not r.get('IsPlottable')
            or r['Layer'] in view['frozen']):continue
        parts=[v for v in r['parts'] if v['type']=='text']
        if not parts:continue
        boxes=[v['bbox'] for v in parts]
        if not any(lo[0]<X and hi[0]>x and lo[1]<Y and hi[1]>y for lo,hi in boxes):continue
        count+=1
        cut=[k for k,gap in [('左',min(lo[0] for lo,hi in boxes)-x),
                ('右',X-max(hi[0] for lo,hi in boxes)),('下',min(lo[1] for lo,hi in boxes)-y),
                ('上',Y-max(hi[1] for lo,hi in boxes))] if gap*scale<-.001]
        if cut:hits.append(dict(handle=r['h'],side=''.join(cut)))
        if cut:continue
        points=_leader_points(r,boxes,parts,lines)
        if not points:
            unknown.append(r['h']);continue
        if any(not (x<=p[0]<=X and y<=p[1]<=Y) for p in points):
            owners.append(dict(handle=r['h'],tip=points[0][:2]))
    return hits,count,owners,unknown


def _match_view(geo,page):
    bounds=[float(x) for x in re.findall(r'-?\d+(?:\.\d+)?',str(page['window']))]
    x,y,X,Y=bounds
    windows=[p for p in geo['plots'] if p['code']==page['code']]
    if len(windows)!=1 or [*windows[0]['paper'][0],*windows[0]['paper'][1]]!=bounds:
        raise ValueError("图号或打印范围与原生窗口不一致")
    views=[v for v in geo['vw'] if v['layout']==page['layout'] and
           x<v['paper'][0]<X and y<v['paper'][1]<Y]
    if len(views)!=1:raise ValueError("图窗数异常或需要多视口逐一核对")
    return views[0]


def print_issues(sources):
    """Screen changed vector pages only. A hit calls for inspection, not automatic redraw."""
    import importlib.util
    import fitz
    module=Path(__file__).resolve().parents[2]/'cad-dimension-annotation/scripts/road_ink_screen.py'
    spec=importlib.util.spec_from_file_location('cad_printed_witness_check',module)
    ink=importlib.util.module_from_spec(spec);spec.loader.exec_module(ink)
    issues={}
    for code,path in sources.items():
        with fitz.open(path) as doc:
            if len(doc)!=1:raise ValueError(code+' 图幅并非单页')
            hits=ink.printed_angular_witnesses(doc[0].get_drawings())
            if hits:issues[code]=hits
    return issues


def inspect_unit(unit, version):
    wanted=list(dict.fromkeys(unit.get('sheet_codes') or []))
    if not wanted or not unit.get('dwg'):return None
    base=dict(pages=wanted,version=version,formal_pass=False,
        order='先按最新目录核整页、图号、图签、图例、分幅和多余内容，再核专项、同类图与历史退项。明显跨项问题同时退回。')
    import importlib.util
    module=importlib.util.spec_from_file_location("drawing_review_basis",Path(__file__).with_name("drawing_review_basis.py"))
    rules=importlib.util.module_from_spec(module);module.loader.exec_module(rules)
    if unit.get("review_basis"):
        base['review_basis']=rules.evaluate(unit['review_basis'],unit.get('request_id'),wanted)
    elif unit.get("record") and unit.get("request_id"):
        f=Path(unit['record'])
        if f.is_file():base['review_basis']=rules.from_record(f,f.read_text('utf-8-sig'),unit['request_id'],wanted)
    if 'review_basis' not in base:
        base['review_basis']=dict(status='UNVERIFIED',reason='无同单原话与图位依据',unbound_codes=wanted,formal_pass=False)
    base['independent_review']='先核原话、圈注对象和同址母样。管理临时要求不得借同号其他图位、其他对象或专项通过直接签结。'
    # Surface an independent reading brief before implementation evidence.
    plan={}
    if unit.get('record') and unit.get('request_id') and Path(unit['record']).is_file():
        try:plan=rules.plan_from_record(Path(unit['record']).read_text('utf-8-sig'),unit['request_id'])
        except (ValueError,KeyError,TypeError,OSError):
            base['evidence_needed']=True
    order=rules.first_look(base["review_basis"],wanted,plan)
    if order["sheet_standard"]["missing_templates"] or order["sheet_standard"]["role_conflicts"]:base['evidence_needed']=True
    base={"first_look":order,**base}
    if unit.get("management_instructions") or unit.get("unbound_requirements"):
        base['evidence_needed']=True
        base['management_followup']='本次管理补充字句未绑定对象，单独核对适用范围与依据'
    if base.get('review_basis',{}).get('status')=='CONFLICT':
        return dict(base,state='conflict',reason='先处理用户原话、对象或管理转述的冲突')
    if base.get('review_basis',{}).get('status')=='UNVERIFIED':
        base['evidence_needed']=True
    if unit.get('sheet_preflight') is not None:
        # Never inherit the writer's verdict. Re-run against a separately read,
        # same-version window inventory and keep the original page/ink review.
        try:
            source=unit["sheet_preflight"]
            if isinstance(source,str):
                source=_read(_local(source))
            if source.get('sha256')!=version or source.get('stage')!='reopen':
                raise ValueError("布图证据必须绑定本版独立重开记录")
            spec=importlib.util.spec_from_file_location("cad_sheet_preflight",Path(__file__).with_name("cad_sheet_preflight.py"))
            preflight=importlib.util.module_from_spec(spec);spec.loader.exec_module(preflight)
            report=preflight.audit(source,wanted)
            base['sheet_coverage']={k:v for k,v in report.items() if k!="objects"}
            if report['issues'] or report['pending']:
                base['evidence_needed']=True
        except (ValueError,TypeError,KeyError,OSError,IndexError,AttributeError) as exc:
            return dict(base,state='unverified',reason=str(exc)[:170])
    if not unit.get('plot_receipts'):return dict(base,state='unverified',reason='未附实印回执')
    try:
        if _sha(_local(unit['dwg']))!=version:raise ValueError("DWG 与本轮版本不符")
        receipts={}
        for p in unit['plot_receipts']:
            proof=_read(_local(p))
            if proof.get('sha256')!=version:continue
            for page in proof['pages']:
                code=page['code']
                if code not in wanted:continue
                if code in receipts:raise ValueError("同图号存在多份待选印件")
                pdf=_local(page['file'])
                with pdf.open('rb') as stream:
                    if stream.read(5)!=b'%PDF-' or pdf.stat().st_size!=page['bytes']:raise ValueError("实印无效")
                if page.get('sha256') and _sha(pdf)!=page['sha256']:raise ValueError("实印已变化")
                receipts[code]=page
        if receipts:
            try:
                base['witness_contacts']=print_issues({code:page['file'] for code,page in receipts.items()})
            except (ImportError,RuntimeError,ValueError,AttributeError,OSError,TypeError) as err:
                base['print_unverified']=str(err)[:155]
        import importlib.util
        filename=Path(__file__).with_name("sheet_presentation_checks.py")
        spec=importlib.util.spec_from_file_location("cad_presentation",filename)
        checks=importlib.util.module_from_spec(spec);spec.loader.exec_module(checks)
        if unit.get("presentation_controls"):
            result=checks.controls(_read(_local(unit["presentation_controls"])),version)
            base["presentation"]=result
            if result["findings"]:base["control_findings"]=result["findings"]
        bases=unit.get('basis',[])
        dirs=set()
        for p in bases if isinstance(bases,list) else [bases]:
            if not isinstance(p,str) or not p.lower().endswith('.json'):continue
            info=_read(_local(p))
            if not isinstance(info,dict) or info.get('sha256')!=version:continue
            folder=info.get('dwg_readback') or info.get('readback')
            if isinstance(folder,str) and _local(folder).is_dir():dirs.add(_local(folder))
        if len(dirs)!=1:raise ValueError("缺唯一同版重开清单")
        folder=dirs.pop()
        if _sha(folder/'input.bak')!=version:raise ValueError("重开副本版本不符")
        geo=_read(folder/'四节点实物原生普查.json')
        native=_read(folder/'原生标注锚点及显示部件.json')
        if native.get('failed') or geo.get('errors'):raise ValueError("原生普查存在未读对象")
        loose=checks.detached_radius(native['rows'])
        if loose:base["radius_check_drawing"]=loose
        ticks=Path(__file__).resolve().parents[2]/"cad-dimension-annotation/scripts/dimension_tick_contact.py"
        if ticks.exists():
            tick_spec=importlib.util.spec_from_file_location("cad_angular_ends",ticks)
            tick_impl=importlib.util.module_from_spec(tick_spec);tick_spec.loader.exec_module(tick_impl)
            eligible={}
            for code,receipt in receipts.items():
                try:vw=_match_view(geo,receipt)
                except ValueError:continue
                if vw.get("direction")!=[0,0,1]:continue
                theta=vw["TwistAngle"];c=math.cos(theta);s=math.sin(theta)
                for r in native['rows']:
                    if r['rx']!='AcDb3PointAngularDimension' or not r.get("Visible") or r.get('IsOff') or r.get('IsFrozen') or not r.get('IsPlottable') or r["Layer"] in vw["frozen"]:continue
                    anchors=[]
                    for part in r.get("parts",[]):
                        if part.get("type")=="poly" and len(part["vertices"])==2:
                            p,q=part["vertices"]
                            anchors.append([(p["p"][i]+q["p"][i])/2 for i in (0,1)])
                        elif part.get("type")=="arc":
                            anchors.extend(v for v in (part.get("first"),part.get("last")) if v)
                    if not anchors and r.get("bbox"):
                        p,q=r["bbox"]
                        anchors.append([(p[i]+q[i])/2 for i in (0,1)])
                    for point in anchors:
                        dx,dy=[point[i]-vw["target"][i] for i in (0,1)]
                        a,b=(c*dx-s*dy-vw['model'][0])*vw['CustomScale'],(s*dx+c*dy-vw['model'][1])*vw['CustomScale']
                        if abs(a)<vw["Width"]/2 and abs(b)<vw["Height"]/2:eligible[r['h']]=r
            findings=tick_impl.audit(dict(rows=list(eligible.values())))
            if findings["review_handles"]:
                base["angular_end_unverified"]=findings["review_handles"]
                base["evidence_needed"]=True
            if findings["open_handles"]:
                base["angular_end_review"]={"scope":"visible_in_requested_views","open_handles":findings["open_handles"],
                    "action":"按实际图窗复看端划中心与弧端接合。保护项只列证据，不扩改。"}
        partial={};checked={};missing={};outside={};unbound={}
        for code in wanted:
            if code not in receipts:
                missing[code]='缺同版直接实印，若沿用旧页须另核差量依据';continue
            try:
                view=_match_view(geo,receipts[code])
                hits,n,owners,unknown=partial_labels(native['rows'],view,geo['rows'])
                if owners:outside[code]=owners
                if unknown:unbound[code]=unknown
                checked[code]=dict(view=view['h'],labels=n)
                if hits:partial[code]=hits
            except (ValueError,TypeError,KeyError,IndexError) as e:missing[code]=str(e)
        return dict(base,state='review_ink' if base.get('witness_contacts') or base.get('control_findings') or base.get('radius_check_drawing') or base.get('angular_end_review') else 'review_crop' if partial or outside else 'unverified' if missing or unbound or base.get('print_unverified') or base.get('evidence_needed') else 'screened',
            check='核种植文字裁切和引线归属。命中、未能唯一绑定或沿用旧页需结合实印核，不能据此签结。',
            partial=partial,leader_outside=outside,unbound=unbound,checked=checked,missing=missing)
    except (OSError,TypeError,KeyError,IndexError,ValueError,AttributeError) as exc:
        return dict(base,state='unverified',reason=str(exc)[:170])
