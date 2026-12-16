"""Resolve existing CAD experience by object/work stage. Read-only; no CAD calls."""
from __future__ import annotations

import argparse
from functools import lru_cache
import hashlib
import json
import os
import re
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[2]
INDEX_PATH = Path(__file__).resolve().parents[1] / "references/cad-method-index.json"


def library_root(index, skill_root=SKILL_ROOT):
    """Use the current host binding or resolve the portable sibling library."""
    value = os.environ.get("CAD_AUTOMATION_ROOT") or index["library_root"]
    if value.startswith("@skills/"):
        return skill_root / value[len("@skills/"):]
    return Path(value).expanduser()


def expand_path(value, index, skill_root=SKILL_ROOT):
    if value.startswith("@skills/"):
        return skill_root / value[len("@skills/"):]
    if value.startswith("@library/"):
        return library_root(index, skill_root) / value[len("@library/"):]
    return Path(value)


def _matched_recipes(item, query):
    # Match within one requirement/line; unrelated steps cannot supply each other's terms.
    for spec in item.get("first_use", ()):
        for line in re.split(r"[。；;\n]", query.casefold()):
            if any(term.casefold() in line for term in spec.get("unless", ())):
                continue
            if all(any(term.casefold() in line for term in alternatives) for alternatives in spec["when"]):
                yield spec
                break


def t3_composite_method(role, skill_root=SKILL_ROOT):
    """Read the common parent-object contract and just the requested role's steps."""
    headings = {"execution": "执行", "review": "独立校审"}
    if role not in headings:
        raise ValueError("T3 role must be execution or review")
    source = skill_root / "cad-check-review/references/t3-composite-annotation.md"
    raw = source.read_bytes()
    sections = {}
    current = None
    for line in raw.decode("utf-8-sig").splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            if current in sections:
                raise ValueError(f"Duplicate T3 method section: {current}")
            sections[current] = []
        elif current is not None and line.startswith("- "):
            sections[current].append(line[2:])
    required = ("源对象与交付范围", headings[role])
    if not all(sections.get(title) for title in required):
        raise ValueError("T3 common or role instructions missing")
    result = {"scene": "t3_composite_annotation", "role": role, "source": str(source),
            "instructions": [step for title in required for step in sections[title]],
            "sha256": hashlib.sha256(raw).hexdigest()}
    result["registered_modules"] = []
    try:
        index = json.loads((source.parent / "cad-method-index.json").read_bytes())
        library = library_root(index, skill_root)
        project = json.loads((library / "config/project_execution_index.json").read_bytes())
        catalog = json.loads((library / project["component_registry"]).read_bytes())
        active = set(catalog["component_selection_policy"]["active_reusable_component_ids"])
        for row in catalog["components"]:
            if (row["id"] not in active or row["status"] != "verified"
                    or row.get("method_recall", {}).get("scene") != result["scene"]):
                continue
            entry = library / row["entry"]
            data = entry.read_bytes()
            if hashlib.sha256(data).hexdigest() != row["entry_sha256"].lower():
                raise ValueError("T3 module descriptor fingerprint differs from the current catalog")
            spec = json.loads(data)
            if (spec["id"], spec["version"]) != (row["id"], row["version"]):
                raise ValueError("T3 module version differs from the current catalog")
            result["registered_modules"].append({
                "id": spec["id"], "version": spec["version"], "descriptor": str(entry),
                "package": str(entry.parent / spec["package"]["file"]),
                "backend": spec["runtime"]["backend"], "host_entry": spec["runtime"]["host_entry"],
                "command": spec["runtime"]["native_command"],
            })
    except (OSError, ValueError, KeyError) as error:
        result["registered_modules"] = []
        result["module_read_error"] = str(error)
    return result


def model_work_policy(skill_root=SKILL_ROOT):
    path = skill_root / "cad-check-review/references/construction-drawing-workflow.md"
    anchor = "cad-model-work"
    reference = f"{path}#{anchor}"
    try:
        section = path.read_text(encoding="utf-8-sig").split(f'<a id="{anchor}"></a>', 1)[1]
        summary = next(line.removeprefix("**执行约束。** ") for line in section.splitlines()
                       if line.startswith("**执行约束。** "))
    except (OSError, IndexError, StopIteration):
        return {"reference": reference, "source_error": "Model work guidance unavailable"}
    return {"reference": reference, "instruction": summary}


def _method_lines(path, cache):
    if path not in cache:
        cache[path]=path.read_text(encoding="utf-8-sig").splitlines()
    return cache[path]


def first_operation_methods(index, task_text, skill_root=SKILL_ROOT, *, include_model_work=True, modules=None, method_ids=None, source_lines=None):
    """Only actionable paragraphs for the current object, with provenance and revision."""
    selected, seen = [], set()
    cache = {} if source_lines is None else source_lines
    for module, item in index["modules"].items():
        if modules is not None and module not in modules:
            continue
        recipes = (_matched_recipes(item, task_text) if method_ids is None else
                   (spec for spec in item.get("first_use", ()) if spec["id"] in method_ids))
        for spec in recipes:
            path = expand_path(spec["source"], index, skill_root)
            identity = (path, spec["paragraph"])
            if identity in seen:
                continue
            seen.add(identity)
            row = {"module":module, "method":spec["id"], "source":str(path)}
            if spec.get("implementation_entries"):
                row["implementations"] = [
                    dict(record,path=str(expand_path(record["path"],index,skill_root)))
                    for record in item.get("implementations", ()) if record.get("entry") in spec["implementation_entries"]]
            if spec.get("coverage"):
                row["coverage"]=spec["coverage"]
            if spec.get("condition"):
                row["condition"] = spec["condition"]
            if spec.get("receiver_requirement"):
                row["receiver_requirement"] = spec["receiver_requirement"]
            try:
                found = [(i,line) for i,line in enumerate(_method_lines(path,cache),1) if line.startswith(spec["paragraph"])]
                if len(found) != 1:
                    raise ValueError("method paragraph missing or ambiguous")
                n, line = found[0]
                row.update(line=n, instruction=line, sha256=hashlib.sha256(line.encode()).hexdigest())
            except (OSError, ValueError) as exc:
                row["source_error"] = str(exc)
            selected.append(row)
    first_callable = next((row for row in selected if row.get("implementations") and row.get("instruction")), None)
    if include_model_work and first_callable is not None:
        first_callable["model_work"] = model_work_policy(skill_root)
    return selected


def locate_method(index, key, skill_root=SKILL_ROOT):
    """Resolve a sender's portable module/method key against this receiver's installed files."""
    module, sep, ident = key.partition("/")
    if not sep:
        ident, module = module, None
    modules={module} if module is not None else None
    rows=first_operation_methods(index,"",skill_root,modules=modules,method_ids={ident},include_model_work=False)
    if not rows:
        return {"status":"METHOD_NOT_INDEXED","key":key,"methods":[]}
    for row in rows:
        module=index["modules"][row["module"]]
        spec=next(v for v in module["first_use"] if v["id"]==row["method"])
        entries=set(spec.get("implementation_entries",()))
        absent=entries-{v.get("entry") for v in row.get("implementations",[])}
        if absent:
            row.update(availability="IMPLEMENTATION_NOT_REGISTERED",missing_entries=sorted(absent))
            continue
        path=Path(row["source"])
        if row.get("source_error"):
            row["availability"]="SOURCE_MISSING" if not path.is_file() else "SOURCE_UNREADABLE_OR_ANCHOR_CHANGED"
        else:
            unavailable=[v["path"] for v in row.get("implementations",[]) if not Path(v["path"]).is_file()]
            row["availability"]="IMPLEMENTATION_MISSING" if unavailable else "READY"
            if unavailable: row["missing_implementations"]=unavailable
    if any(row["availability"]!="READY" for row in rows):
        return {"status":"METHOD_RESOURCE_GAP","key":key,"methods":rows}
    # Use portable references in the key; a relocated installation can contain identical bytes.
    revisions=[]
    for row in rows:
        item=index["modules"][row["module"]]
        spec=next(s for s in item["first_use"] if s["id"]==row["method"])
        sources=[spec["source"]]+[r["path"] for r in item.get("implementations",())
                                  if r.get("entry") in spec.get("implementation_entries",())]
        digests={}
        for ref in sources:
            path=expand_path(ref,index,skill_root)
            stat=path.stat()
            digests[ref]=_implementation_digest(path,stat.st_mtime_ns,stat.st_size)
        revisions.append([row["module"],spec,digests])
    method_key=hashlib.sha256(json.dumps(revisions,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    return {"status":"METHOD_READY","key":key,"method_key":method_key,"methods":rows}


@lru_cache(maxsize=1)
def _current_index(path, mtime_ns, size):
    return json.loads(path.read_bytes())


@lru_cache(maxsize=128)
def _implementation_digest(path, mtime_ns, size):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def implementation_versions(index, modules, ids):
    versions = {}
    for key in modules:
        item = index["modules"][key]
        entries = {entry for recipe in item.get("first_use", []) if recipe["id"] in ids
                   for entry in recipe.get("implementation_entries", [])}
        for implementation in item.get("implementations", []):
            ref = implementation["path"]
            if implementation.get("entry") not in entries or ref in versions:
                continue
            path = expand_path(ref,index)
            try:
                info = path.stat()
                versions[ref] = _implementation_digest(path, info.st_mtime_ns, info.st_size)
            except OSError:
                versions[ref] = None
    return versions


def planned_methods(index, step, query=""):
    modules = step.get("modules") or ([step["module"]] if step.get("module") else [])
    ids = step.get("method_ids", [])
    hints = first_operation_methods(index, query, modules=set(modules),
                                    method_ids=ids if "method_baseline" in step or ids else None)
    found = {row["method"]:row.get("sha256") for row in hints if row.get("instruction")}
    missing = sorted(set(ids) - found.keys())
    changed = sorted(key for key, old in (step.get("method_baseline") or {}).items()
                     if key in found and found[key] != old)
    if step.get("procedure_module"):
        procedures = operation_steps(index, [step["procedure_module"]])
        phases = {key:text for proc in procedures for key,text in zip(proc.get("step_ids",()), proc["steps"])}
        if phases.get(step["phase"]) != step.get("procedure_text"):
            changed.append(step["phase"])
    if "implementation_baseline" in step:
        expected = step["implementation_baseline"]
        current = implementation_versions(index, modules, ids)
        missing.extend(ref for ref in expected if not current.get(ref))
        changed.extend(ref for ref in current if current[ref] and current[ref] != expected.get(ref))
    return hints, missing, changed


def current_operation_methods(task_text, *, modules=None):
    """Compact method intake; a missing local resource is reported without changing the task."""
    try:
        info = INDEX_PATH.stat()
        return first_operation_methods(_current_index(INDEX_PATH, info.st_mtime_ns, info.st_size), task_text, modules=modules)
    except (OSError, ValueError) as exc:
        return [{"source":str(INDEX_PATH), "source_error":str(exc)}]


def match_modules(index, query):
    query = query.strip().casefold()
    ranked = []
    for key, item in index["modules"].items():
        hits = [tag for tag in dict.fromkeys([*item["tags"], *item.get("scenarios", ())]) if tag.casefold() in query]
        recipes = list(_matched_recipes(item, query))
        score = sum(len(tag) for tag in hits)
        if recipes:
            # Specific compound evidence should beat a lone generic word such as 文字.
            score += max(sum(max(len(t) for t in group if t.casefold() in query)
                             for group in rule["when"]) for rule in recipes)
            hits.extend(rule["id"] for rule in recipes)
        if score:
            ranked.append((score, key, hits))
    ranked.sort(key=lambda row: (-row[0], row[1]))
    return [{"module": key, "score": score, "matched_terms": hits}
            for score, key, hits in ranked]


def operation_steps(index, keys, skill_root=SKILL_ROOT, *, source_lines=None):
    """Read the numbered work sequence in the selected Skill."""
    procedures = []
    for key in keys:
        module = index["modules"][key]
        if "procedure" not in module:
            continue
        spec = module["procedure"]
        path = expand_path(spec.get("source", module["skill"]), index, skill_root)
        anchor = spec["anchor"]
        content = path.read_text(encoding="utf-8-sig") if source_lines is None else "\n".join(_method_lines(path,source_lines))
        raw = content.split(f'<a id="{anchor}"></a>', 1)[1].lstrip()
        section = raw.split("\n## ", 1)[0]
        if section.splitlines()[0] != "## " + spec["section"]:
            raise ValueError(f"Operation heading changed: {path}#{anchor}")
        steps = re.findall(r"^\d+\. (.+)$", section, re.MULTILINE)
        if not steps:
            raise ValueError(f"Missing operation steps: {path}#{anchor}")
        procedure = {"module": key, "reference": f"{path}#{anchor}", "steps": steps}
        if "step_ids" in spec:
            ids = spec["step_ids"]
            if len(ids) != len(steps) or len(set(ids)) != len(steps):
                raise ValueError(f"工序 ID 与正文步骤不对应: {path}#{anchor}")
            procedure["step_ids"] = ids
        procedures.append(procedure)
    return procedures


def _annotation_stage(index):
    return next((stage for stage in index.get("workflow", ()) if stage["id"] == "annotations"), {})


def _annotation_excerpt(source, index, skill_root):
    path = expand_path(source["path"], index, skill_root)
    text = path.read_text(encoding="utf-8-sig")
    after = text.split('<a id="' + source["anchor"] + '"></a>', 1)[1].lstrip()
    section = re.split(r'\n(?:<a id="[^"]+"></a>\s*)?## ', after, maxsplit=1)[0].rstrip() + "\n"
    if section.splitlines()[0] != "## " + source["section"]:
        raise ValueError("Shared annotation section heading changed: " + str(path))
    prefix = re.compile(r"^\d+\. \*\*[^*]+\*\*：")
    instructions = [prefix.sub("", line.split(" <!-- shared -->", 1)[0])
                    for line in section.splitlines() if prefix.match(line) and " <!-- shared -->" in line]
    if not instructions:
        raise ValueError("Shared annotation instructions missing: " + str(path))
    return {"reference": str(path) + "#" + source["anchor"], "section": source["section"],
            "section_sha256": hashlib.sha256(section.encode("utf-8")).hexdigest(),
            "instructions": instructions, "text": section}


def resolve_modules(index, keys, skill_root=SKILL_ROOT):
    """Resolve typed methods together, sharing a single read of their common section."""
    keys = list(dict.fromkeys(keys))
    result = {"routes": [_resolve_typed(index, key, skill_root) for key in keys]}
    stage = _annotation_stage(index)
    applicable = set(stage.get("modules", ())) | set(stage.get("related_modules", ()))
    selected = [key for key in keys if key in applicable]
    if stage.get("common_source") and selected:
        source = stage["common_source"]
        try:
            common = _annotation_excerpt(source, index, skill_root)
            common["full_guide_args"] = ["--annotation-guide", *selected]
            common["model_work"] = model_work_policy(skill_root)
            common["resolver_path"] = str(Path(__file__).resolve())
            common["use"] = "新项目、首次采用、母样或规则变化时读取完整方法，后续按同版复用。"
            result["annotation_common"] = common
        except (OSError, IndexError, ValueError) as exc:
            reference = str(expand_path(source["path"], index, skill_root)) + "#" + source["anchor"]
            for route in result["routes"]:
                if route["module"] in applicable:
                    route["missing_paths"].append(reference)
                    route.update(status="METHOD_PATH_GAPS", annotation_source_error=str(exc))
    return result


def resolve_module(index, key, skill_root=SKILL_ROOT):
    result = resolve_modules(index, [key], skill_root)
    route = result["routes"][0]
    procedures = operation_steps(index, [key], skill_root)
    if procedures:
        route["procedure"] = procedures[0]
    if "annotation_common" in result:
        route["annotation_common"] = {k: v for k, v in result["annotation_common"].items() if k != "text"}
    return route


def _resolve_typed(index, key, skill_root):
    item = index["modules"][key]
    skill = expand_path(item["skill"], index, skill_root)
    sources = []
    for record in item.get("sources", []):
        path = expand_path(record["path"], index, skill_root)
        sources.append({**record, "path": str(path), "exists": path.is_file()})
    implementations = []
    for record in item.get("implementations", []):
        path = expand_path(record["path"], index, skill_root)
        implementations.append({**record, "path": str(path), "exists": path.is_file(),
                                "direct_execution_allowed": False})
    missing = ([str(skill)] if not skill.is_file() else []) + [
        row["path"] for row in sources + implementations if not row["exists"]]
    return {
        "module": key, "label": item["label"], "scenarios": item.get("scenarios", []),
        **({"parent_method": item["parent_method"]} if "parent_method" in item else {}),
        "status": "READ_REQUIRED" if not missing else "METHOD_PATH_GAPS",
        "skill_path": str(skill), "sources": sources, "implementations": implementations,
        **({"vector_contract": item["vector_contract"]} if "vector_contract" in item else {}),
        "required_current_facts": item["required_current_facts"],
        "acceptance": item["acceptance"], "missing_paths": missing,
        "runtime_authorization": False, "current_drawing_accepted": False,
    }


def annotation_guide(index, keys=None, skill_root=SKILL_ROOT):
    """Return maintained, readable instructions and formula sources for first adoption."""
    stage = _annotation_stage(index)
    allowed = [*stage["modules"], *stage.get("related_modules", ())]
    keys = list(dict.fromkeys(keys or allowed))
    unknown = set(keys) - set(allowed)
    if unknown:
        raise ValueError("Unknown annotation guide: " + ", ".join(sorted(unknown)))
    parents = [index["modules"][k]["parent_method"] for k in keys if "parent_method" in index["modules"][k]]
    keys = list(dict.fromkeys([*keys, *parents]))
    result = resolve_modules(index, keys, skill_root)
    resources = {}
    def collect(value, role, inline=False):
        path = expand_path(value, index, skill_root)
        name = str(path)
        if name not in resources:
            resources[name] = {"path": name, "roles": [], "exists": path.is_file()}
        row = resources[name]
        if role not in row["roles"]:
            row["roles"].append(role)
        if inline and row["exists"] and "content" not in row:
            row["content"] = path.read_text(encoding="utf-8-sig")
        return row

    for source in stage["guide_sources"]:
        collect(source["path"], source["role"], source["path"].endswith(("annotation-control.md", "joint-annotation-layout.md")))
    for route in result["routes"]:
        collect(route["skill_path"], route["module"], True)
        for source in route["sources"]:
            collect(source["path"], route["module"])
    if "annotation_common" in result:
        result["annotation_common"].pop("text", None)
    result["materials"] = list(resources.values())
    gaps = [path for path, row in resources.items() if not row["exists"]]
    result["status"] = ("METHOD_PATH_GAPS" if gaps or any(route["missing_paths"] for route in result["routes"])
                        else "METHODS_AVAILABLE")
    result["missing_sources"] = gaps
    return result


def scenario_catalog(index):
    """Project the existing method index into a scenario-first lookup."""
    stage_by_key = {key: stage["id"] for stage in index["workflow"] for key in stage["modules"]}
    return [{"module": key, "label": item["label"], "stage": stage_by_key.get(key, "按需调用"),
             "when": item["scenarios"], "project_inputs": item["required_current_facts"],
             "acceptance": item["acceptance"], "skill": str(expand_path(item["skill"], index)),
             "parent_method": item.get("parent_method")}
            for key, item in index["modules"].items()]


def short_directory(index):
    stage_titles={"inputs":"起稿","base":"底图与几何","regions":"区域","sheet_style":"图幅",
                  "annotations":"标注","reconciliation":"核量与联动","major_review":"独审","deliver":"交付"}
    modules=index["modules"]
    stages=[(stage_titles.get(row["id"],row["id"]),row["modules"]) for row in index["workflow"]]
    assigned={key for _,keys in stages for key in keys}
    stages.append(("按需专项",[k for k in modules if k not in assigned]))
    return [{"stage":title,"modules":{k:(modules[k].get("tags") or [modules[k]["label"]])[0] for k in keys}}
            for title,keys in stages if keys]


@lru_cache(maxsize=3)
def _sheet_data(template_path, template_stamp, recipe_path, recipe_stamp):
    return json.loads(template_path.read_bytes()),json.loads(recipe_path.read_bytes())


def sheet_documents(skill_root=SKILL_ROOT):
    template=skill_root/"cad-layout-sheet/references/sheet-frame-templates.json"
    recipes=skill_root/"cad-check-review/references/cad-project-assembly.json"
    return _sheet_data(template,template.stat().st_mtime_ns,recipes,recipes.stat().st_mtime_ns)


def sheet_candidates(query, skill_root=SKILL_ROOT):
    templates,recipes=sheet_documents(skill_root)
    words="".join(query.casefold().split())
    hits=[]
    for key, row in templates["families"].items():
        if words==key: return [key]
        aliases={row["title"],recipes["operations"][key]["title"],*row.get("first_sheet",{}).get("aliases",())}
        aliases.update(n for n,k in recipes["family_aliases"].items() if k==key)
        for name in aliases:
            term="".join(name.casefold().split())
            start=words.find(term)
            while term and start>=0:
                hits.append((start,start+len(term),key))
                start=words.find(term,start+len(term))
    # Discard shorter embedded titles, but retain separate requested sheets as separate choices.
    # A planting navigation sheet carries coverage frames; its discipline does not add planting labels.
    for name in ("种植分幅索引图","绿化分幅索引图"):
        if name in words:
            start=words.index(name);end=start+len(name)
            hits=[h for h in hits if not (start<=h[0] and h[1]<=end)]
            hits.append((start,end,"division"))
    return list(dict.fromkeys(k for a,b,k in sorted(hits)
                if not any(c<=a and b<=d and (a,b)!=(c,d) for c,d,_ in hits)))


def sheet_guide(index, query, skill_root=SKILL_ROOT, practice=None):
    found=sheet_candidates(query,skill_root)
    if len(found)!=1:
        return {"status":"CHOOSE_SHEET_TYPE" if found else "SHEET_TYPE_UNKNOWN","families":found,
                "catalogue":list(sheet_documents(skill_root)[0]["families"])}
    key=found[0]
    templates,recipes=sheet_documents(skill_root)
    spec=templates["families"][key];procedure=recipes["operations"][key];first=spec["first_sheet"]
    groups={k:recipes["practice_groups"][k] for k in dict.fromkeys([*procedure.get("practice_groups",[]),*recipes.get("common_practice_groups",[])])}
    if practice:
        if practice not in groups:
            return {"status":"PRACTICE_NOT_APPLICABLE","family":key,"available":list(groups)}
        g=groups[practice]
        methods=[locate_method(index,ref,skill_root) for ref in g["methods"]]
        missing=[m["key"] for m in methods if m["status"]!="METHOD_READY"]
        return {"status":"METHOD_RESOURCE_GAP" if missing else "PRACTICE_GUIDE","family":key,"practice":practice,
                "when":g["when"],"counterexample":g["counterexample"],"missing":missing,"methods":methods}
    refs=[m+"/"+method for method in procedure.get("method_ids",[]) for m in procedure.get("modules",[procedure["module"]])
          if any(r["id"]==method for r in index["modules"][m].get("first_use",()))]
    stages=([{"phase":phase,"methods":v["method_ids"]} for phase,v in recipes["dimension_phases"].items()] if key=="dimensions" else [])
    return {"status":"SHEET_GUIDE","family":key,"title":spec["title"],"first_input":first["start"],
            "practices":{k:v["title"] for k,v in groups.items()},"draw":first["draw"],"order":procedure["actions"],"content":spec["content"],"conditional":spec["conditional"],
            "check":first["check"],"steps_by_phase":stages,"method_ids":refs,"modules":procedure.get("modules",[procedure["module"]]),
            "reference":"选本项目认可的同图种、同角色、同尺度成图。未给出可核母样时，标明待取母样及位置。",
            "sample_evidence":templates.get("portable_sample_evidence"),"professional_input_required":key=="specialty",
            "next":"按当前阶段用 --method-id 模块/方法；用 --sheet-template 核本幅输入与允许内容。"}

def practice_brief(result):
    """Retain each rule and its conditions; share repeated locations, tools and digests once."""
    if result["status"] != "PRACTICE_GUIDE":
        return result
    rules = {}
    sources = {}
    tools = {}
    revisions = []
    for method in result["methods"]:
        key = method["key"]
        revisions.append([key, method["method_key"]])
        instructions = []
        for row in method["methods"]:
            locations = sources.setdefault(row["source"], [])
            locations.append([key, row["line"]])
            instructions.append(row["instruction"])
            if row.get("condition"):
                instructions.append(row["condition"])
            if row.get("receiver_requirement"):
                instructions.append(row["receiver_requirement"])
            for implementation in row.get("implementations", []):
                path = implementation["path"]
                entry = implementation.get("entry")
                item = tools.setdefault(path, {})
                item.setdefault(entry, []).append(key)
        rules[key] = instructions
    def portable(value):
        path = Path(value)
        return "@skills/" + path.relative_to(SKILL_ROOT).as_posix() if path.is_relative_to(SKILL_ROOT) else str(path)
    ref = {key:i for i,key in enumerate(rules)}
    result = {k:v for k,v in result.items() if k!="methods"}
    result["rules"] = [[k,*values] for k,values in rules.items()]
    result["source_lines"] = {portable(p):[[ref[key],line] for key,line in rows] for p,rows in sources.items()}
    result["tools"] = {portable(p):[[entry,[ref[key] for key in keys]] for entry,keys in entries.items()]
                       for p,entries in tools.items()}
    result["practice_key"] = hashlib.sha256(json.dumps(
        [result["family"],result["practice"],result["when"],result["counterexample"],revisions],
        ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    result["detail"] = "规则序号从 0 起。需要具体输入或适用范围时，仅展开 --method-id 对应键。"
    return result


def cad_work_assignment(query, route):
    """Select the kind of work, not the host or an active thread's model."""
    prompt="".join(query.split())
    complex_case=any(w in prompt for w in ("疑难校审","复杂设计","疑难复核","实边冲突","设计裁决","几何冲突","设计冲突","控制冲突","依据冲突","无法判定","无法裁决","重复退修","多次返修","独审争议"))
    work={"model":"gpt-6.2-sol","effort":"high" if complex_case else "low",
          "role":"resolve_ambiguity" if complex_case else "routine",
          "auto_switch":False,"write_authority":False}
    if route.get("family")=="dimensions":
        work["derive"]="有限段、真实宽度、轴序、位置和实印净距由程序复算"
        if any(token in prompt for token in ("全量","先标全","全部标","放不下","太挤","拥挤","简化","转详图")):
            work["scope"]="全量候选先落到责任幅。同段共享边去重；优先道路实控和主轮廓。按实印拥挤逐项分流，保源、理由和详图去向。"
    elif any(w in prompt for w in ("描图","彩平","拟合","轮廓","偏移")):
        work["derive"]="双侧实边、弧顶、反弯点和接点用脚本实测，源线与定宽结果分别验"
    return work


def task_entry(index, query):
    """Plan a read-only next action using existing method IDs and the registered drawing sequence."""
    if (any(s in query for s in ("正式入口","正式调用","执行路径","正式会话")) and
            any(s in query for s in ("是否","核对","核实","查证","追溯","回执","证明")) and
            any(s in query for s in ("地被","横托","groundcover"))):
        method=locate_method(index,"runtime/project_native_receipt_fields")
        if method["status"]!="METHOD_READY":
            return dict(method,read_only=True,executed=False,grants_runtime_authority=False)
        return dict(status="METHOD_READY",key=method["key"],method_key=method["method_key"],
                    operation="project-audit",effect="read_only",query=query,read_only=True,executed=False,
                    grants_runtime_authority=False,next="project-audit --execution 保存稿.dwg --dispatch 原派发.dispatch.json",
                    check="目标图和原生回执同版，正式调用、试验、缺证分别记录。图面另审。")
    from cad_regeneration import requested,plan_hint
    if requested(query):
        return dict(plan_hint(),query=query)
    if any(term in query for term in ('公共整改清单','整改索引','分稿归属','原作者追溯','合稿归属')):
        return dict(status='CORRECTION_INDEX',query=query,read_only=True,executed=False,grants_runtime_authority=False,
                    next='corrections --record 原清单.md --node 节点 --query 关键词',
                    lookup='--sheet 图号 / --handle 对象 / --version 版本 / --stream 分稿 / --check 规则',
                    ownership='corrections --merge-receipt 合稿回执.json。旧式迁入另加 --reopen 重开清单.json',
                    register='单项 --input，批量 --from-review，--commit 沿当前计划登记。技术反馈不销工程项。')
    result = short_query(index, query)
    result["read_only"] = True
    result["grants_runtime_authority"] = False
    families = result["sheet_types"]
    operational=[r for r in index.get("operational_routes",{}).values()
                 if all(any(t.casefold() in query.casefold() for t in terms) for terms in r["match"])]
    if not families and operational:
        families=list(dict.fromkeys(r["family"] for r in operational))
        result["sheet_types"]=families
    if len(families)>1:
        result.update(status="CHOOSE_SHEET_TYPE", next="按实际图位分别读取 --sheet-kind；保留各自范围。")
        return result
    names = set(result["methods"])
    if result["method_count"]>len(names):
        names.update(key+"/"+rule["id"] for key,item in index["modules"].items() for rule in _matched_recipes(item,query))
    if "terrain_reference/inspect_by_bounds" in names:
        method = locate_method(index,"terrain_reference/inspect_by_bounds")
        if method["status"] != "METHOD_READY":
            return method
        result.update(status="METHOD_READY", operation="inspect", effect="read_only",
                      key=method["key"], method_key=method["method_key"],
                      instruction=method["methods"][0]["instruction"],
                      next="session describe inspect", check="host check-params --kind inspect --params <本次范围.json>")
        return result
    _,recipes = sheet_documents()
    terms=recipes.get("task_terms",{})
    tasks=[topic for topic,options in terms.items()
           if any(term.casefold() in query.casefold() for term in options)]
    if not families:
        candidates = {"plant":"plant","continuous":"dimensions","radius":"dimensions","coords":"dimensions",
                      "grade":"vertical","slope":"vertical","section":"section","catalog":"sheet_index","quantity":"table"}
        inferred = list(dict.fromkeys(candidates[t] for t in tasks if t in candidates))
        if not inferred and any(k.split("/")[0] in ("tree","groundcover") for k in names):
            inferred=["plant"]
        # A list of different disciplines is not evidence of a single drawing type.
        if len(inferred)>1:
            result.update(status="CHOOSE_SHEET_TYPE",sheet_types=inferred,
                          next="按原图号和当前步骤选择所涉图种；保留其余项目。")
            return result
        families=inferred
    if len(families)!=1:
        if names:
            result["next"]="--method-id "+result["methods"][0]
        return result
    family=families[0]
    guide=sheet_guide(index, family)
    available=guide["practices"]
    result.update(status="SHEET_GUIDE", family=family, sheet_types=families, order=guide["order"], check=guide["check"])
    specific = "".join(query.split())
    # Remove the sheet title before identifying the requested edit; e.g. 坐标尺寸定位图 can ask only for R.
    title_terms=[t for t,k in recipes["family_aliases"].items() if k==family]+[guide["title"]]
    for title in sorted(title_terms,key=len,reverse=True):
        specific=specific.replace(title,"")
    explicit=[key for key in available if any(word.casefold() in specific.casefold() for word in terms.get(key,[]))]
    practice = explicit[0] if explicit else recipes["operations"][family].get("practice_groups",[None])[0]
    if family=="dimensions":
        result["sequence"]=[row["phase"] for row in guide["steps_by_phase"]]
        result["scope"]="依原单选择轻量、全量或局部。已有合格前序时，从最早受影响的步骤接回。"
        if "坐标" in specific and any(t in specific for t in ("斜杆","外引","坐标引线")):
            practice="coords"
        elif "半径" in specific and not any(t in specific for t in ("连续尺寸","角度标注","圆心角","全量")):
            practice="radius"
    if family=="plant" and any(t in specific for t in ("标注","草坪","树组","乔木","引线")):
        practice="plant"
    if family=="vertical" and "slope" in explicit:
        practice="slope"
    if family=="vertical" and any(t in specific for t in ("串显","图层","没关","显隐")):
        practice="grade"
    if family=="division":
        practice="layout"
    if practice in available:
        result["practice"]=practice
        result["next"]="--sheet-kind "+family+" --practice "+practice+" --compact"
    else:
        result["next"]="--sheet-kind "+family+" --compact"
    result["practices"]=available
    routes=[r for r in operational if r["family"]==family and r["practice"] in available]
    if routes:
        result["steps"]=[]
        for row in routes:
            resolved=locate_method(index,row["key"])
            if resolved["status"]!="METHOD_READY":
                return dict(resolved,read_only=True,executed=False,grants_runtime_authority=False)
            module=row["key"].split("/",1)[0]
            if module not in result["modules"]:
                result["modules"].append(module)
                result["module_count"]+=1
            if row["key"] not in result["methods"]:
                result["methods"].append(row["key"])
                result["method_count"]+=1
            result["steps"].append(dict(method=row["key"],before=row["before"],after=row["after"],check=row["rule"]))
        result["practice"]=routes[0]["practice"]
        result["next"]="--sheet-kind "+family+" --practice "+result["practice"]+" --compact"
        # A registered read-only plan is not a writer. Recommend a prebuilt
        # repair only for an existing supported issue, never for a review.
        review=any(x in specific for x in ("只查","只看","只读","核查","检查","复核","校审","审核","审查","不改","查询","对比","核对"))
        request=any(x in specific for x in ("返修","调整","修复","改好","改一下","修改","修理","修正","改掉","重排","调好","改旧","修旧","合注","向右拐","往右拐","换侧","右折","左折"))
        for route in routes:
            if route.get("repair") and request and not review and any(
                    word.casefold() in specific.casefold() for word in route["repair_when"]):
                result.update(executable="repair-existing",next=route["repair"],
                              template="cad-tianzheng-automation/references/existing-repair.md",
                              instruction="原有角尺断口或三点乔木引线。遵从本次对象和保护范围，先核底稿及读回，再同版重开出图。")
                break
    # The router is read-only. Creation and repair must not silently exchange roles.
    if family=="dimensions" and "网格" in query and any(t in query for t in ("定位图","尺寸图","尺寸定位")):
        edit=any(t in query for t in ("局部","审核","校审","审查","核查","检查","复核","返修","只改","只调","只读","只补","比对","对比","查询","仅"))
        if not edit and any(t in query for t in ("底板","底图","从零","从头","全套","新建","生成","绘制")):
            result.update(executable="grid-dimensions",
                next='grid-dimensions --drawing "净底板.dwg" --area "节点名" --out "成果目录"',
                instruction="用本机 cad.py 执行这一条原生命令。按结果查看同版PDF和待核项。不拼散件，不自行另写生成器。")
    return result


def short_query(index, query):
    matches=match_modules(index,query)
    hits=list(dict.fromkeys(module+"/"+spec["id"] for module,entry in index["modules"].items()
                             for spec in _matched_recipes(entry,query)))
    families=sheet_candidates(query)
    return {"status":"CANDIDATES" if hits or matches or families else "NO_MATCH","query":query,"sheet_types":families,
            "methods":hits[:5],"method_count":len(hits),
            "modules":[r["module"] for r in matches[:3]],"module_count":len(matches),
            "next":("先用 --sheet-kind 和命中的图种读做法。" if families else "按当前对象与工序选取 --method-id 或 --module。索引未命中时核图种入口及安装版本。"),
            "executed":False}


def workflow(index):
    """Dependencies are a method map, not a second completion/scheduling ledger."""
    modules = index["modules"]
    result = []
    for stage in index["workflow"]:
        for key in stage["modules"]:
            if key not in modules:
                raise ValueError("Unknown module in workflow: " + key)
        result.append({**stage, "labels": [modules[k]["label"] for k in stage["modules"]]})
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    parser.add_argument("--if-method-key", help="Reuse the same method only after this chat read that method_key")
    parser.add_argument("--expect-rule", help="Expected SHA-256 of the indicated method paragraph")
    mode.add_argument("--method-id", help="Resolve an exact module/method id on the receiver")
    parser.add_argument("--compact",action="store_true",help="只返回目录、候选或当前图种专项的去重正文")
    parser.add_argument("--practice",help="在所选图种内读取一个场景的原公式、方法和反例")
    mode.add_argument("--task",help="只读定位当前任务、已有做法与下一条调用")
    parser.add_argument("--if-practice-key",help="同一对话同一做法未变时只回键与范围")
    mode.add_argument("--sheet-kind", help="用正式图名或图种编号读取完整制图做法")
    mode.add_argument("--module", help="Stable module id from --workflow")
    mode.add_argument("--query", help="Object/task words; ambiguous results are returned, not executed")
    mode.add_argument("--t3-composite", choices=("execution","review"), help="按角色读取天正复合标注转T3的同层与图面等价要求")
    mode.add_argument("--scenes", action="store_true", help="List project-tested use cases and their existing method routes")
    mode.add_argument("--workflow", action="store_true", help="Show full drawing stages and reuse routes")
    mode.add_argument("--annotation-guide", nargs="*", metavar="TYPE", help="Read full native, drawing and paper-space methods for first adoption")
    mode.add_argument("--annotation-request",type=Path,help="Read assigned drawing families or explicit annotation roles and select scoped native work")
    mode.add_argument("--sheet-template",type=Path,help="读取图种图框参数、生成备注、核同版字段或列改号影响")
    parser.add_argument("--sheet-key",help="从组装计划只取指定图页模板")
    parser.add_argument("--plan-node",help="从项目 Markdown 原记录按节点读取在用计划")
    mode.add_argument("--parallel-edits",type=Path,help="按同版矢量关系判定两个分稿的读写冲突及合稿后待处理项")
    mode.add_argument("--object-change", type=Path, metavar="REQUEST", help="从同版实际对象正查影响或反查数值依据，只读")
    mode.add_argument("--assemble-project", type=Path, metavar="SPEC", help="按本次设计阶段、起稿资料、目录和现有回执组装绘图计划")
    args = parser.parse_args(argv)
    raw_index = INDEX_PATH.read_bytes()
    index = json.loads(raw_index)
    index["library_root"] = str(library_root(index))
    identity = {"index_path": str(INDEX_PATH),
                "index_sha256": hashlib.sha256(raw_index).hexdigest(),
                "read_only": True, "grants_runtime_authority": False,
                "common_execution": {
                    "version": "2026-11-25.v3.9",
                    "annotation_guide_version": "2026-11-20.1",
                    "shared_method_intake": str(INDEX_PATH.parent / "construction-drawing-workflow.md") + "#cad-shared-methods",
                    "batch_review_reference": str(INDEX_PATH.parent / "construction-drawing-workflow.md") + "#cad-batch-review-return",
                    "dispatch_contract": str(Path(__file__).resolve().parent / "cad_dispatch_contract.py"),
                    "role_dispatch_reference": str(INDEX_PATH.parent / "construction-drawing-workflow.md") + "#cad-role-dispatch",
                    "scope": "all_current_and_future_cad_projects",
                    "reference": str(INDEX_PATH.parent / "construction-drawing-workflow.md") + "#lean-cad-execution-v3",
                    "read_when": "Actual CAD execution/review: first adoption or changed version; reuse if unchanged. For shared fixes, cover all applicable current CLI, compatibility, generator and direct consumers; verify arguments, loaded component and final result. Project Loops reference one shared method and retain local evidence, not divergent rules. No runtime authority or new per-batch gate."
                }}
    if args.if_method_key and (not args.method_id or not re.fullmatch(r"[a-fA-F0-9]{64}",args.if_method_key)):
        parser.error("--if-method-key requires --method-id and a method_key")
    if args.practice and not args.sheet_kind:parser.error("--practice requires --sheet-kind")
    if args.compact and not (args.workflow or args.query or args.sheet_kind or args.task):
        parser.error("--compact applies to --workflow, --query, --task or --sheet-kind")
    if args.if_practice_key and (not args.practice or not args.compact or
            not re.fullmatch("[0-9a-fA-F]{64}",args.if_practice_key)):
        parser.error("--if-practice-key requires a prior key with --sheet-kind --practice --compact")
    if args.expect_rule and (not args.method_id or not re.fullmatch(r"[a-fA-F0-9]{64}",args.expect_rule)):
        parser.error("--expect-rule requires --method-id and a SHA-256")
    if args.plan_node and (not args.sheet_key or not args.sheet_template):
        parser.error("--plan-node 须同时给项目记录及图页键")
    if args.sheet_key is not None and args.sheet_template is None:
        parser.error("--sheet-key 需要 --sheet-template")
    if args.sheet_template is not None:
        from cad_sheet_template import plan_card, template_request
        try:
            if args.plan_node:
                from cad_drawing_plan import active_plan
                raw=active_plan(args.sheet_template.read_text(encoding="utf-8-sig").splitlines(),args.plan_node)
                if not raw: raise ValueError("原项目记录中无该节点的在用计划")
            else:
                raw = json.loads(args.sheet_template.read_bytes())
            if args.sheet_key is None:
                result = template_request(raw)
            else:
                plan = raw.get("plan", raw)
                if "sheet_templates" not in plan and all(k in plan for k in ("sheets", "design_stage", "start")):
                    from cad_project_assembly import assemble
                    from cad_drawing_plan import resume
                    plan = assemble(plan, index)
                    resume(plan, args.sheet_template.resolve().parent)
                if args.sheet_key not in plan.get("sheet_templates", {}):
                    raise ValueError(f"本次目录或组装计划中没有可读取的图页键 {args.sheet_key}")
                result = {"sheet":plan_card(plan, args.sheet_key)}
        except (ValueError,OSError,KeyError,TypeError) as exc:
            parser.error(str(exc))
    elif args.parallel_edits is not None:
        import sqlite3
        from cad_parallel_edits import parallel_edits
        try:result=parallel_edits(json.loads(args.parallel_edits.read_bytes()),index["library_root"])
        except (OSError,KeyError,TypeError,ValueError,sqlite3.Error) as exc:parser.error(str(exc))
    elif args.object_change is not None:
        from cad_object_relations import object_change
        import sqlite3
        try:
            result = object_change(json.loads(args.object_change.read_bytes()), index["library_root"])
        except (KeyError, ValueError, TypeError, OSError, sqlite3.Error) as exc:
            parser.error(str(exc))
    elif args.assemble_project is not None:
        from cad_project_assembly import assemble
        from cad_drawing_plan import resume
        try:
            spec = json.loads(args.assemble_project.read_bytes())
            plan = assemble(spec, index)
            resume(plan, args.assemble_project.resolve().parent)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            parser.error(str(exc))
        result = {"plan": plan}
        if "expected_revision" in spec:
            result["expected_revision"] = spec["expected_revision"]
    elif args.annotation_request is not None:
        import runpy
        fn=runpy.run_path(str(Path(__file__).resolve().parents[2]/"cad-dimension-annotation/scripts/sheet_annotation_roles.py"))["annotation_request"]
        plan=fn(**json.loads(args.annotation_request.read_bytes()))
        roles={row[-1] for row in plan["tasks"] + plan.get("detail_needed", [])}
        modules={"dimension":{"linear","cross_width","station_length","arc_length","radius","included_angle_deg","construction_dimension","planting_dimension"},
                 "coordinate":{"coordinate"},"layout":{"grid","locator","scale"},"elevation":{"design_level","section_level","detail_level","slope"},
                 "index":{"detail_index","navigation_index","section_index"},"tree":{"tree_group"},"groundcover":{"groundcover_area"},
                 "text":{"feature_label","material_note","detail_title"},"quantities":{"plant_table"}}
        result={**identity,**plan,"methods":{m:str(expand_path(index["modules"][m]["skill"],index,SKILL_ROOT))
                                            for m,rs in modules.items() if rs&roles}}
    elif args.annotation_guide is not None:
        try:
            result = {**identity, **annotation_guide(index, args.annotation_guide)}
        except ValueError as exc:
            parser.error(str(exc))
    elif args.t3_composite:
        result = {**identity, **t3_composite_method(args.t3_composite)}
    elif args.scenes:
        result = {**identity, "status":"SCENARIO_CATALOG", "scenarios":scenario_catalog(index)}
    elif args.task:
        result=task_entry(index,args.task)
        if result.get("status") in ("SHEET_GUIDE","METHOD_READY"):
            result["work_assignment"]=cad_work_assignment(args.task,result)
    elif args.workflow and args.compact:
        result={"status":"CAD_DIRECTORY","stages":short_directory(index),"executed":False}
    elif args.query and args.compact:
        result=short_query(index,args.query)
    elif args.workflow:
        result = {**identity, "status": "WORKFLOW_MAP", "stages": workflow(index),
                  "project_assembly": {"entry":"--assemble-project", "recipes":str(INDEX_PATH.with_name("cad-project-assembly.json")),
                                       "framework":str(INDEX_PATH.with_name("cad-project-assembly.md"))},
                  "sheet_template":{"entry":"--sheet-template","catalogue":str(SKILL_ROOT/"cad-layout-sheet/references/sheet-frame-templates.json")},
                  "parallel_edits":{"entry":"--parallel-edits","module":"object_relations","read_only":True},
                  "object_change":{"entry":"--object-change","module":"object_relations","read_only":True}}
    elif args.method_id:
        result={**identity,**locate_method(index,args.method_id)}
        if args.expect_rule and result["status"]=="METHOD_READY":
            if not all(row.get("sha256")==args.expect_rule.lower() for row in result["methods"]):
                result["status"]="METHOD_REVISION_CHANGED"
                result["expected_rule_sha256"]=args.expect_rule
        if args.if_method_key and result["status"]=="METHOD_READY" and args.if_method_key.lower()==result["method_key"]:
            result={**identity,"status":"METHOD_UNCHANGED","key":result["key"],"method_key":result["method_key"]}

    elif args.sheet_kind:
        guide=sheet_guide(index,args.sheet_kind,practice=args.practice)
        if args.compact:
            result=practice_brief(guide) if args.practice else guide
            if (args.if_practice_key and result.get("practice_key")==args.if_practice_key.lower()):
                result={k:result[k] for k in ("family","practice","practice_key")}
                result["status"]="PRACTICE_UNCHANGED"
            result.update(read_only=True,grants_runtime_authority=False)
        else:
            result={**identity,**guide}
    elif args.module:
        if args.module not in index["modules"]:
            parser.error("Unknown module; use --workflow for stable ids")
        result = {**identity, **resolve_module(index, args.module)}
    else:
        matches = match_modules(index, args.query)
        batch = resolve_modules(index, [row["module"] for row in matches[:3]])
        if "annotation_common" in batch:
            batch["annotation_common"].pop("text")
        first_operations = first_operation_methods(index, args.query, include_model_work="annotation_common" not in batch)
        families=sheet_candidates(args.query)
        result = {**identity,"sheet_types":families,"status": "MATCHES_REQUIRE_OBJECT_CHECK" if matches or first_operations or families else "NO_MATCH",
                  "query": args.query, "matches": matches[:5],
                  **batch, "first_operation": first_operations,
                  "next": "Read matched current Skill/sections and verify real object/type. No match is not no experience; use existing project CAD recall. Never replay historical jobs."}
    print(json.dumps(result,ensure_ascii=False,separators=(",",":")) if args.compact or args.task
          else json.dumps(result,ensure_ascii=False,indent=2))
    if (args.task or args.sheet_kind and args.compact) and result.get("status") in ("SHEET_TYPE_UNKNOWN","CHOOSE_SHEET_TYPE","NO_MATCH"):
        return 2
    return 1 if result.get("status") in ("METHOD_PATH_GAPS","METHOD_NOT_INDEXED","METHOD_RESOURCE_GAP","METHOD_REVISION_CHANGED","PRACTICE_NOT_APPLICABLE") else 0


if __name__ == "__main__":
    raise SystemExit(main())
