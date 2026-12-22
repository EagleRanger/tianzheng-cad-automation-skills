"""Resolve the current paper sheet from the catalogue, approved template and engineering basis."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import runpy
import unicodedata

SKILLS = Path(__file__).resolve().parents[2]
TEMPLATES = SKILLS / "cad-layout-sheet/references/sheet-frame-templates.json"


@lru_cache(maxsize=2)
def _resource(path, stamp):
    if path.suffix==".json":
        return json.loads(path.read_bytes())
    return runpy.run_path(str(path))


def _current_resource(path):
    stat=path.stat()
    return _resource(path,(stat.st_ino,stat.st_mtime_ns,stat.st_size))


def library():
    return _current_resource(TEMPLATES)


def role_engine():
    return _current_resource(SKILLS/"cad-dimension-annotation/scripts/sheet_annotation_roles.py")


def normalized(text):
    return "".join(unicodedata.normalize("NFKC", str(text)).split())


def title_field(value):
    return "  ".join(value) if re.fullmatch(r"[\u3400-\u9fff]{2}", value) else value


def page_key(sheet):
    if sheet.get("sheet_id"):
        return str(sheet["sheet_id"])
    # Works for current page lookup. Cross-version renumbering needs an explicit stable ID.
    if not sheet.get("book") and not sheet.get("source"):
        return sheet["code"]
    return json.dumps([sheet.get("book",""),sheet["code"],sheet.get("source",""),sheet.get("source_page")],
                      ensure_ascii=False,separators=(",",":"))


def issue_standard(family=None, data=None):
    """Current plotting rules. Kept out of old saved plan fingerprints."""
    source = library() if data is None else data
    common = source["common"]["issue_standard"]
    if common["minimum_mm"] != 3.5 or common["normal_mm"] != 4.0:
        raise ValueError("核对当前正式出图字高与模板版本")
    rule = dict(common)
    river = source["river_label"]
    if family is None or family in river["families"]:
        rule["river_label"] = {k:v for k,v in river.items() if k!="families"}
        rule["setup"] += " " + river["setup"]
        rule["review"] += " 涉河时" + river["check"]
    if family:
        if family == "reference":
            rule["specific"] = source["common"]["reference_issue"]
        else:
            role = "division" if family == "navigation" else family
            rule["specific"] = source["families"][role]["issue_rule"]
        rule["family"] = family
    return rule


def issued_card(card):
    # Refresh only the read projection. The source card and signed data stay intact.
    result = dict(card)
    family = card["family"]
    if (card.get("annotation_roles") or {}).get("families")==["navigation"]:
        family = "navigation"
    result["issue_standard"] = issue_standard(family)
    # Preserve the original page requirements and append current mandatory
    # instructions even when a caller reads only first_sheet or check.
    setup=result["issue_standard"]["setup"]
    first=dict(card.get("first_sheet") or {})
    if "3.5 mm" not in first.get("start",""):
        first["start"]=setup+" "+first.get("start","")
    river=result["issue_standard"].get("river_label")
    if river and river["setup"] not in first["start"]:
        first["start"]+=" "+river["setup"]
    result["first_sheet"]=first
    result["drawing_views"] = [
        dict(view,issue_standard=issue_standard(view.get("family") or family))
        for view in card.get("drawing_views",[])
    ]
    return result


def reference_card(plan,key):
    refs=[row for step in plan.get("steps",[]) if step.get("operation")=="external"
          for row in step.get("sheets",[]) if isinstance(row,dict) and row.get("mode")=="引用"]
    hits=[r for r in refs if r.get("sheet_id")==key or page_key(r)==key]
    if not hits:
        hits=[r for r in refs if r.get("code")==key]
    if len(hits)!=1:
        raise ValueError("未登记或不唯一的图纸键 "+str(key))
    row=hits[0]
    return dict(id=page_key(row),family="reference",mode="引用",read_only=True,
                fields={"title":row.get("title"),"code":row["code"]},
                source=row.get("source"),source_page=row.get("source_page"),
                source_sha256=row.get("source_sha256"),issue_standard=issue_standard("reference"))


def height_review(expected, observation):
    """Interpret viewport-text evidence for this exact saved paper and its actual views."""
    answer=dict(status="NOT_CHECKED",formal_pass=False)
    evidence=observation.get("viewport_text")
    if evidence is None:
        return answer
    if not isinstance(evidence,dict) or evidence.get("sha256")!=observation["dwg_sha256"]:
        return dict(answer,status="VERSION_MISMATCH")
    code=expected["fields"]["code"]
    if any(not isinstance(evidence.get(k),list) or not all(isinstance(v,dict) for v in evidence[k])
           for k in ("items","views")):
        return dict(answer,status="UNVERIFIED")
    rows=[v for v in evidence.get("items",[]) if v.get("code")==code]
    groups=[v for v in evidence.get("views",[]) if v.get("code")==code]
    handles=observation.get("viewport_ids",[])
    present={r.get("vp") for r in rows}
    issues=[];low=[]
    if (not rows or not groups or not isinstance(handles,list) or not handles
            or not all(isinstance(v,str) and v for v in handles)
            or present!=set(handles) or len(handles)!=len(present)
            or {g.get("vp") for g in groups}!=present or len(present)!=len(groups)):
        issues.append("待补本页全部视口或纸面文字读数")
    for v in groups:
        if not v.get("count") or v.get("count")!=sum(r.get("vp")==v.get("vp") for r in rows):
            issues.append("视口文字数量不符")
    if any(not isinstance(i,dict) or not i.get("viewport") or i.get("viewport") in present
           for i in evidence.get("issues",[])):
        issues.append("原生读取有未核项")
    minimum=issue_standard()["minimum_mm"]
    for row in rows:
        tag=[row.get("vp"),row.get("owner"),row.get("part")]
        h=row.get("actual")
        if type(h) not in (float,int) or not 0<h<float("inf"):
            issues.append(tag)
            continue
        if row.get("native")=="TDbSymbIndexPointer":
            if row.get("control_mm")!=3.5 or row.get("status")!="OK" or row.get("inside_index") is None:
                issues.append(tag)
            if row.get("inside_index") is True or row.get("inside_index") is None:
                continue
        if (row.get("role")=="面积上标" and row.get("superscript_verified") is True
                and row.get("native")=="TDbSymbMultiLeader" and row.get("status")=="OK"
                and row.get("content") in ("2","²") and any(
                    s.get("vp")==tag[0] and s.get("owner")==tag[1] and s.get("role")=="地被"
                    and str(s.get("content","")).strip().lower().endswith("m") for s in rows)):
            continue
        if h<minimum-1.e-7 or row.get("status")=="LOW":
            low.append(dict(view=tag[0],owner=tag[1],part=tag[2],actual_mm=h))
        elif row.get("status")!="OK":
            issues.append(tag)
    return dict(status="LOW" if low else "UNVERIFIED" if issues else "HEIGHT_ONLY_OK",
                code=code,checked=len(rows),low=low,issues=issues,formal_pass=False)


def render_sheet(sheet, project=None, *, resources=None):
    if resources is None:resources=(library(),role_engine())
    data,classify=resources
    project = project or {}
    local = sheet.get("frame_parameters", {})
    basis = {**project, **local}
    for key in ("basis_refs","project_frames","project_strokes"):
        basis[key] = {**project.get(key,{}), **local.get(key,{})}
    family = sheet["family"]
    definition = data["families"][family]
    title = sheet["title"]
    assigned = list(classify["classify"](title))
    if family == "dimensions" and "grid_coordinate" not in assigned and "dimension" not in assigned:
        assigned.append("dimension")
    if family == "vertical" and "vertical" not in assigned:
        assigned.append("vertical")
    if family=="division" and ("索引" in title or sheet.get("has_coverage_frames")) and "navigation" not in assigned:
        assigned.append("navigation")
    if family in ("plant","division") and any(t in title for t in ("种植分幅索引图","绿化分幅索引图")):
        family="division";definition=data["families"][family];assigned=["navigation"]
    assigned = sheet.get("annotation_families", assigned)
    depth = sheet.get("dimension_mode", basis.get("dimension_mode"))
    modes = {"轻量":"light", "全量":"full", "连续及坐标":"full"}
    forbidden = set(sheet.get("forbidden", []))
    required = set(sheet.get("required", []))
    optional = set(sheet.get("optional", []))
    if depth == "连续及坐标": forbidden.add("radius")
    roles = classify["sheet_policy"](title, modes.get(depth), assigned=assigned, forbidden=forbidden,
            required=required, optional=optional, with_grid=sheet.get("with_grid")) if assigned else {}
    missing = []
    if roles and roles["status"] != "resolved":
        missing.append("dimension_mode" if roles["status"]=="unresolved_depth" else "annotation_families")
    selected = []
    if "grid" in roles.get("required_if_present",[]) or ("grid_coordinate" in assigned and "grid" not in forbidden and "grid" not in optional and sheet.get("with_grid") is not False): selected.append("grid")
    if "dimension" in assigned or "construction_dimension" in roles.get("required_if_present",[]) or family=="standard":
        selected.append("dimension_unit")
    if "vertical" in assigned or "grid_coordinate" in assigned or "coordinate" in roles.get("required_if_present",[]):
        selected.append("coordinate")
    if "vertical" in assigned or "section" in assigned: selected.append("elevation")
    selected = list(dict.fromkeys([*selected,*sheet.get("extra_note_ids",[])]))
    notes = {}
    for key in selected:
        item = data["notes"][key]
        absent = [name for name in item["fields"] if not str(basis.get(name,"")).strip() or basis.get(name) is None]
        if key=="grid":
            for field in ("grid_x","grid_y"):
                if field not in absent:
                    try: valid=0 < float(basis[field]) < float("inf")
                    except (TypeError,ValueError): valid=False
                    if not valid: absent.append(field)
        if not basis.get("basis_refs",{}).get(key):
            absent.append("basis_refs."+key)
        missing.extend(absent)
        notes[key] = {"text":None if absent else item["pattern"].format_map(basis),
                      "pattern":item["pattern"],"position":item["position"],
                      "source":basis.get("basis_refs",{}).get(key),"missing":absent}
    fields = {"title":title, "code":sheet["code"]}
    for key in ("project_name","stage","discipline","date"):
        if basis.get(key): fields[key]=title_field(basis[key]) if key in ("stage","discipline") else basis[key]
    views = []
    for view in sheet.get("drawing_views",[]):
        if not view.get("title") or not view.get("scale"):
            raise ValueError("逐图位填写图内题名和实际比例")
        sub=dict(view)
        if view.get("family"):
            if "drawing_views" in view: raise ValueError("同一纸面按实际图位平列")
            args={**view,"code":sheet["code"],"sheet_id":page_key(sheet),"dimension_mode":view.get("dimension_mode",depth)}
            details=render_sheet(args,basis,resources=resources)
            sub.update(issue_standard=details["issue_standard"],notes=details["notes"],annotation_roles=details["annotation_roles"],
                       needs_basis=[k for k in details["needs_basis"] if k!="frame_profile"])
        if not view.get("family"):
            sub["issue_standard"]=issue_standard(family,data)
        views.append(sub)
    profile=sheet.get("stroke_profile",basis.get("stroke_profile"))
    needs_coverage = "navigation" in assigned or sheet.get("has_coverage_frames",False)
    style = None
    if needs_coverage:
        if profile:
            style = data["stroke_profiles"].get(profile) or basis.get("project_strokes",{}).get(profile)
            if not style or style.get("role")!="overview_coverage":
                raise ValueError("正式范围框须取同用途母样")
            needed=("space","layer","entity_linetype","source")
            if any(not style.get(k) for k in needed): raise ValueError("分幅框缺空间、层、线型或母样依据")
            if sheet.get("stroke_space") and style["space"]!=sheet["stroke_space"]:
                raise ValueError("母样的模型/纸空间不同；需要先换算纸面笔宽并建立本图参数")
        else:
            missing.append("stroke_profile")
    frame_key=sheet.get("frame_profile",basis.get("frame_profile"))
    frame=data.get("frame_profiles",{}).get(frame_key) if frame_key else None
    if frame_key and not frame:
        frame=basis.get("project_frames",{}).get(frame_key)
        if not frame: raise ValueError("未登记所选图框母样")
    if frame and sheet.get("paper_mm") and list(sheet["paper_mm"])!=frame["paper_mm"]:
        raise ValueError("图框母样与本幅纸宽高或方向不符")
    if not frame: missing.append("frame_profile")
    return {"id":page_key(sheet),"family":family,
            "issue_standard":issue_standard("navigation" if roles.get("families")==["navigation"] else family,data),"frame_profile":frame_key,"frame":frame,"fields":fields,
            "paper_mm":sheet.get("paper_mm") or (frame.get("paper_mm") if frame else None),
            "text_policy":text_policy(sheet, (roles,fields,notes)),"first_sheet":definition.get("first_sheet",{}),"content":definition["content"],"conditional":definition["conditional"],"check":definition["check"],
            "annotation_roles":roles,"notes":notes,"drawing_views":views,"stroke":style,
            "template":str(TEMPLATES),"needs_basis":sorted(set(missing))}


def compact_cards(cards):
    versions, pages = {}, {}
    for key,card in cards.items():
        page = {k:card[k] for k in ("id","fields","catalogue","drawing_views","series_title") if k in card}
        shared = {k:v for k,v in card.items() if k not in page}
        shared["annotation_roles"] = {k:v for k,v in shared["annotation_roles"].items() if k!="title"}
        payload = json.dumps(shared,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()
        digest = hashlib.sha256(payload).hexdigest()
        versions.setdefault(digest,shared)
        pages[key] = {**page,"definition":digest}
    return versions,pages


def plan_card(plan,key):
    if key not in plan.get("sheet_templates",{}):
        return reference_card(plan,key)
    page=plan["sheet_templates"][key]
    if "definition" not in page: return issued_card(page)
    shared=plan["sheet_template_definitions"][page["definition"]]
    blob=json.dumps(shared,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()
    if hashlib.sha256(blob).hexdigest()!=page["definition"]:
        raise ValueError("当前图页引用与母版参数版本不一致")
    result={**shared,
            **{k:v for k,v in page.items() if k!="definition"}}
    if result["annotation_roles"]:
        result["annotation_roles"]={**result["annotation_roles"],"title":result["fields"]["title"]}
    return issued_card(result)


def series_positions(rows):
    groups = {}
    for row in rows:
        if row.get("series_id"):
            groups.setdefault((row.get("book",""),row["series_id"]), []).append(row)
    return {page_key(row):[i,len(group)] for group in groups.values() for i,row in enumerate(group,1)}


def check_series_title(title,position):
    expected=position.get("series_position")
    if not expected: return None
    suffix=re.search(r"[（(]\s*(\d+)\s*/\s*(\d+)\s*[）)]\s*$",title)
    found=[int(x) for x in suffix.groups()] if suffix else None
    body=title[:suffix.start()].rstrip() if suffix else title
    return {"status":"MATCH" if found==expected else "DIFFERENT","printed":found,
            "expected":expected,"suggested_title":title if found==expected else f"{body}（{expected[0]}/{expected[1]}）"}


def catalogue_positions(rows):
    positions = {}
    counts = {}
    used = set()
    for physical, row in enumerate(rows,1):
        key,book = page_key(row),row.get("book","")
        if key in positions: raise ValueError("目录需区分每张图页")
        ordinal=None
        if row.get("catalogue_numbered",True):
            ordinal=row.get("catalogue_ordinal",counts.get(book,0)+1)
            if type(ordinal) is not int or ordinal<1 or (book,ordinal) in used:
                raise ValueError("卷内显示序号须为可区分的正整数")
            counts[book]=ordinal
            used.add((book,ordinal))
        positions[key]={"book":book,"ordinal":ordinal,"pdf_order":physical}
    for key,series in series_positions(rows).items():
        positions[key]["series_position"]=series
    return positions


def catalogue_targets(rows):
    """Resolve the ordinary code/source-page references already used by project assembly."""
    result={s["sheet_id"]:set() for s in rows}
    unresolved={}
    for s in rows:
        key=s["sheet_id"]
        result[key].update(s.get("target_sheet_ids",()))
        for ref in s.get("references",()):
            code = ref["code"] if isinstance(ref,dict) else ref
            options = [row for row in rows if row["code"]==code]
            if not options and isinstance(code,str) and code.isdecimal():
                from index_paper import label
                codes=[r["code"] for r in rows]
                options=[r for r in rows if label(r["code"],codes,s["code"])==code]
            if isinstance(ref,dict):
                import ntpath
                options = [row for row in options if
                           ntpath.normcase(ntpath.normpath(row.get("source") or "."))==
                           ntpath.normcase(ntpath.normpath(ref.get("source") or ".")) and
                           row.get("source_page")==ref.get("source_page")]
            elif len(options)>1:
                options=[row for row in options if row.get("book")==s.get("book")]
            if len(options)==1:
                result[key].add(options[0]["sheet_id"])
            else:
                unresolved.setdefault(key,[]).append(ref)
    return result,unresolved


def link_delta(before, after):
    """Same stable ID within the two manifests; code and order have different consumers."""
    def by_id(rows):
        ids=[s.get("sheet_id") for s in rows]
        if any(not isinstance(v,str) or not v for v in ids) or len(set(ids))!=len(ids):
            raise ValueError("比较版本时每页需要唯一且跨版本稳定的 sheet_id")
        return {s["sheet_id"]:s for s in rows}
    old, new = by_id(before), by_id(after)
    pos0,pos1=catalogue_positions(before),catalogue_positions(after)
    links0,_=catalogue_targets(before)
    links1,unresolved=catalogue_targets(after)
    result=[]
    for key in dict.fromkeys([*old,*new]):
        a,b=old.get(key),new.get(key)
        changes=[]
        affected=set()
        if not a or not b:
            changes.append("增页" if b else "撤页")
            affected.update(("本页图签","目录","出图清单","PDF页序","指向本页的索引与分幅范围"))
        else:
            for field,places in (("code",("本页图签图号","目录图号","指向本页的索引与分幅范围","以图号命名的打印设置与文件")),
                    ("title",("本页图签题名","对应图位题名","目录题名","PDF书签")),
                    ("drawing_views",("图位题名与比例","图签比例","目录比例","相机与视口")),
                    ("series_position",("本系列图名 i/n","分幅索引","本页图签","目录题名")),
                    ("references",("本页出向索引","承接页"))):
                if a.get(field)!=b.get(field):
                    changes.append(field)
                    affected.update(places)
            if pos0[key].get("series_position")!=pos1[key].get("series_position") and "series_position" not in changes:
                changes.append("series_position")
                affected.update(("本系列图名 i/n","分幅索引","本页图签","目录题名"))
            if a.get("target_sheet_ids",[])!=b.get("target_sheet_ids",[]) and "references" not in changes:
                changes.append("references")
                affected.update(("本页出向索引","承接页"))
            if any(pos0[key][k]!=pos1[key][k] for k in ("ordinal","book","pdf_order")):
                changes.append("页序"); affected.update(("卷内目录序号","合订页位","PDF书签"))
        if key in unresolved:
            changes.append("悬空或不唯一的承接"); affected.add("核本页索引与现行目录")
        if changes:
            refs=[k for k,targets in links1.items() if key in targets]
            refs.extend(k for k,targets in links0.items() if k in new and key in targets)
            result.append({"sheet_id":key,"changes":changes,"check":sorted(affected),"unresolved_references":unresolved.get(key,[]),
                           "inbound_pages":sorted(set(refs)) if any(x in changes for x in ("code","撤页","增页","series_position")) else []})
    return result


def text_policy(sheet, card=None):
    """The project supplies the resolved slots in the sheet specification, before generation."""
    if card is None and sheet.get("family") and sheet.get("title"):
        return render_sheet(sheet)["text_policy"]
    symbols=sheet.get("approved_symbol_slots",{})
    if not isinstance(symbols,dict):raise ValueError("图例和符号须按实际图位声明")
    for slot,row in symbols.items():
        if not slot or not all(row.get(k) for k in ("role","native_type","layer","basis_ref")):
            raise ValueError("批准的图符须有角色、类型、有效归层和母样依据")
        ref=row["basis_ref"]
        if ref.get("kind") not in ("user_instruction","sheet_template","approved_sample") or not ref.get("location"):
            raise ValueError("图符依据未定位")
        path=Path(ref["path"])
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=ref.get("sha256"):
            raise ValueError("图符母样依据无法复核")
    slots=sheet.get("approved_text_slots", {})
    if not isinstance(slots,dict):
        raise ValueError("每个允许的新增文字或标注须有本幅唯一位置")
    source_hashes={}
    for key,row in slots.items():
        if not key or not isinstance(row,dict) or not all(isinstance(row.get(k),str) and row[k].strip()
                for k in ("text","native_type","basis","method")) or not isinstance(row.get("presentation"),dict) or not row["presentation"] or any(v is None for v in row["presentation"].values()):
            raise ValueError("图页文字位置须有准确内容、对象类型、来源和做法")
        if card is not None:
            roles,fields,notes=card
            allowed=set(roles.get("required_if_present",[])) | set(roles.get("optional",[]))
            role=row.get("role","")
            ref_kind=(row.get("basis_ref") or {}).get("kind")
            if role.startswith("note.") or role.startswith("field."):
                keyname=role.split(".",1)[1]
                value=(notes.get(keyname) or {}).get("text") if role.startswith("note.") else fields.get(keyname)
                if value is None or str(value)!=row["text"]:raise ValueError("文字不符本幅模板字段："+role)
            elif role in roles.get("forbidden",[]) or (role not in allowed and not (
                    role=="user_text" and ref_kind=="user_instruction" or
                    role=="sample_content" and ref_kind=="approved_sample")):
                raise ValueError("该图种未列此标注角色："+role)
        ref=row.get("basis_ref",{})
        if (ref.get("kind") not in ("sheet_template","approved_sample","user_instruction")
                or not ref.get("location") or not re.fullmatch(r"[0-9a-fA-F]{64}", str(ref.get("sha256","")))
                or not ref.get("path")):
            raise ValueError("文字位置须绑定图种模板、认可母样读回或用户指令的原文件、指纹及位置")
        path=Path(ref["path"])
        if path not in source_hashes:
            with path.open("rb") as stream: source_hashes[path]=hashlib.file_digest(stream,"sha256").hexdigest()
        if source_hashes[path]!=ref["sha256"].lower():
            raise ValueError("图幅文字依据已改变")
    return {"visibility_check":sheet.get("visibility_check"),"code":sheet["code"],"slots":slots,"symbol_slots":symbols,"require_symbols":bool(symbols or sheet.get("check_symbols")),"baseline":sheet.get("accepted_text_baseline"),
            "forbidden_text":list(sheet.get("withdrawn_text",[]))}


def bound_text_json(ref):
    if not isinstance(ref,dict) or not ref.get("path") or not ref.get("sha256"):
        raise ValueError("图面文字核对缺保存回执或指纹")
    raw=Path(ref["path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=ref["sha256"]:
        raise ValueError("图页文字回执已改变")
    return json.loads(raw)


def check_text_items(policy, items, *, saved_version=None):
    baseline={}
    if policy["baseline"]:
        base=bound_text_json(policy["baseline"])
        if base.get("code")!=policy["code"] or not base.get("complete") or not re.fullmatch(r"[0-9a-fA-F]{64}",str(base.get("drawing_sha256",""))):
            raise ValueError("保留文字须来自已认可的同图位版本")
        baseline={x["id"]:x for x in base["objects"]}
        if len(baseline)!=len(base["objects"]):raise ValueError("基准图有重复文字身份")
    slots=policy["slots"]; used=set(); seen=set(); extra=[]; small=[]
    floor=issue_standard()["minimum_mm"]
    if not isinstance(items,list):
        raise ValueError("需要本图位的实际文字对象")
    for item in items:
        key=item["id"]
        if not isinstance(key,str) or not key.strip() or key in seen:raise ValueError("图位文字对象身份缺失或重复")
        seen.add(key)
        old=baseline.get(key)
        # A sample's model-space Height is not its final paper height.
        # Only interpret an explicit, final body measurement here.
        style=item.get("presentation") or {}
        if "body_paper_mm" in style:
            h=style["body_paper_mm"]
            if type(h) not in (int,float) or not floor-1e-7<=h<float("inf"):
                small.append(key)
        if (item.get("text") in policy["forbidden_text"] or physical_annotation_role(item) in (policy.get("visibility_check") or {}).get("excluded",())):
            extra.append(key);continue
        if old and old.get("native_type") and isinstance(old.get("text"),str) and old.get("presentation") and not (item.get("slot") in slots) and all(old.get(k)==item.get(k) for k in ("native_type","text","slot","presentation")):
            continue
        slot=item.get("slot"); rule=slots.get(slot)
        if (not rule or slot in used or (rule["text"],rule["native_type"])!=(item.get("text"),item.get("native_type"))):
            extra.append(key);continue
        if any((item.get("presentation") or {}).get(k)!=v for k,v in rule["presentation"].items()):
            extra.append(key);continue
        used.add(slot)
    missing=sorted(k for k,v in slots.items() if v.get("required") and k not in used)
    return {"status":"UNLISTED_TEXT" if extra else "MISSING_REQUIRED_TEXT" if missing else "BELOW_HEIGHT" if small else "MATCH","undersized":small,"unlisted_objects":extra,"missing_slots":missing,
            "objects_checked":len(seen),"drawing_sha256":saved_version}


def check_symbols(policy,rows, *, saved=False):
    """Only semantic sheet symbols (legends, north, navigation) in the declared scope."""
    slots=policy.get("symbol_slots",{});used=set();seen=set();bad=[]
    for row in rows:
        ident=row["id"];slot=row.get("slot");rule=slots.get(slot)
        if not ident or ident in seen:raise ValueError("图符清单有重复或缺失身份")
        seen.add(ident)
        if not rule or slot in used or any(row.get(k)!=rule[k] for k in ("role","native_type","layer")):
            bad.append(ident);continue
        if saved and rule["role"]=="north" and rule["native_type"]=="TDbSymbNorthThumb":
            # These are the top-level entities at this symbol slot; exploded display children stay on the root.
            roots=row.get("north_elements",[])
            if (len(roots)!=1 or roots[0].get("rx")!=rule["native_type"] or roots[0].get("layer")!=rule["layer"]
                    or str(roots[0].get("h","")).upper()!=str(row.get("handle",ident)).upper()):
                bad.append(ident);continue
        if any(row.get("presentation",{}).get(k)!=v for k,v in rule.get("presentation",{}).items()):
            bad.append(ident);continue
        used.add(slot)
    missing=sorted(k for k,r in slots.items() if r.get("required") and k not in used)
    return {"status":"SYMBOL_SCOPE_MISMATCH" if bad or missing else "MATCH","unlisted_symbols":bad,"missing_symbols":missing}


def physical_annotation_role(row):
    native=row.get("native_type",row.get("rx"))
    if native=="TDbSymbCoord":return "coordinate"
    if native in ("AcDbRadialDimension","AcDbRadialDimensionLarge"):return "radius"
    return row.get("role")


def visibility_role_result(policy, observation, version):
    """Apply an explicit sheet-specific zero-visible instruction to both display and plotted evidence."""
    scope=policy.get("visibility_check")
    if not scope:return {"status":"NOT_REQUESTED"}
    banned=set(scope["excluded"]); keep=set(scope.get("preserve",()))
    if banned & keep:raise ValueError("角色同时要求清退与保留")
    evidence=observation.get("visibility_observations",{})
    issues=[]
    hashes=[]; expected_by_channel=[]
    for channel in ("screen","plot"):
        ref=evidence.get(channel)
        if not ref:
            issues.append([channel,"missing_view"]);continue
        packet=bound_text_json(ref)
        if (packet.get("channel")!=channel or packet.get("code")!=policy["code"]
            or packet.get("drawing_sha256")!=version or packet.get("complete") is not True or
            any(packet.get(k)!=scope[k] for k in ("layout","viewport","named_view"))):
            issues.append([channel,"wrong_version_or_view"]);continue
        artifact=packet.get("artifact",{})
        if not artifact.get("path") or not artifact.get("sha256"):issues.append([channel,"missing_capture"]);continue
        path=Path(artifact["path"])
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=artifact["sha256"]:
            issues.append([channel,"capture_changed"]);continue
        if channel=="screen":
            from cad_canvas_evidence import canvas_has_drawing
            try:
                rect=tuple(packet.get("canvas_box_px",()))
                if not rect and packet.get("capture_kind")!="canvas":
                    issues.append([channel,"canvas_extent_unverified"]);continue
                if not canvas_has_drawing(str(path),artifact["sha256"],rect):
                    issues.append([channel,"blank_canvas"]);continue
            except (OSError,ValueError,TypeError):
                issues.append([channel,"canvas_unreadable"]);continue
        hashes.append(artifact["sha256"])
        marks=packet.get("visible_marks")
        if not isinstance(marks,list) or any(not isinstance(m,dict) or not m.get("role") or not m.get("id") for m in marks):
            issues.append([channel,"incomplete_visible_marks"]);continue
        for m in marks:
            role=physical_annotation_role(m)
            if role in banned:issues.append([channel,"forbidden_mark",role,m["id"]])
        required=packet.get("required_visible")
        if not isinstance(required,dict) or set(required)!=keep:
            issues.append([channel,"missing_retained_scope"]);continue
        expected_by_channel.append(required)
        seen={(physical_annotation_role(m),m["id"]) for m in marks}
        for role,ids in required.items():
            if not isinstance(ids,list) or not ids:issues.append([channel,"no_retained_witness",role]);continue
            for ident in ids:
                if (role,ident) not in seen:issues.append([channel,"retained_mark_missing",role,ident])
    if len(expected_by_channel)==2 and any(set(expected_by_channel[0][role])!=set(expected_by_channel[1][role]) for role in keep if isinstance(expected_by_channel[0][role],list) and isinstance(expected_by_channel[1][role],list)):issues.append(["screen/plot","retained_scope_changed"])
    if len(hashes)==2 and hashes[0]==hashes[1]:issues.append(["screen/plot","same_capture"])
    return {"status":"VISIBILITY_NOT_VERIFIED" if issues else "MATCH","issues":issues}


def saved_text_result(policy, ref, version):
    if not re.fullmatch(r"[0-9a-fA-F]{64}", str(version)):
        raise ValueError("缺少待核保存稿指纹")
    obs=bound_text_json(ref)
    if (obs.get("drawing_sha256")!=version or obs.get("code")!=policy["code"] or obs.get("complete") is not True):
        raise ValueError("需同一保存版、同图位的完整文字读回")
    result=check_text_items(policy,obs["objects"],saved_version=version)
    if policy.get("require_symbols") or "symbols" in obs:
        if obs.get("symbol_scope_complete") is not True or not isinstance(obs.get("symbols"),list):
            raise ValueError("该图幅图例、指北针与导航符号须核实际可见集合")
        symbols=check_symbols(policy,obs["symbols"],saved=True)
        result["symbol_result"]=symbols
        if symbols["status"]!="MATCH":result["status"]="SYMBOL_SCOPE_MISMATCH"
    if policy.get("visibility_check"):
        result["visibility"]=visibility_role_result(policy,obs,version)
        if result["visibility"]["status"]!="MATCH":result["status"]="VISIBILITY_NOT_VERIFIED"
    if "viewport_text" in obs:
        height=height_review({"fields":{"code":policy["code"]}},dict(obs,dwg_sha256=version))
        result["height_review"]=height
        if height["status"]!="HEIGHT_ONLY_OK" and result["status"]=="MATCH":
            result["status"]="BELOW_HEIGHT" if height["status"]=="LOW" else "HEIGHT_NOT_VERIFIED"
    return result


def audit(sheet, expected, observation):
    """Compare selected same-version readbacks, or the entire declared field set."""
    if not re.fullmatch(r"[0-9a-fA-F]{64}", str(observation.get("dwg_sha256",""))) or not observation.get("source"):
        raise ValueError("读回需给保存版本和图幅证据来源")
    if observation.get("sheet_id")!=expected["id"]:
        raise ValueError("读回的图页不符")
    if sheet.get("drawing_sha256") and sheet["drawing_sha256"].lower()!=observation["dwg_sha256"].lower():
        raise ValueError("读回与指定保存版本不一致")
    desired=dict(expected["fields"])
    desired.update({"catalogue."+k:v for k,v in expected.get("catalogue",{}).items()})
    if expected.get("paper_mm"): desired["paper_mm"]=expected["paper_mm"]
    desired.update({"note."+k:v["text"] for k,v in expected["notes"].items()})
    for i,v in enumerate(expected["drawing_views"]):
        desired.update({f"view.{i}.title":v["title"],f"view.{i}.scale":v["scale"]})
        desired.update({f"view.{i}.note.{key}":note["text"] for key,note in v.get("notes",{}).items()})
    if expected["stroke"]:
        for k,v in expected["stroke"].items():
            if k in ("layer","space","entity_linetype","entity_lineweight","geometric_width_model","geometric_width_paper_mm","pattern","entity_ltscale","ltscale","psltscale"):
                desired["stroke."+k]=v
    limited="scope" in observation
    names=observation["scope"] if limited else list(desired)
    if not isinstance(names,list) or not names or set(names)-desired.keys(): raise ValueError("读回范围为空或未登记")
    actual=observation.get("readback",{})
    missing=[]; mismatched=[]
    for k in names:
        if k not in actual or desired[k] is None: missing.append(k)
        elif k in ("stage","discipline") or not isinstance(desired[k],str):
            if actual[k]!=desired[k]: mismatched.append(k)
        elif normalized(actual[k])!=normalized(desired[k]): mismatched.append(k)
    text_result=(saved_text_result(text_policy(sheet),observation["text_inventory"],observation["dwg_sha256"])
                 if "text_inventory" in observation else {"status":"NOT_CHECKED"})
    height=height_review(expected,observation)
    if height["status"]=="NOT_CHECKED" and text_result.get("height_review"):
        height=text_result["height_review"]
    return {"height_review":height,"formal_pass":False,"text_result":text_result,"status":"DIFFERENT" if height["status"]=="LOW" or mismatched or text_result["status"] in ("UNLISTED_TEXT","MISSING_REQUIRED_TEXT","SYMBOL_SCOPE_MISMATCH","VISIBILITY_NOT_VERIFIED","BELOW_HEIGHT","HEIGHT_NOT_VERIFIED") else "MISSING_EVIDENCE" if missing or height["status"] in ("VERSION_MISMATCH","UNVERIFIED") else "SAMPLED_FIELDS_MATCH" if limited else "DECLARED_FIELDS_MATCH",
            "checked":len(names),"missing":missing,"different":mismatched, "scope":names}


def template_request(request):
    if "proposed_symbols" in request:
        policy=text_policy(request["sheet"]);symbols=check_symbols(policy,request["proposed_symbols"])
        if "proposed_text" in request:
            texts=check_text_items(policy,request["proposed_text"])
            return {"status":"MATCH" if texts["status"]==symbols["status"]=="MATCH" else "CONTENT_SCOPE_MISMATCH","text_result":texts,"symbol_result":symbols}
        return symbols
    if "proposed_text" in request:
        return check_text_items(text_policy(request["sheet"]),request["proposed_text"])
    if "saved_text" in request:
        return saved_text_result(text_policy(request["sheet"]),request["saved_text"],request["sheet"]["drawing_sha256"])
    if "before" in request or "after" in request:
        return {"changes":link_delta(request["before"],request["after"])}
    sheet=request["sheet"]
    result=render_sheet(sheet,request.get("project"))
    if "catalogue" in request:
        positions=catalogue_positions(request["catalogue"])
        match=next((row for row in request["catalogue"] if page_key(row)==result["id"]),None)
        if not match or any(match.get(k)!=sheet.get(k) for k in ("title","code")):
            raise ValueError("本页图名与图号应来自当前目录")
        result["catalogue"]=positions[result["id"]]
        result["series_title"]=check_series_title(sheet["title"],result["catalogue"])
    return {"sheet":result,**({"readback":audit(sheet,result,request["observation"])} if "observation" in request else {})}
