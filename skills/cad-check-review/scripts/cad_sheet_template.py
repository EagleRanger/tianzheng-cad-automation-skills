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
            sub.update(notes=details["notes"],annotation_roles=details["annotation_roles"],
                       needs_basis=[k for k in details["needs_basis"] if k!="frame_profile"])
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
    return {"id":page_key(sheet),"family":family,"frame_profile":frame_key,"frame":frame,"fields":fields,
            "paper_mm":sheet.get("paper_mm") or (frame.get("paper_mm") if frame else None),
            "content":definition["content"],"conditional":definition["conditional"],"check":definition["check"],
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
    page=plan["sheet_templates"][key]
    if "definition" not in page: return page
    shared=plan["sheet_template_definitions"][page["definition"]]
    blob=json.dumps(shared,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()
    if hashlib.sha256(blob).hexdigest()!=page["definition"]:
        raise ValueError("当前图页引用与母版参数版本不一致")
    result={**shared,
            **{k:v for k,v in page.items() if k!="definition"}}
    if result["annotation_roles"]:
        result["annotation_roles"]={**result["annotation_roles"],"title":result["fields"]["title"]}
    return result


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
    return {"status":"DIFFERENT" if mismatched else "MISSING_EVIDENCE" if missing else "SAMPLED_FIELDS_MATCH" if limited else "DECLARED_FIELDS_MATCH",
            "checked":len(names),"missing":missing,"different":mismatched, "scope":names}


def template_request(request):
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
