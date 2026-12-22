"""Assemble the requested design stage and drawing catalogue into the existing CAD work plan."""
import hashlib
import json
import ntpath
from pathlib import Path

FAMILIES = ("sheet_index", "notes", "overview", "division", "node", "paving", "vertical",
            "dimensions", "section", "standard", "detail", "plant", "table", "specialty")


def road_outline_requested(spec):
    """Route explicit road-edge tracing; ordinary planting/fill and axis-only jobs keep their own scope."""
    import re

    if spec.get("road_edge_contract") is not None:
        return True
    if "trace_subjects" in spec:
        subjects = spec["trace_subjects"]
        if not isinstance(subjects, list) or not all(isinstance(name, str) and name for name in subjects):
            raise ValueError("trace_subjects 须列本轮实际描绘的对象")
        return "road_edges" in subjects
    phrases = [spec.get("goal", ""), spec.get("scope", "")]
    constraints = spec.get("constraints", [])
    phrases.extend(constraints if isinstance(constraints, list) else [constraints])
    for phrase in phrases:
        for clause in re.split(r"[。；;\n]", str(phrase)):
            if re.search(r"(只|仅)(?:核|画|描|查|拟合)?(?:现有|已有)?(?:道路)?中线|不(?:重描|描绘|描摹|描边|改动|改绘)(?:已核|已有|原)?(?:道路|路缘|路网)", clause):
                continue
            road = re.search(r"道路|路网|路缘|园路|回接路|路的两侧", clause)
            image = spec.get("start") == "已定彩图" or re.search(r"认可图|原图|彩平|彩图|效果图|底板|正射|影像", clause)
            trace = re.search(r"描图|描边|描摹|重描|描绘|重绘|拟合|贴源|落图|转成?CAD|还原|双侧.{0,8}(?:路缘|实边)|(?:描|画|绘制|生成|提取|勾出).{0,6}(?:道路|园路|路网|路缘)", clause)
            if road and image and trace:
                return True
    return False


def group_companion_sheets(sheets):
    """Only on new plans. An explicit batch, separate author or a missing slice wins."""
    import re
    groups={}
    out=[dict(r) for r in sheets]
    for i,row in enumerate(out):
        if (row.get('mode')!='绘制' or row.get('review_batch') is not None
                or row.get('family') not in ('dimensions','vertical','plant','division')):
            continue
        match=re.fullmatch(r'(.+?)[（(]\s*(\d+)\s*[/／]\s*(\d+)\s*[）)]',row['title'].strip())
        if not match:continue
        base,num,total=match.groups()
        key=(row.get('model'),row.get('workstream'),row.get('unit'),row.get('family'),
             row.get('dimension_mode'),row.get('scale'),base,int(total))
        groups.setdefault(key,[]).append((i,int(num)))
    for key,members in groups.items():
        first=members[0][0];size=key[-1]
        if not 2<=size<=4 or members!=[(first+n,n+1) for n in range(size)]:continue
        for pos,_ in members:
            out[pos]['review_batch']=out[first]['code']+'..'+out[first+size-1]['code']
    return out


def assemble(spec, index, recipes=None):
    if recipes is None:
        path = Path(__file__).resolve().parents[1]/"references/cad-project-assembly.json"
        recipes = json.loads(path.read_bytes())
    from cad_regeneration import requested, STAGES
    rebuilding=bool(spec.get('regenerate_compare')) or requested(str(spec.get('goal',''))+' '+str(spec.get('scope','')))
    depth = spec["design_stage"]
    entry = spec["start"]
    profiles = recipes["profiles"]
    if depth not in profiles or entry not in ("草图", "已定彩图", "已定CAD", "已发施工图"):
        raise ValueError("请选择已登记的设计阶段与起稿资料")
    if depth == "设代" and entry != "已发施工图":
        raise ValueError("设代以明确的已发施工图及变更依据起稿")
    templates = recipes["operations"]
    families = {key:key for key in FAMILIES}
    families.update({templates[key]["title"]:key for key in FAMILIES})
    families.update(recipes.get("family_aliases", {}))
    sheets = spec.get("sheets", [])
    if not isinstance(sheets, list):
        raise ValueError("图纸目录须为按页序排列的列表")
    if depth != "草图" and not sheets:
        raise ValueError("成册任务需要本次实际目录")
    sheets = [dict(sheet) for sheet in sheets]
    model_names = {}
    for sheet in sheets:
        if not sheet.get("title") or sheet.get("mode") not in ("绘制","引用","待供"):
            raise ValueError("每页须有题名及绘制、引用或待供职责")
        if sheet["mode"] == "绘制":
            key = sheet.get("family") or sheet["title"]
            if key not in families:
                raise ValueError("请按本页职责明确图种 " + str(key))
            sheet["family"] = families[key]
            if sheet["family"]=="plant" and any(t in sheet["title"] for t in ("种植分幅索引图","绿化分幅索引图")):
                sheet["family"]="division"
                if "annotation_families" not in sheet: sheet["annotation_families"]=["navigation"]
            model = sheet.get("model")
            if isinstance(model,str) and model.lower().endswith(".dwg"):
                identity = ntpath.normcase(ntpath.normpath(model))
                sheet["model"] = model_names.setdefault(identity,model)
    codes = [sheet["code"] for sheet in sheets]
    text_checks = spec.get("required_dimension_text_review")
    if text_checks is None:
        text_checks = {}
    if text_checks or not isinstance(text_checks, dict):
        from cad_sheet_template import role_engine
        owned_dimensions = {sheet["code"] for sheet in sheets if sheet["mode"] == "绘制"
                            and sheet.get("family") == "dimensions"}
        normalized = role_engine()["dimension_text_scope"](text_checks, owned_dimensions)
        text_checks = {view:list(rows.values()) for view,rows in normalized.items()}
    if not all(isinstance(c,str) and c.strip() for c in codes):
        raise ValueError("实际图号缺失")
    by_code = {}
    for item in sheets:
        by_code.setdefault(item["code"], []).append(item)
    duplicate_refs = {}
    for code, rows in by_code.items():
        if len(rows) > 1:
            sources = [(ntpath.normcase(ntpath.normpath(row.get("source") or ".")),row.get("source_page"))
                       for row in rows]
            if (any(row["mode"] != "引用" for row in rows) or len(set(sources)) != len(rows)):
                raise ValueError("存在未区分的重复图号 " + code)
            duplicate_refs[code] = [{k:row[k] for k in ("source","source_page")} for row in rows]
    from cad_sheet_template import catalogue_positions, check_series_title, compact_cards, page_key, render_sheet, library, role_engine
    frame_parameters = {"dimension_mode":spec.get("dimension_mode"), **spec.get("frame_parameters",{})}
    templates_by_page = {}
    template_keys_by_code = {}
    positions = catalogue_positions(sheets)
    resources=None
    for sheet in sheets:
        if sheet["mode"] != "绘制":
            continue
        key = page_key(sheet)
        if key in templates_by_page: raise ValueError("自绘页的稳定图页键重复 " + key)
        if resources is None:resources=(library(),role_engine())
        card = render_sheet(sheet,frame_parameters,resources=resources)
        card["catalogue"] = positions[key]
        card["series_title"] = check_series_title(sheet["title"],positions[key])
        template_keys_by_code[sheet["code"]] = key
        templates_by_page[key] = card
    rolling=spec.get("early_sheet_review",True)
    if type(rolling) is not bool: raise ValueError("early_sheet_review 应为布尔值")
    branch=spec.get("parallel_branch")
    models={sheet.get("model") for sheet in sheets if sheet["mode"]=="绘制"}
    if branch:
        from cad_parallel_edits import parallel_edits
        main,donor=branch["main_model"],branch["donor_model"]
        if main==donor or not {main,donor}<=models:raise ValueError("两条分稿要绑定两份不同目标模型")
        if not rolling:raise ValueError("并行分稿用提前独审验收")
        graph_plan=parallel_edits(branch["relations"],index["library_root"])
        if graph_plan["decision"]=="queue":raise ValueError("两份工作共写实体或依赖对方本次的新值，应沿同模型排队")
        merge=graph_plan.get("merge")
        if merge and merge["action"] not in ("apply_to_new_copy","reuse_current_target"):
            raise ValueError("三方读回尚不能合稿："+merge["action"])
        import os
        from cad_saved_file import verify
        sources=spec.get("model_sources",{})
        for model in (main,donor):
            artifact=sources.get(model,{})
            if artifact.get("sha256")!=graph_plan["drawing_sha256"] or not Path(artifact.get("path","")).is_file() or not verify(artifact["path"],artifact["sha256"])["matches"]:
                raise ValueError("两份分稿须有同一祖先的独立实存起稿副本")
        if os.path.samefile(sources[main]["path"],sources[donor]["path"]):raise ValueError("分稿不能指向同一物理文件")
        if Path(sources[main]["path"]).resolve().parent==Path(sources[donor]["path"]).resolve().parent:
            raise ValueError("两个后台写入器需有各自独立的会话目录")
        if not all(s.get("workstream") for s in sheets if s["mode"]=="绘制" and s["model"] in (main,donor)):
            raise ValueError("双作者请在目录按分稿指定各自工作线")
        streams={model:{s["workstream"] for s in sheets if s.get("model")==model} for model in (main,donor)}
        if any(len(owners)!=1 for owners in streams.values()) or streams[main]==streams[donor]:
            raise ValueError("两份分稿各自需要不同的登记作者")
    if spec.get("group_companion_sheets") is True:
        sheets=group_companion_sheets(sheets)
    groups = {}
    references = []
    waiting = []
    for sheet in sheets:
        if sheet["mode"] == "引用":
            if not sheet.get("source") or type(sheet.get("source_page")) is not int or sheet["source_page"] < 1:
                raise ValueError("引用页缺少源册或页位")
            references.append(sheet)
        elif sheet["mode"] == "待供":
            waiting.append(sheet)
        elif sheet["mode"] == "绘制" and sheet.get("model"):
            mode = sheet.get("dimension_mode", spec.get("dimension_mode")) if sheet["family"] == "dimensions" else None
            batch_id=sheet.get("review_batch")
            if batch_id is not None and (not isinstance(batch_id,str) or not batch_id.strip()):
                raise ValueError("小批名称应为非空字符串")
            unit=sheet.get("unit","")
            group=(("batch",batch_id) if batch_id else ("sheet",sheet["code"])) if rolling else None
            groups.setdefault((sheet["model"],sheet["family"],unit,mode,group),[]).append(sheet)
        else:
            raise ValueError("明确该页为已有源页，或指定负责绘制的目标DWG")
    from resolve_cad_method import first_operation_methods, operation_steps, implementation_versions
    road_contract = spec.get("road_edge_contract")
    bilateral = road_outline_requested(spec)
    segment_contract=spec.get("segment_review_contract")
    segment_required=(segment_contract is not None or bilateral and any(term in str(spec.get("goal",""))+" "+str(spec.get("scope",""))
                       for term in ("最简","碎弧","单弧","弧段过多","简化中线","减少弧段")))
    if road_contract is not None:
        import math
        import re
        if (not isinstance(road_contract, dict) or
                not re.fullmatch(r"[0-9a-f]{64}", str(road_contract.get("source_image_sha256", ""))) or
                not re.fullmatch(r"[0-9a-f]{64}", str(road_contract.get("observations_sha256", ""))) or
                type(road_contract.get("tolerance_m")) not in (int,float) or
                not math.isfinite(road_contract["tolerance_m"]) or road_contract["tolerance_m"] <= 0 or
                not isinstance(road_contract.get("road_edge_scope"), dict) or
                not road_contract["road_edge_scope"].get("runs") or
                type(road_contract.get("require_all_sides_measured", False)) is not bool):
            raise ValueError("双侧路缘须由本次任务指定认可原图及可见边取样指纹、有限范围和本案最大误差预算")
        if spec.get("trace_image_sha256", road_contract["source_image_sha256"]) != road_contract["source_image_sha256"]:
            raise ValueError("双侧路缘与本次认可图的版本不同")
    steps = []
    contracts = spec.get("receipts", {})
    source_lines = {}
    baselines = {}
    model_streams = {}
    for sheet in sheets:
        if sheet.get("model") and sheet.get("workstream"):
            model_streams.setdefault(sheet["model"],set()).add(sheet["workstream"])

    def method_baseline(modules, ids):
        key = (tuple(modules),tuple(ids))
        if key not in baselines:
            methods = first_operation_methods(index,"",modules=set(modules),method_ids=set(ids),
                                              include_model_work=False,source_lines=source_lines)
            hashes = {m["method"]:m["sha256"] for m in methods if m.get("sha256")}
            missing = set(ids)-hashes.keys()
            if missing:
                raise ValueError("方法缺失或来源不唯一 " + str(sorted(missing)))
            assets = implementation_versions(index,modules,ids)
            absent = [ref for ref,value in assets.items() if not value]
            if absent:
                raise ValueError("本工序登记的实现文件缺失 " + str(absent))
            baselines[key] = hashes,assets
        hashes,assets = baselines[key]
        return hashes.copy(),assets.copy()

    drawn_codes={sheet["code"] for sheet in sheets if sheet["mode"]=="绘制"}
    planting_codes = {sheet["code"] for sheet in sheets if sheet["mode"] == "绘制" and sheet["family"] == "plant"
                      and sheet.get("planting_annotations", "种植平面图" in sheet["title"] or "绿化平面图" in sheet["title"])}

    registered_pages=set()
    for page in sheets:
        flag=page.get("require_registered_groundcover",False)
        if not isinstance(flag,bool) or (flag and page["code"] not in planting_codes):
            raise ValueError("正式地被执行核验应指向本批有效种植标注图位")
        if flag:
            registered_pages.add(page["code"])

    def add(sid, operation, needs=(), source=None, owner="execution", **fields):
        t = templates[operation]
        if fields.get("target_model") and not fields.get("workstream"):
            streams_for_model=model_streams.get(fields["target_model"],())
            if len(streams_for_model)==1:fields["workstream"]=next(iter(streams_for_model))
        if t["module"] not in index["modules"]:
            raise ValueError("缺少已注册方法 " + t["module"])
        if branch and fields.get("target_model") in (main,donor):
            fields["session_dir"]=str(Path(spec["model_sources"][fields["target_model"]]["path"]).resolve().parent)
        row = {"id":sid, "operation":operation, "module":t["module"], "owner":owner, "action":t["title"],
               "operations":list(t["actions"]), "accept":t["accept"], "needs":list(dict.fromkeys(needs)),
               "stage_depth":profiles[depth], **fields}
        if operation in ("register","trace"):
            row["required_method_audit"] = "trace_registration" if operation == "register" else "saved_outline"
            if spec.get("trace_image_sha256"):
                row["trace_image_sha256"] = spec["trace_image_sha256"]
            elif entry == "已定彩图" and Path(spec["base_artifact"]).suffix.lower() in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"):
                row["trace_image_sha256"] = spec["base_version"]
        if segment_required and operation=="trace":
            row.update(segment_review_required=True,segment_review_contract=segment_contract)
        if operation == "trace" and bilateral:
            row["road_edge_contract_required"] = True
            row["method_ids"] = list(dict.fromkeys([*row.get("method_ids", t["method_ids"]), "bilateral_saved_road_edges"]))
            row["operations"].append("先从认可图锁两侧源边与不可辨区间，再拟合，重开最终外缘按同侧逐段双向核差。")
        if operation in ("register", "trace") and road_contract is not None:
            if row.get("trace_image_sha256", road_contract["source_image_sha256"]) != road_contract["source_image_sha256"]:
                raise ValueError("本次起稿图与双侧路缘委托范围不一致")
            row["trace_image_sha256"] = road_contract["source_image_sha256"]
            if operation == "trace":
                row["road_edge_contract"] = road_contract
        if source is not None:
            if source not in row["needs"]:
                row["needs"].append(source)
            row["input_from"] = source
        modules = row.setdefault("modules", t["modules"])
        ids = row.setdefault("method_ids", list(t["method_ids"]))
        if operation == "print" and row.get("print_backend") == "HLCADYTXDIMENSIONSHEETPLOTV2":
            ids.append("named_a3_scope")
        row["method_baseline"],row["implementation_baseline"] = method_baseline(modules,ids)
        row["skills"] = {key:index["modules"][key]["skill"] for key in modules}
        row["guide"] = "@library/knowledge/project_guides/CAD制图实务手册_从既有草图到成册交付.md"
        bound = contracts.get(sid, contracts.get(row.get("phase"), contracts.get(operation)))
        if operation == "print" and not bound and row.get("print_backend") == "HLCADYTXDIMENSIONSHEETPLOTV2":
            bound = {"receipt_match":{"status":"PLOTTED"}, "version_field":"sha256",
                     "input_field":"sha256", "pages_field":"completed"}
        stage=row.get("review_stage")
        if stage in ("unit","book") and not bound:
            bound=({"receipt_match":{"status":"SHEET_REVIEWED"},"version_field":"sha256","input_field":"sha256"}
                   if stage=="unit" else {"receipt_match":{"status":"BOOK_REVIEW_PASS"},"version_field":"sha256","saved_path_field":"book_pdf"})
        if bound:
            allowed = {"receipt_match","input_field","version_field","saved_path_field","native_kinds","pages_field"}
            if not set(bound) <= allowed or not bound.get("receipt_match") or not bound.get("version_field"):
                raise ValueError("实际回执映射无效 " + sid)
            row.update(bound)
        else:
            row["evidence_pending"] = True
        page_codes = [item["code"] if isinstance(item,dict) else item for item in row.get("sheets",())]
        if operation=="review" and stage!="book":
            coordinate_checks={s["code"]:s["coordinate_leader_pairs"] for s in sheets
                               if s["code"] in page_codes and s.get("coordinate_leader_pairs")}
            if coordinate_checks:row["coordinate_leader_pairs"]=coordinate_checks
        affected_planting = sorted(planting_codes.intersection(page_codes))
        if affected_planting and operation in ("plant", "review") and stage != "book":
            row["planting_pages"] = affected_planting
            guarded=sorted(registered_pages.intersection(affected_planting))
            if guarded:
                row["registered_groundcover_pages"]=guarded
                row["operations"].append("核对指定图位原生地被回执、登记模块及保存稿；图面单独校审。")
            row["planting_job_by_page"] = {s["code"]:s["planting_job"] for s in sheets
                                           if s["code"] in affected_planting and s.get("planting_job")}
            if operation == "plant":
                row["operations"].append("用 cad.py planting write 核实际写入作业，保存后用 planting saved 核原生读回和各幅同显。")
        keys = [template_keys_by_code[c] for c in page_codes if c in template_keys_by_code]
        if keys:
            row["sheet_template_keys"] = keys
            if operation=="review" and row.get("review_stage")!="book":
                owned_keys=[k for k in keys if templates_by_page[k]["text_policy"]["code"] in drawn_codes]
                if owned_keys:
                    row["text_policy_by_page"]={templates_by_page[k]["text_policy"]["code"]:templates_by_page[k]["text_policy"] for k in owned_keys}
            elif operation not in ("review","print"):
                row["operations"].append("新增或改写文字先按本幅 text_policy 核文字、原生类型与母样做法；未列文字不写。")

        if rebuilding:
            row["regenerate_compare"]=True
            if operation=='brief':row['operations'].insert(0,STAGES[0])
            elif operation in ('cad_base','trace','model'):row['operations'].insert(0,STAGES[1])
            elif operation=='frames':row['operations'].insert(0,STAGES[2])
            elif operation=='links':
                row['operations'].insert(0,'先合齐全部生成工序，再按本版实物和原生锚点重建关联。旧稿只在本步以后读入比较。')
            elif operation=='print':
                row['operations'].insert(0,'先用 project-audit --compare-model 新稿原生输入.json --against 旧稿输入.json --out 原生差量.json 核新增、旧有和手调项。只在比对后合并差异，按受影响图位出图。')
            elif operation=='review' and row.get('target_model') and row.get('review_stage') not in ('unit','recheck'):
                row['operations'].insert(0,STAGES[3])
                row['operations'].append('project-audit --relations 新稿输入.json --against 旧稿输入.json --out 对比.json。核原生全项差异并按原审查回执关联 regeneration_comparison。')
                row['requires_regeneration_comparison']=True
            elif operation=='release':row['operations'].insert(0,STAGES[4])
        if operation in ("brief","frames","print","review","external","release") or operation in families.values():
            from cad_sheet_template import issue_standard
            role=operation if operation in families.values() else ("reference" if operation=="external" else None)
            rule=issue_standard(role)
            row["operations"]=list(dict.fromkeys([rule["setup"], *([rule["specific"]] if role else []), *row["operations"]]))
        if operation == "frames":
            row["operations"].append("首排前按原清单和实际窗运行 cad.py sheet-preflight --job 布图清单.json。按同节点、同图种逐件核覆盖。换窗后重投框线和纸面索引。")
            if "sheet_preflight" in spec:
                from cad_sheet_preflight import audit
                source = spec["sheet_preflight"]
                drawn = {s["code"]: s for s in sheets if s["mode"]=="绘制"}
                for page in source["pages"]:
                    target = drawn.get(page["code"])
                    if not target or target["family"]!=page["family"] or (target.get("model") and target["model"]!=page.get("model")):
                        raise ValueError("首排图号、图种或分稿不符 "+page["code"])
                screen = audit(source, drawn)
                if screen["issues"]:
                    raise ValueError("首排漏项或裁切，先复查实际窗 "+json.dumps(screen["issues"][:10],ensure_ascii=False))
                row["sheet_preflight"] = {k:v for k,v in screen.items() if k!="objects"}
                if screen["pending"]:
                    row["operations"].append("逐项核未定窗口、邻幅裁字与跨幅实线，未核不能签发。")
        if operation == "review":
            row["operations"].append("独立对照同图种母样和原要求，先看整页应有、禁有、字高和读序，再核局部。专项通过不替代整页。")
        if operation == "section":
            row["operations"].append("复核剖线同址测点、真实坡折和地形空段。区分实测与设计控制。墙趾、坡脚、水位未定时单列。")
        if operation == "links":
            row["operations"].append("核索引与被引样图双向对应、共边修改的受影响图号和批准量。同一物件跨幅去重，异稿同句柄不合并。")
        steps.append(row)
        return sid

    last = add("brief","brief",owner="management")
    draw_model = bool(groups) or not sheets
    trace_stage = None
    if draw_model and entry in ("草图","已定彩图"):
        last = add("survey","survey",[last])
        if entry == "草图":
            last = add("sketch","sketch",[last],"brief")
            if depth != "草图" or spec.get("include_color", True):
                last = add("color","color",[last],last)
        elif depth == "草图":
            last = add("color","color",[last],"brief",action="取已定彩图并核版本及有效范围",
                       operations=["绑定已定彩图、采用范围和本批需交的文件"])
        if depth != "草图":
            for op in ("register","trace","model"):
                last = add(op,op,[last],"brief" if op == "register" and entry == "已定彩图" else last)
            trace_stage = "trace"
    elif draw_model:
        last = add("cad_base","cad_base",[last])
        if depth == "设代":
            last = add("change","change",[last],last)
    if depth == "草图" and not sheets:
        reviewed = add("review","review",[last],last,"review")
        add("release","release",[reviewed],last,"management")
    else:
        frames = add("frames","frames",[last],last) if groups else last
        current = {}
        early_ids = []
        # Independent models can advance in parallel, while each actual DWG has one sequence of saves.
        dimension_procedure = (operation_steps(index,["dimension"],source_lines=source_lines)[0]
                               if any(kind=="dimensions" for _,kind,_,_,_ in groups) else None)
        for family in FAMILIES:
            for (model, kind, unit, mode, group), batch in groups.items():
                if kind != family:
                    continue
                identity=[model,unit,mode] if group is None else [model,unit,mode,group]
                tag = hashlib.sha256(json.dumps(identity,ensure_ascii=False).encode()).hexdigest()[:12]
                original = current.get(model)
                if original is None:
                    model_source = spec.get("model_sources", {}).get(model)
                    original = add("base."+tag,"cad_base",[frames],frames,target_model=model,
                                   **({"source_artifact":model_source} if model_source else {}))
                if kind == "dimensions":
                    if mode not in ("轻量","全量","连续及坐标"):
                        raise ValueError("尺寸图须指定轻量、全量或连续及坐标")
                    procedure = dimension_procedure
                    phases = recipes["dimension_phases"]
                    selected = set(recipes["dimension_modes"][mode])
                    if selected - set(procedure["step_ids"]):
                        raise ValueError("尺寸专项工序与登记的深度方案不同步")
                    sid = original
                    for phase, instruction in zip(procedure["step_ids"], procedure["steps"], strict=True):
                        if phase not in selected:
                            continue
                        config = phases[phase]
                        modules = config["modules"]
                        if mode == "轻量" and phase == "continuous_dimension_layout":
                            instruction = "按本幅清单设置网格，核主要路宽且就地排布。"
                        sid = add(kind+"."+tag+"."+phase, kind, [frames], sid, target_model=model,
                                  phase=phase, procedure_module="dimension",
                                  procedure_text=procedure["steps"][procedure["step_ids"].index(phase)],
                                  action=instruction, module=modules[0], modules=modules,
                                  method_ids=config["method_ids"], operations=[instruction], sheets=batch)
                else:
                    sid = add(kind+"."+tag,kind,[frames],original,target_model=model,sheets=batch)
                current[model] = sid
                if rolling:
                    early_ids.append(add("review.unit."+kind+"."+tag,"review",[sid],sid,"review",target_model=model,
                        review_stage="unit",sheets=[sheet["code"] for sheet in batch],
                        sheet_positions={s["code"]:{k:s[k] for k in ("layout","paper_window") if k in s} for s in batch},
                        action="独审已另存并自检的本幅或小批",
                        operations=["对照用户原话与同址母样，先独立看本版整页，试行六成精力用于图面审美与识读",
                                    "核应有、禁有、真实指向与版间差异，再查执行自检",
                                    "原回执按图位记录问题和影响，参数及夹点交执行"],
                        accept="本批图号均已独审，退回项带原图号、版本和修复依据",
                        modules=["visual_review"],method_ids=["intermediate_review_views"]))
        incoming = add("references","external",["brief"],sheets=references) if references else None
        supplied = ([incoming] if incoming else [])
        if waiting:
            supplied.append(add("await_supply","external",["brief"],action="接收目录待供页并核定来源",
                                sheets=waiting,awaiting_source=True,owner="management"))
        merged_models={}
        if branch:
            branch_reviews=[sid for sid in early_ids if next(s for s in steps if s["id"]==sid)["target_model"] in (main,donor)]
            writers={main:current[main],donor:current[donor]}
            join=add("merge.branches","links",[*writers.values(),*branch_reviews],current[main],
                     target_model=main,branch_merge=True,branch_writers=writers,main_model=main,donor_model=donor,
                     ancestor_sha256=graph_plan["drawing_sha256"],
                     branch_write_scope={k:graph_plan[k+"_writes"] for k in ("a","b")},
                     action="以最新主稿另存并只迁入分稿实际差量",
                     operations=["重核祖先、两稿及当前主版本；同一对象双改或目标已往前即停止合入","保存后重开核 A、B 与保护对象"],
                     accept="合稿回执绑定祖先、两侧保存版本和新文件")
            joined=add("reconcile.branches","links",[join],join,target_model=main,branch_reconcile=True,
                      action="合稿后更新已关联对象并核受影响图位",
                      affected_nodes=sorted({v["id"] for k in ("a_affected","b_affected") for v in graph_plan[k]}),
                      deferred_nodes=[v["id"] for v in graph_plan["deferred_common"]],
                      affected_roles={v["id"]:[v["kind"],v["label"],v["handle"]] for k in ("a_affected","b_affected") for v in graph_plan[k]},
                      operations=["按实际两侧改后几何处理下游，同一闭区或表只处理一次","核新旧同显图位、保护项及关联实显"],
                      accept="以合稿为输入重开核对闭区、关联对象及保护范围")
            current[main]=joined
            del current[donor]
            merged_models[donor]=main
        linked = add("links","links",[frames,*current.values()],
                     relations={row["code"]:row.get("references",[]) for row in sheets if row.get("references")})
        for row in sheets:
            for target in row.get("references", []):
                if isinstance(target, dict):
                    matches = [v for v in by_code.get(target.get("code"), []) if isinstance(target.get("source"),str) and isinstance(v.get("source"),str)
                               and ntpath.normcase(ntpath.normpath(v["source"])) == ntpath.normcase(ntpath.normpath(target["source"]))
                               and v.get("source_page") == target.get("source_page") and v["mode"] == "引用"]
                    if len(matches) != 1:
                        raise ValueError("跨册引用须匹配唯一来源文件及原页")
                    continue
                if target in duplicate_refs:
                    raise ValueError("同号源页不能单按短号互引，请在目录中明确承接页 " + target)
                if target not in by_code:
                    raise ValueError("图纸互引目标未列目录 " + target)
        approvals = []
        final_pages = {}
        drawn_models = {key[0] for key in groups}
        requested_trace = spec.get("trace_review_models", [])
        if not isinstance(requested_trace,list) or not set(requested_trace) <= drawn_models:
            raise ValueError("描边终审范围须为本次实际绘制的模型")
        traced = set(requested_trace)
        if trace_stage:
            traced.update(drawn_models - set(spec.get("model_sources", {})))
        if bilateral and not traced and len(drawn_models) == 1:
            traced.update(drawn_models)
        traced = {merged_models.get(model, model) for model in traced}
        segment_models=set()
        if segment_required:
            selected=spec.get("segment_review_models")
            if selected is not None:
                if not isinstance(selected,list) or not selected or not set(selected)<=drawn_models:raise ValueError("最简直弧复核须选本次绘制的模型")
                segment_models={merged_models.get(m,m) for m in selected}
            elif traced:
                segment_models=set(traced)
            elif len(drawn_models)==1:
                segment_models={merged_models.get(m,m) for m in drawn_models}
            else:
                raise ValueError("多模型任务需明确最简直弧复核的模型")
        if bilateral and not traced:
            raise ValueError("已定CAD补查双侧时，用 trace_review_models 指明本次需复核的原模型")
        for model, final_model in current.items():
            tag = hashlib.sha256(model.encode()).hexdigest()[:12]
            owned = [row for row in sheets if merged_models.get(row.get("model"),row.get("model"))==model and row["mode"]=="绘制"]
            runs = {}
            for row in owned:
                backend = row.get("print_backend", spec.get("print_backend"))
                if backend == "HLCADYTXDIMENSIONSHEETPLOTV2" and row.get("paper_mm") not in (None,[420,297]):
                    raise ValueError("该命名 A3 入口只用于 420×297 横向；其他纸幅使用本页对应的打印入口")
                runs.setdefault(backend, []).append(row)
            plotted_steps = []
            for backend, batch in runs.items():
                suffix = "." + hashlib.sha256(str(backend).encode()).hexdigest()[:8] if len(runs)>1 else ""
                related = [target for row in batch for target in row.get("references", ())]
                linked_supplies = [group for group, items in ((incoming,references),("await_supply",waiting))
                                   if group and any((t.get("code") if isinstance(t,dict) else t)==x["code"]
                                                    for t in related for x in items)]
                plotted_steps.append(add("print."+tag+suffix,"print",[linked,*linked_supplies],final_model,
                    expected_pages=[row["code"] for row in batch],target_model=model,print_backend=backend,
                    sheets=[{k:row[k] for k in ("code","layout","paper_mm") if k in row} for row in batch]))
            final_pages.update({row["code"]:"review."+tag for row in owned})
            dimension_pages = [s["code"] for s in owned if s["family"] == "dimensions"
                               and s.get("dimension_mode", spec.get("dimension_mode")) in ("全量", "连续及坐标")]
            trace_review = model in traced
            review_method = recipes["operations"]["review"]
            review_modules, review_ids = list(review_method["modules"]), list(review_method["method_ids"])
            formal = {}
            scoped_text = {row["code"]: text_checks[row["code"]] for row in owned if row["code"] in text_checks}
            if scoped_text:
                formal["required_dimension_text_review"] = scoped_text
            if dimension_pages:
                formal.update(required_method_audit="issued_dimensions", dimension_pages=dimension_pages,
                              viewport_policy="one_complete_viewport")
                review_modules.append("dimension")
                review_ids.extend(("issued_dimension_marks","dimension_viewport_fragments"))
            if model in segment_models:
                formal.update(segment_review_required=True,segment_review_contract=segment_contract)
            if trace_review:
                formal["final_outline"] = True
                if bilateral:
                    formal["road_edge_contract_required"] = True
                    review_ids.append("bilateral_saved_road_edges")
                if road_contract is not None:
                    formal["road_edge_contract"] = road_contract
                    formal["trace_image_sha256"] = road_contract["source_image_sha256"]
                if spec.get("trace_image_sha256"):
                    formal["trace_image_sha256"] = spec["trace_image_sha256"]
                review_modules.append("geometry"); review_ids.append("saved_outline_source")
                if trace_stage:
                    formal["trace_from"] = trace_stage
                    plotted_steps.append(trace_stage)
            approvals.append(add("review."+tag,"review",plotted_steps,final_model,"review",target_model=model,
                                 modules=review_modules,method_ids=review_ids,**formal,
                                 sheets=[row["code"] for row in owned],**({"review_stage":"final_model","sheet_positions":{v["code"]:{k:v[k] for k in ("layout","paper_window") if k in v} for v in owned}} if rolling else {})))
        if supplied:
            approvals.append(add("review.references","review",[linked,*supplied],supplied[0],"review",
                                 sheets=[row["code"] for row in references+waiting]))
        entries=[{k:v for k,v in sheet.items() if k in ("code","title","source","source_page","mode")} for sheet in sheets]
        if early_ids:
            book=add("review.book","review",[*approvals,*early_ids],owner="review",review_stage="book",
                     ordered_entries=entries,final_page_versions=final_pages,action="整册终审最终合订稿",
                     operations=["用最终保存稿、分图终审及引用页核整册页序、互引、版本和未决项"],
                     accept="最终合订 PDF 与全目录相符，提前校审的返修均已销项",
                     modules=["visual_review","layout"],method_ids=["sheet_catalog","intermediate_review_views"])
            add("release","release",[linked,book],book,"management",ordered_pages=codes,ordered_entries=entries,
                approved_book=True,inherited_duplicate_codes=duplicate_refs)
        else:
            add("release","release",[linked,*approvals],owner="management",ordered_pages=codes,
                ordered_entries=entries,inherited_duplicate_codes=duplicate_refs)

    plan = {k:spec[k] for k in ("task_id","goal","scope","nodes","source_ref","base_version")}
    if rebuilding:
        plan['regenerate_compare']=True
    definitions, pages = compact_cards(templates_by_page)
    plan.update(assembly_version=1, design_stage=depth, drawing_type=spec.get("drawing_type", "项目图册"),
                base_artifact=spec["base_artifact"], constraints=spec.get("constraints",[]),
                formal_delivery=True, steps=steps, sheet_templates=pages, sheet_template_definitions=definitions)
    return plan
