"""Read-only project verification. Reuse the registered book and native stage receipts.
No user drawing, assignment or project status is changed here.
"""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile
import sys


def read(path):
    return json.loads(Path(path).read_bytes())


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def check(ok,msg):
    if not ok:raise ValueError(msg)


def pages_from_word(path, area, disciplines):
    with ZipFile(path) as archive:
        doc=ET.fromstring(archive.read('word/document.xml'))
    result={}
    for row in doc.findall('.//{*}tr'):
        cells=[''.join(v.text or '' for v in c.findall('.//{*}t')).strip() for c in row.findall('{*}tc')]
        codes=[x for x in cells if any('-'+d+'-' in x for d in disciplines)]
        if not codes or not any(area in x for x in cells):continue
        titles=[x for x in cells if area in x]
        check(len(codes)==1 and len(titles)==1 and codes[0] not in result,'同号、跨专业或多题名，须核原目录')
        result[codes[0]]=titles[0]
    check(result,'未识别本节点的专业图号')
    return result


def kind(name):
    for suffix,family in [('分幅','division'),('竖向','vertical'),('尺寸定位','dimensions'),('坐标定位','dimensions'),
                           ('断面','section'),('剖面','section'),('种植','plant'),('绿化','plant'),
                           ('苗木','table'),('工程量','table'),('标准','standard'),('大样','detail'),('详图','detail'),
                           ('说明','notes'),('目录','sheet_index'),('总平','overview'),('节点平面','node'),('铺装','paving')]:
        if suffix in name:return family
    return 'specialty'


def compact(s):
    return re.sub(r'\s+','',s).replace('（','(').replace('）',')')


def book_map(book,catalog,area,disciplines):
    import fitz
    expected=pages_from_word(catalog,area,disciplines)
    found={}
    with fitz.open(book) as doc:
        for depth,title,page in doc.get_toc():
            fields=title.strip().split(None,1)
            if len(fields)!=2:continue
            code,label=fields
            if not any('-'+d+'-' in code for d in disciplines):continue
            if code not in expected and area not in label:continue
            check(code not in found and 1<=page<=len(doc),'合订图号重复或书签页码无效 '+code)
            found[code]=(label,page)
        check(len({r[1] for r in found.values()})==len(found),'多个图号指向同一页')
        rows=[]
        for code in dict.fromkeys([*expected,*found]):
            title=expected.get(code);actual,page=found.get(code,(None,None))
            problem=('missing_catalogue_entry' if title is None else 'missing_book_page' if page is None
                     else 'title_mismatch' if compact(title)!=compact(actual) else None)
            rows.append(dict(code=code,title=title or actual,actual=actual,page=page,family=kind(title or actual),problem=problem))
        return rows


def verified_run(run,source,entries):
    import fitz
    result=read(run/'result.json')
    check(result['source_sha256']==digest(source),'不是本次底板')
    check(result.get('dwg') and result.get('pdf'),'没有可核对的保存稿和出图')
    audit=run/'03_verify'
    proof=read(audit/'proof.json')
    native=read(audit/'native.json')
    checks=read(audit/'checks.json')
    saved=digest(result['dwg'])
    check(native['status']=='READ' and saved==native['sha256']==proof['sha256']==read(audit/'host.json')['input_sha256'],
          '保存、重开、打印版本不一致')
    expect=[item['code'] for item in entries if item['family']=='dimensions']
    check(expect and expect==[p['code'] for p in proof['pages']]==[p['code']for p in native['plots']],
          '实际尺寸图号与本批任务不一致')
    catalogue={item['code']:item for item in entries}
    for plot in native['plots']:
        check(compact(plot['title'])==compact(catalogue[plot['code']]['title']),'图签与目录不一致')
    with fitz.open(result['pdf'])as doc:
        check(len(doc)==len(expect),'打印页数异常')
        for pos,proofpage in enumerate(proof['pages']):
            with fitz.open(proofpage['file'])as page:
                check(len(page)==1 and page[0].get_pixmap(dpi=144).digest==doc[pos].get_pixmap(dpi=144).digest,
                      '合订实印与单页不符')
            check(checks['paper']['pdf_sha256'][proofpage['code']]==digest(proofpage['file']),'纸面检查版本不符')
    cov=checks['coverage']
    bound=[k for k,v in checks['angle_binding'].items()if not v['inside'] or v['tangent_error_degrees']>.1]
    controls=[a for a in native['annotations'] if a.get('ncoord') and a['Visible']]
    roads=[p for p in native['model'] if p['Layer'].endswith('道路中线')]
    absent=[(p['h'],i)for p in roads for i in (0,-1)
            if not any(math.dist(p['v'][i]['p'][:2],c['g'][0][:2])<1e-5 for c in controls)]
    notes=[k for k,v in [('axis',cov['unresolved'] or cov['ambiguous'] or cov['other_scope_or_stale']),
         ('text',checks['paper']['affected_contacts'] or checks['paper']['text_across_source'] or
          checks['paper']['missing_complete_view'] or checks['paper']['gaps'] or checks['paper']['missing_text_ink']),
         ('source',checks['geometry_issues']),('angle',bound),('cross_width',not checks['width_ink'] or
          any(not w['pass_check'] for w in checks['width_ink'])),('coordinate',checks['native']['coordinate_conflicts'] or absent),
         ('text_pairs',checks['native']['pairs'])]if v]
    return dict(sheets=expect,drawing_sha256=saved,actual_pages=len(expect),roads=len(roads),end_count=len(roads)*2,
                unbound_ends=absent,marks=dict(Counter(a['rx']for a in native['annotations'] if a['Visible'])),
                coverage=cov['required'],width_readbacks=len(checks['width_ink']),machine_issues=notes,
                review_joints=checks['paper']['unique_review_joints'],deferred=result['review'].get('deferred',[]),
                seconds=result['seconds'],exits=result['host_exits'],reused=result.get('reused',0),
                review_status='independent_review_required',output=result['pdf'])


def audit_project(area,source,catalog,book,run,disciplines):
    entries=book_map(book,catalog,area,disciplines)
    issues=[dict(code=row['code'],problem=row['problem']) for row in entries if row['problem']]
    verified=verified_run(run,source,entries) if run and not issues else None
    for item in entries:
        item['evidence']=('resolve_catalogue' if item['problem'] else
                          'current_print' if verified and item['code'] in verified['sheets'] else 'historic_reference')
    status='CHECK_CATALOGUE' if issues else 'HISTORY_ONLY' if not verified else (
        'CHECK_ARTIFACTS' if verified['machine_issues'] else 'CHECK_HOST' if any(verified['exits']) else 'PENDING_REVIEW')
    return dict(status=status,area=area,source=digest(source),catalogue=digest(catalog),book=digest(book),
                entries=entries,issues=issues,verified=verified,release=False)


def verify_page_sources(manifests,previous,returned,expected=()):
    """Compare actual single-page prints at the same catalogue code. A change
    opens visual recheck. It is never a technical or independent sign-off."""
    import fitz
    def collect(files):
        book={}
        for file in files:
            src=read(file)
            version=src.get("sha256") or src.get("DWG")
            rows=src.get("pages") or src.get("rows")
            check(isinstance(rows,list) and rows and re.fullmatch(r"[0-9a-fA-F]{64}",str(version)), "缺分稿版本或页源")
            if src.get("drawing"):check(digest(src["drawing"])==version,"分稿指纹与清单不符")
            for row in rows:
                code=row["code"]
                check(code and code not in book,"缺图号或同一图号重复 "+str(code))
                pdf=row["pdf"]
                path=Path(pdf["path"] if isinstance(pdf,dict) else pdf)
                stamp=pdf["sha256"] if isinstance(pdf,dict) else row["sha256"]
                check(digest(path)==stamp,code+" 印件字节已变更")
                bound=row.get("dwg") or row.get("source_dwg_sha256")
                receipt=row.get("proof")
                if receipt:
                    route=Path(receipt["path"] if isinstance(receipt,dict) else receipt)
                    if isinstance(receipt,dict):
                        check(digest(route)==receipt["sha256"],code+" 实印回执已变更")
                    proof=read(route)
                    check(bound and proof["sha256"]==bound,code+" 原印件版次不符")
                    matches=[v for v in proof["pages"] if v["code"]==code and Path(v["file"]).resolve()==path.resolve()]
                    check(len(matches)==1 and matches[0]["bytes"]==path.stat().st_size,code+" 图号与实际页源未绑定")
                else:
                    check(row.get("role") in ("引用","reference") and not bound,code+" 没有实印回执或引用角色")
                with fitz.open(path) as doc:
                    check(len(doc)==1 and not doc.is_repaired,code+" 印件无法作为单页复验")
                book[code]=dict(pdf=str(path),sha256=stamp,source_version=bound,branch_version=version)
        return book
    def same_ink(before,after):
        if before["sha256"]==after["sha256"]:return True
        with fitz.open(before["pdf"]) as x,fitz.open(after["pdf"]) as y:
            return all(x[0].get_pixmap(dpi=dpi,alpha=False).digest==y[0].get_pixmap(dpi=dpi,alpha=False).digest
                       for dpi in (144,288))
    old=collect(previous)
    book=collect(manifests)
    check(set(book)==set(old),"新旧图号不一致，先按现行目录重新绑定改号、增删页")
    if expected:
        check(len(book)==len(expected) and set(book)==set(expected),"实际分稿页源未完整覆盖当前目录")
    check(set(returned)<=set(book),"退回页不在本次实际清单")
    changed=[];unchanged=[]
    for code,page in book.items():
        (unchanged if same_ink(old[code],page) else changed).append(code)
    rejected=sorted(set(returned).intersection(unchanged))
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'cad-check-review/scripts'))
    from cad_review_scope import print_issues
    checks=print_issues({k:book[k]["pdf"] for k in changed})
    return dict(status="UNCHANGED_REJECTED_PRINT" if rejected else "CHECK_PRINTED_WITNESS" if checks else "DIFF_FOR_REVIEW",
                witness_contacts=checks,
                changed=changed,unchanged=unchanged,unchanged_rejected=rejected,
                pages=len(book),full_acceptance=False,independent_review=False,
                note="按退回时的同图号实印作比较。改过的页面仍须核原问题和邻接图幅，不能当作已通过。")


def inspect_controls(paths,versions=None):
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'cad-check-review/scripts'))
    from sheet_presentation_checks import controls
    results=[]
    for path in paths:
        spec=read(path)
        if versions is not None and spec['sha256'] not in versions:raise ValueError('专项回执未对应本轮分稿版本')
        results.append(controls(spec))
    return results


def controls_cli():
    p=argparse.ArgumentParser(description='同版原生对象与实印图面核查')
    p.add_argument('--controls',nargs='+',type=Path,required=True)
    p.add_argument('--out',type=Path)
    args=p.parse_args()
    try:
        results=inspect_controls(args.controls)
        if args.out:
            with args.out.open("x",encoding="utf8") as f:json.dump(results,f,ensure_ascii=False,indent=2)
        print(json.dumps([dict(status=r['status'],sha256=r['sha256'],tested=r['tested'],findings=r['findings'],
                              formal_pass=False) for r in results],ensure_ascii=False))
        return 2 if any(x['findings'] for x in results) else 0
    except (OSError,KeyError,ValueError,TypeError,IndexError,ImportError) as exc:
        print(json.dumps(dict(status='CHECK_INPUT',reason=str(exc)[:245]),ensure_ascii=False))
        return 2


def page_source_cli():
    p=argparse.ArgumentParser(description='按现有页源复核同图号退回页是否实际改变，不写图或送审。')
    p.add_argument('--page-sources',nargs='+',type=Path,required=True)
    p.add_argument('--controls',nargs='+',type=Path)
    p.add_argument('--against',nargs='+',type=Path,required=True)
    p.add_argument('--returned',nargs='+',required=True)
    p.add_argument('--record',type=Path);p.add_argument('--node')
    p.add_argument('--out',type=Path)
    args=p.parse_args()
    try:
        expected=[]
        if args.record:
            sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'cad-check-review/scripts'))
            from cad_drawing_plan import active_plan,current_scope
            plan=active_plan(args.record.read_text(encoding='utf-8-sig').splitlines(keepends=True),args.node)
            check(plan,'未绑定当前图册')
            current_scope(plan)
            expected=next(x['ordered_pages'] for x in plan['steps'] if x['id']=='release')
        report=verify_page_sources(args.page_sources,args.against,args.returned,expected)
        if args.controls:
            versions={r.get('sha256') or r.get('DWG') for r in map(read,args.page_sources)}
            report['controls']=inspect_controls(args.controls,versions)
            if any(x['findings'] for x in report['controls']):report['status']='REVIEW_REQUIRED'
        if args.out:
            with args.out.open('x',encoding='utf8') as f:json.dump(report,f,ensure_ascii=False,indent=2)
        print(json.dumps(report,ensure_ascii=False))
        return 2 if report['unchanged_rejected'] or report['witness_contacts'] or report['status']=='REVIEW_REQUIRED' else 0
    except (OSError,KeyError,ValueError,TypeError,IndexError,StopIteration,RuntimeError) as e:
        print(json.dumps(dict(status='CHECK_INPUT',reason=str(e)[:300]),ensure_ascii=False))
        return 2


def count_line_review(scene, saved, marks):
    """Read the link back from saved group membership. Local comparisons are prompts, not acceptance thresholds."""
    from statistics import median
    original={g["id"]:g for g in scene["groups"]}
    actual={g["id"]:g for g in saved["groups"]}
    centers={k:g["center"] for k,g in scene["trees"].items()}
    rows=[]
    for m in marks:
        if not m.get("merged"):continue
        keep,drop=m["text"],m["retiredText"]
        left,right=[original[h]["members"] for h in (keep,drop)]
        path=actual[keep]["members"]
        check(Counter(path)==Counter(left+right) and drop not in actual, "重开分组与原成员不对应")
        bridge=[(a,b) for a,b in zip(path,path[1:]) if (a in left)!=(b in left)]
        check(len(bridge)==1,"重开缺唯一跨组连段")
        dist=lambda a,b:math.dist(centers[a], centers[b])
        nearest=min(dist(a,b) for a in left for b in right)
        span=dist(*bridge[0])
        widths=[dist(a,b) for group in (left,right) for a,b in zip(group,group[1:])]
        step=median(widths) if widths else None
        road=m["crossing"]["across"]
        flags=[]
        if not step or not 0<road<=span+1e-6:flags.append("间距或道路依据不足")
        else:
            if span-nearest>step:flags.append("保留旧引出端导致绕远，复核两端顺序")
            if span-road>2*step:flags.append("路外间隔较长，复核是否仍属连续树带")
        rows.append(dict(group=keep,printed=m["newName"],pair=bridge[0],span=span,nearest=nearest,
                         road_traversed=road,local_spacing=step,review=flags))
    return dict(comparisons=rows,attention=[r["group"] for r in rows if r["review"]],advisory_only=True)


def main():
    if "--index-ink" in sys.argv[1:]:
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"cad-check-review/scripts"))
        import index_ink
        return index_ink.main()
    if "--section-index" in sys.argv[1:]:
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"cad-check-review/scripts"))
        import section_index
        return section_index.main(review=True)
    if "--execution" in sys.argv[1:]:
        p=argparse.ArgumentParser(description="按保存稿核既有标注返修或正式地被调用。只读，不签发图纸")
        p.add_argument("--execution",type=Path,required=True,help="本次保存的 DWG，可为同字节副本")
        p.add_argument("--dispatch",type=Path,help="原会话 .dispatch.json 或已登记批处理的 result.json")
        p.add_argument("--state",type=Path,help="原会话自定义状态文件")
        p.add_argument("--origin",help="预期发起对话，防止混用其他试验的结果")
        p.add_argument("--planting-context",type=Path,help="同版全树心与实物填充，查交叉两端与文字落区，只读")
        p.add_argument("--planting-options",type=Path,help="已定位地被的试排方式，只做比选")
        p.add_argument("--kind",choices=["groundcover_create","groundcover_update"])
        p.add_argument("--out",type=Path)
        args=p.parse_args()
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"cad-check-review/runtime"))
        from cad_runtime.request_io import execution_evidence
        try:
            candidate=args.dispatch or args.execution.resolve().parent.parent/"result.json"
            check(not args.planting_options or args.planting_context,"缺绿化同版上下文")
            if not args.state and not args.kind and candidate.name=="result.json" and candidate.is_file() and read(candidate).get("entry")=="repair-existing":
                from repair_existing import evidence
                result=evidence(candidate,args.execution,args.origin)
                if args.planting_context:
                    from planting_neighborhood import assess
                    check(result['source_match'] and result['status']=='REOPENED_FOR_REVIEW','缺同版返修证据')
                    opts=read(args.planting_options) if args.planting_options else None
                    check(not args.planting_options or isinstance(opts,dict),"试排参数须为对象")
                    result["planting_review"]=assess(candidate.parent,args.planting_context,opts)
                marks=read(candidate.parent/"original/job.json")["marks"]
                if any(m.get("merged") for m in marks):
                    result["count_line_review"]=count_line_review(read(candidate.parent/"source_scene.json"),
                                                                  read(candidate.parent/"saved_scene.json"),marks)
            else:
                check(not args.planting_context,"当前只支持有完整重开证据的植标返修")
                binding=read(args.state)["session_client"] if args.state else None
                result=execution_evidence(args.execution,args.dispatch,binding=binding,expected_kind=args.kind,origin=args.origin)
        except (OSError,KeyError,ValueError,TypeError) as exc:
            result={"route":"unproven","reason":str(exc)[:160],"reviewed":False,"replay":False}
        if args.out:
            with args.out.open("x",encoding="utf8") as f:json.dump(result,f,ensure_ascii=False,indent=2)
        print(json.dumps(result,ensure_ascii=False))
        return 0 if result["route"] in ("registered","prebuilt_repair") and result.get("source_match") is True else 2
    if "--review-basis" in sys.argv[1:]:
        p=argparse.ArgumentParser(description="按图种核实原话、管理转述和对象例外")
        p.add_argument("--review-basis",type=Path,required=True)
        p.add_argument("--visual-first",action="store_true",help="只取原话、职责图号与图种供首读，不展示执行结论")
        p.add_argument("--record",type=Path,help="取现有图号职责与标注标准")
        p.add_argument("--sheet",nargs="+");p.add_argument("--task");p.add_argument("--out",type=Path)
        args=p.parse_args()
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"cad-check-review/scripts"))
        from drawing_review_basis import evaluate
        result=evaluate(args.review_basis,args.task,args.sheet)
        if args.visual_first:
            from drawing_review_basis import first_look
            from drawing_review_basis import plan_from_record
            plan=plan_from_record(args.record.read_text('utf-8-sig'),args.task or result.get('task_id')) if args.record else {}
            result=dict(status='FIRST_LOOK',**first_look(result,args.sheet,plan))
        if args.out:
            with args.out.open("x",encoding="utf8")as f:json.dump(result,f,ensure_ascii=False,indent=2)
        print(json.dumps(result,ensure_ascii=False))
        return 0 if result['status'] in ('MATCHED_SCOPE','FIRST_LOOK') else 2
    if "--page-sources" in sys.argv[1:]:return page_source_cli()
    if "--controls" in sys.argv[1:]:
        if "--relations" in sys.argv[1:]:raise SystemExit("关联作业在 presentation_controls 中绑定同版检查依据")
        return controls_cli()
    if '--compare-model' in sys.argv[1:]:
        p=argparse.ArgumentParser(description='隔离生成并保存后，先比对两份原生读回。只列差异，不出图或改图。')
        p.add_argument('--compare-model',type=Path,required=True)
        p.add_argument('--against',type=Path,required=True)
        p.add_argument('--out',type=Path,required=True)
        args=p.parse_args()
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'cad-check-review/scripts'))
        import linked_sheet_audit as audit
        import cad_regeneration
        try:
            target=read(args.compare_model)
            audit.current_scope(args.compare_model,target)
            diff=cad_regeneration.compare(target,args.against)
            with args.out.open('x',encoding='utf8') as f:json.dump(diff,f,ensure_ascii=False,indent=2)
            print(json.dumps(dict(status='DIFF_ONLY',counts=diff['counts'],full_acceptance=False,report=str(args.out)),ensure_ascii=False))
            return 0
        except (ValueError,OSError,KeyError,TypeError) as exc:
            print(json.dumps(dict(status='CHECK_INPUT',reason=str(exc)[:280]),ensure_ascii=False))
            return 2
    if '--print-scope' in sys.argv[1:]:
        p=argparse.ArgumentParser(description='从改前与改后同版原生图窗锁定增减标注的图页。与既有影响页取并集。')
        p.add_argument('--print-scope',type=Path,required=True,help='上一批准或已印联查输入')
        p.add_argument('--readback',type=Path,required=True,help='新稿独立读回目录')
        p.add_argument('--out',type=Path,required=True)
        args=p.parse_args()
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'cad-check-review/scripts'))
        import linked_sheet_audit as audit
        try:
            old=read(args.print_scope)
            new=dict(old,scan=str(args.readback/'scan.json'),survey=str(args.readback/'四节点实物原生普查.json'))
            for k in ('scan','survey'):audit.verify_file(old[k],old[k+'_sha256'])
            version=read(Path(new['scan']))['sha256'];new['dwg_sha256']=version
            if digest(args.readback/'input.bak')!=version or read(args.readback/'host.json')['source_sha256']!=version:
                raise ValueError('前后读回版本不匹配')
            diff=audit.physical.visibility_change(new,old,audit.frame)
            must=sorted(c for c,x in diff.items() if set(x)-{'style_review'})
            result=dict(previous=old['dwg_sha256'],drawing=version,add_to_print=must,affected=diff,
                note='并入常规出图清单，纯换层同显的核打印属性。其他几何、图签和样式变更按原有范围。')
            with args.out.open('x',encoding='utf8') as f:json.dump(result,f,ensure_ascii=False,indent=2)
            print(json.dumps(dict(report=str(args.out),add_to_print=must),ensure_ascii=False));return 0
        except (ValueError,OSError,KeyError) as exc:
            print(json.dumps(dict(status='CHECK_INPUT',reason=str(exc)[:280]),ensure_ascii=False));return 2
    if '--relations' in sys.argv[1:]:
        p=argparse.ArgumentParser(description="从工程对象、正式图册及同版原生读回反查图名、图例和图位")
        p.add_argument('--relations',type=Path,required=True)
        p.add_argument('--branch-bindings',type=Path,help='分稿证据索引。校验祖本原号、同版有限段、测站和项目管理回核，仅限已批子集')
        p.add_argument('--against',type=Path,help='先核完整重生稿，再按同一项目的旧联查输入做双向比对')
        p.add_argument('--out',type=Path,required=True)
        args=p.parse_args()
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'cad-check-review/scripts'))
        from linked_sheet_audit import run
        try:
            report=run(args.relations,args.out,against=args.against,branch_bindings=args.branch_bindings)
        except (ValueError,OSError,KeyError) as exc:
            print(json.dumps(dict(status='CHECK_INPUT',reason=str(exc)[:280]),ensure_ascii=False))
            return 2
        print(json.dumps(report,ensure_ascii=False))
        return 2 if report['status']=='REVIEW_REQUIRED' else 0
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--area',required=True)
    for key in ('source','catalogue','book','run','out'):
        p.add_argument('--'+key,type=Path,required=key!='run')
    p.add_argument('--disciplines',nargs='+',required=True)
    p.add_argument('--plan-out',type=Path,help='按核实的目录生成新工序，不修改既有项目清单')
    p.add_argument('--stage',choices=('初设','可研','施工图'),default='初设')
    args=p.parse_args()
    try:
        outcome=audit_project(args.area,args.source,args.catalogue,args.book,args.run,args.disciplines)
        if args.plan_out and not outcome['issues']:
            check(not args.out.exists() and args.out.resolve()!=args.plan_out.resolve(),'请另存新计划和证据')
            skillroot=Path(__file__).resolve().parents[2]/'cad-check-review'
            sys.path.insert(0,str(skillroot/'scripts'))
            from cad_project_assembly import assemble
            template=dict(task_id=args.area+'-'+outcome['source'][:12],nodes=[args.area],goal='按已核图号规划本节点制图及出图',
                scope=args.area,source_ref=str(args.source),base_artifact=str(args.source.resolve()),
                base_version=outcome['source'],design_stage=args.stage,start='已定CAD',
                group_companion_sheets=True,dimension_mode='全量',
                sheets=[dict(code=e['code'],title=e['title'],family=e['family'],mode='绘制',model=args.area)
                        for e in outcome['entries']])
            plan=assemble(template,read(skillroot/'references/cad-method-index.json'))
            with args.plan_out.open('x',encoding='utf-8') as f:json.dump(plan,f,ensure_ascii=False,indent=2)
            outcome['planning']=dict(path=str(args.plan_out),steps=len(plan['steps']),executed=False)
        with args.out.open('x',encoding='utf-8') as f:json.dump(outcome,f,ensure_ascii=False,indent=2)
        print(json.dumps(dict(status=outcome['status'],pages=len(outcome['entries']),issues=outcome['issues'],
                              current=(outcome['verified'] or {}).get('sheets',[]),report=str(args.out)),ensure_ascii=False))
        return 0 if outcome['status'] in ('PENDING_REVIEW','HISTORY_ONLY') else 2
    except (ValueError,KeyError,TypeError,IndexError,OSError)as exc:
        print(json.dumps(dict(status='CHECK_INPUT',reason=str(exc)[:320]),ensure_ascii=False));return 2


if __name__=='__main__':sys.exit(main())
