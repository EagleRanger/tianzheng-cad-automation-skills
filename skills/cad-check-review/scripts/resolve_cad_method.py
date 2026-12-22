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
    from cad_sheet_template import issue_standard
    output=issue_standard(key,templates)
    spec=templates["families"][key];procedure=recipes["operations"][key];first=spec["first_sheet"]
    groups={k:recipes["practice_groups"][k] for k in dict.fromkeys([*procedure.get("practice_groups",[]),*recipes.get("common_practice_groups",[])])}
    if practice:
        if practice not in groups:
            return {"status":"PRACTICE_NOT_APPLICABLE","family":key,"available":list(groups)}
        g=groups[practice]
        methods=[locate_method(index,ref,skill_root) for ref in g["methods"]]
        missing=[m["key"] for m in methods if m["status"]!="METHOD_READY"]
        return {"status":"METHOD_RESOURCE_GAP" if missing else "PRACTICE_GUIDE","issue_standard":output,"family":key,"practice":practice,
                "when":g["when"],"counterexample":g["counterexample"],"missing":missing,"methods":methods}
    refs=[m+"/"+method for method in procedure.get("method_ids",[]) for m in procedure.get("modules",[procedure["module"]])
          if any(r["id"]==method for r in index["modules"][m].get("first_use",()))]
    stages=([{"phase":phase,"methods":v["method_ids"]} for phase,v in recipes["dimension_phases"].items()] if key=="dimensions" else [])
    return {"status":"SHEET_GUIDE","issue_standard":output,"family":key,"title":spec["title"],"first_input":first["start"],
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
        [result["family"],result["practice"],result["when"],result["counterexample"],result.get("issue_standard"),revisions],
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


def _specific_task(index, query):
    """Disambiguate operation and evidence before broad sheet words or generation."""
    q = "".join(query.split())
    def has(*terms):
        return any(t in q for t in terms)

    sheets = sheet_candidates(query)
    develop = bool(re.search(r"(?:脚本|算法|程序).{0,7}(?:优化|改进|修改|修复|调整)|(?:优化|改进|修复|改好|调整).{0,7}(?:脚本|算法|程序)", q))
    no_plot = bool(re.search(r"(?:不要|不必|不用|无需|不再|别)(?:再|重新|另|新|额外)*(?:出图|出[一份下张]*了|画图|改图|重画|重绘|出印|打印)", q))
    dim = has("尺寸弧","弧度标注","圆心角","角尺","角字","弧线尺寸","角度标注","角度尺寸","尺寸线","尺寸标注","网格尺寸定位图")
    plant = has("乔木","树心","树冠","草地标注","种植标注","绿化标注","地被","树组","计数线","灌木")
    collision = has("换侧","拉远","碰撞","压到","擦到","撞上","挤","锐角","拥挤","压字","避让","重叠","相撞","间距")
    reading = has("读向","连贯","字向","同排","同一排","字位","线上方","线上线下")
    fresh = has("从头","重画","重新生成","重绘","重新绘制","从零","净底板","全量生成","全部重做")
    result = dict(query=query, read_only=True, executed=False, grants_runtime_authority=False)
    def target(op, command, check, *keys, family=None):
        rows = [locate_method(index, key) for key in keys]
        gap = next((row for row in rows if row['status'] != 'METHOD_READY'), None)
        if gap:
            return dict(gap, **result)
        modules = list(dict.fromkeys(k.split('/')[0] for k in keys))
        result.update(status="METHOD_READY" if keys else "CANDIDATES", operation=op, effect="read_only", next=command,
                      check=check, methods=list(keys), method_count=len(keys), modules=modules,
                      module_count=len(modules), sheet_types=[family] if family else sheets)
        if family:
            result["family"]=family
        if rows:
            result.update(key=keys[0],method_key=rows[0]['method_key'])
        return result

    if (has("绿化图","种植平面","种植图","绿化平面","种植标注","绿化标注","植栽图")
            and has("铺装","铺地","平台斜纹","广场斜纹") and
            has("填充","关掉","显示","打印","打上去","出图","可见","斜纹","冻结","图层","显隐") and not dim):
        key="groundcover/planting_labels_same_view"
        inspect=develop or no_plot or has("只查","不要改","仅核","检查","复核","校审","只读","只看")
        command=("--method-id "+key if inspect else
                 "planting-layout 现稿关联.json --restore-paving 原标注运行目录 --out 新目录")
        if not inspect and (fresh or has("重标","重新排版","重新标注")):
            command="planting-layout 关联.json --out 新目录"
        return target("development" if develop else "planting-paving",command,
                      "绿化标注和原有正式铺装一起印。按关联实物核同幅铺装与纸面斜纹。保留路面留白、非打印辅助界和其它图种设置。",
                      key,"layout/functional_layers_node_viewports",family="plant")
    river = any(r['id']=='river_after_tiling' for r in _matched_recipes(index['modules'].get('layout',{}),q))
    def river_route():
        key="layout/river_after_tiling"
        command="river-labels --job 任务.json --out 新目录"
        if develop:
            return target("development","--method-id "+key,"先核河道原生作业和同版印件，开发复测不启动绘图。",key)
        if has("校审","验收","复验","核验","核查","复核","检查","审图","--audit"):
            command="river-labels --audit 成果目录/result"
        elif has("换窗","重投","视口调整","调整视口","移动视口","--refresh"):
            command+=" --refresh 原positions.json"
        elif no_plot or has("不改图","只读","只查","查看规范"):
            command="--method-id "+key
        return target("river-labels",command,
                      "核两岸居中顺岸、原测流向和视口旋角。河名用天正 _TCH_DIM（SIMPLEX / GBCBIG）纸面 4.0 mm。只标流向须有依据。核同版印件。",key)
    if river and not (dim or plant) and (develop or no_plot):
        return river_route()
    if develop or (no_plot and collision):
        if not (dim or plant):
            return dict(result, status="NEEDS_SCOPE", operation="development" if develop else "review",
                        next="先从当前原单和同版回执找对象、图种与受影响范围。仅有数值不能指定对象，不派图。",
                        sheet_types=sheets, methods=[], modules=[])
        if develop and dim and plant:
            return dict(result,status="CHOOSE_SHEET_TYPE",operation="development",sheet_types=["dimensions","plant"],methods=[],next="分开复核对应图种的程序，不派图。")
        if develop and not (dim and plant):
            key = ("dimension/local_dimension_crossings" if collision else "dimension/signed_height_band") if dim else "tree/tree_whole_population_and_end_join"
            return target("development","--method-id "+key,"先核程序与同版反例，保留合格邻项，不触发绘图。",key,
                          family="dimensions" if dim else "plant")
    if no_plot and not (dim and (reading or collision)) and not has("核查","复核","检查","只读","校审"):
        return dict(result,status="NEEDS_SCOPE",operation="review",sheet_types=sheets,methods=[],next="本轮不出图。核对现有同版证据和用户指定范围。")
    if (not dim and has("种植","绿化","地被","乔木") and has("字高","字号","正文","字体","字太小") and
            has("放大","调高","扩大","改到","调整到","升至","统一到","重排","重新排版") and
            not (develop or no_plot or has("只读","只查","不改","校审","核查","检查","复核","先看"))):
        # A proposal only. Normal placement discovers undersized source bodies
        # in the actual view and works on an isolated copy.
        return target("planting-layout","planting-layout 关联.json --out 新目录",
                      "先核原版、节点、全部树心和文字。低于下限时在隔离副本调整原生正文，再按实际字形重排并逐幅复核。",
                      "groundcover/planting_labels_same_view","tree/tree_whole_population_and_end_join",family="plant")
    if has("索引","指针") and has("同卷","下栏","下格","底下","简称","压字","避让","碰撞","灰字"):
        check=has("检查","独审","复核","校审","核查","只读","实印","验收")
        return target("project-audit" if check else "section-index",
                      "project-audit --index-ink 纸面输入.json --out 笔画核查.json" if check else "section-index --job 索引作业.json --out 参数.json",
                      "全册同卷唯一目标下栏只写页号数字，内部保全号。上下两行避开自身入线、折点、背景灰字及邻注，保真锚。",
                      "index/same_volume_and_caption")
    if (has("详图编号圈","详图号圆","号圈直径","图名编号","天正原生默认","天正默认标注","原生标注")
            and has("直径","线宽","多大","尺寸","圈径","原尺寸","号圈","圆圈")
            and not has("详图重编","详图改号","编号重排")):
        return target("symbol-sizes","--method-id index/native_symbol_sizes",
                      "按原尺寸分角色核天正默认。详图编号直径14、圈线宽0.50，图名编号直径12，平面索引直径10，单位mm。",
                      "index/native_symbol_sizes")
    if has("详图重编","详图编号重排","图样顺序","详图顺序","详图改号","断面及大样","断面编号重排") and not has("重剖","套用母样"):
        examine=has("校审","复核","核查","验收","审核","检查","读回")
        return target("project-audit" if examine else "section-index",
                      "project-audit --section-index 重编作业.json --readback 重开.json --out 核查.json" if examine else
                      "section-index --job 重编作业.json --out 参数.json",
                      "按同页阅读顺序核图样身份和全体引用，保护构造名、独立剖号及原圈。","index/detail_reading_order")
    if has("剖号","剖切索引","剖切编号","断面索引","剖切号","断面剖切符号") and not has("重剖","套用母样"):
        examine=has("校审","复核","核查","验收","审核","检查","读回")
        return target("project-audit" if examine else "section-index",
                      "project-audit --section-index 剖切索引.json --readback 重开.json --out 核查.json" if examine else
                      "section-index --job 剖切索引.json --out 参数.json",
                      "真实剖位和观察侧固定，两端独立剖号，索引上栏用目标详图编号，反查题名桩号与同页占号。",
                      "index/paired_section_details")
    if has("断面","剖面") and has("地物分界","实测支撑","同面依据","缺测区间","地面线") and has("复核","核查","检查","试算","预演"):
        return target("section-generate","section-generate --job 断面任务.json --out 新目录",
                      "只预演，按同版剖线与原测地物生成实测支撑清单。线的常量 Z 不能替代实测地面。",
                      "terrain_section/section_reconstruct",family="section")
    if dim and has("联排","首轮","首排") and has("检查","核查","先看","复核") and not fresh:
        return target("dimension-repair","dimension-repair 原生普查.json --paper-lines 实印回执.json --dwg-sha 保存指纹 --handle *",
                      "先读保存实物和同版实印。没有证据时不回填结论，独立校核单件换侧和控制点。",
                      "dimension/local_dimension_crossings","dimension/signed_height_band",family="dimensions")
    if fresh and not no_plot:
        return None
    if not dim and not plant and has("断面","剖面") and has("剖切","重剖","套用母样") and has("生成","套用","重剖"):
        return target("section-generate","section-generate --job 断面任务.json --out 新目录",
                      "只预演。先核剖线、同面地形与空缺，设计标高、坡脚、墙趾和水位由项目确认。模板套用不能证明地面线正确。",
                      "terrain_section/section_reconstruct",family="section")
    if has("彩平","彩色平面") and has("可见实边","路缘","园路边","道路边","描边") and not has("双边","双侧","两侧","两边"):
        return target("trace-edge","trace-edge --input 可见边.json --out 新目录",
                      "仅描可见实边，再拟合直弧、按宽偏移、接岔与铺装共边复核。留出遮挡，不盲补中线。",
                      "geometry/visible_single_edge","geometry/junction_continuity","geometry/paving_boundary_sync")
    if has("共边","改线","修改广场边线","铺装边界") and has("工程量","关联","受影响","联动"):
        return target("relations","relations impact --input 变更.json",
                      "由源对象查相邻面、标注与受影响视口。同实体跨幅计一次，分支和版本变化重新核身份。",
                      "object_relations/object_change_scope","geometry/paving_boundary_sync")
    if plant and not dim and has("合注","合组","分组","拆得太碎","分开标") and not has("地被","草坪","草地面积") and len(sheets)<2:
        route=target("planting-groups","planting groups 全树心.json",
                     "先按同种同规格近邻重算成员，计数线可跨路。再排正文、引线与组端。旧引线换侧不能代替合组。",
                     "tree/tree_whole_population_and_end_join","tree/tree_group_membership",family="plant")
        if route.get("status")!="METHOD_READY":
            return route
        route["practice"]="plant"
        route["steps"]=[{"method":"tree/tree_whole_population_and_end_join","before":"planting groups 全树心.json",
                         "after":"planting turns 全组.json --dwg 保存副本.dwg","check":route.get("check","核真实树心与同版印件")}]
        return route
    if has("字高","字号","纸高","字体高度","文字高度") and has("视口","全图","全套","印件","纸面") and has("核","检查","审","不低于","不得低于","查"):
        return target("viewport-text","viewport-text --job 字高任务.json --out 新目录",
                      "按实际视口重算纸高，含地形及纸面叠注。原生索引核基准与派生缩放，不放大圈内字。",
                      "layout/formal_paper_typography","text/formal_paper_typography")
    if has("北针","北箭") and has("正北","右上","北字","偏转","旋转") and not dim:
        return target("north-layout","north-layout --job 任务.json --out 新目录",
                      "正北保留原位，偏转后按针尖方向和实际留白检查整组。","layout/north_native_paper")
    if river:
        return river_route()
    if has("分幅","初排","排图框","布图") and has("图框","视口","图签","裁切","漏项","图外") and not (dim or has("河名","流向","指北针","种植分幅索引图","绿化分幅索引图")):
        return target("sheet-preflight","sheet-preflight --job 布图清单.json",
                      "按节点和图种合并实际窗口。另核总览背景、图签、索引和剖切，最后独审同版印件。",
                      "layout/sheet_frame_contents","layout/sheet_seam_layout",family="division")
    if len(sheets)>1:
        return None
    if dim and (plant or "plant" in sheets) and (collision or reading):
        return dict(result,status="CHOOSE_SHEET_TYPE",sheet_types=["dimensions","plant"],methods=[],
                    next="区分被修改的对象和仅作障碍的邻注，两图种分开核。")
    if dim and (collision or reading) and not has("端划","断口","角尺断","斜杠","弧线断","断开","半径标注","坐标引线") and (not sheets or sheets==["dimensions"]):
        return target("dimension-repair",
                      "dimension-repair 原生普查.json --paper-lines 实印回执.json --dwg-sha 保存指纹 --handle 目标句柄",
                      "先核同弧读向和中位。字只在上下面切换，拥挤优先单弧换侧，再单独外拉，受限时可局部收近。测端与邻注不动，候选需重开实印。",
                      "dimension/local_dimension_crossings","dimension/signed_height_band",family="dimensions")
    if has("大样库","标准大样","标准详图") and has("索引","做法","详图号"):
        return target("detail-library","--method-id drafting_standard/detail_library",
                      "按做法与材料选已核样图，逐图号双向追索。资料选择仍需人工确认。","drafting_standard/detail_library")
    if not plant and not dim and not sheets and collision and has("标注","那两处","那几处") and not has("半径","坐标","引线","索引","标高","路宽","尺寸","指北针","图框"):
        return dict(result,status="NEEDS_SCOPE",sheet_types=[],methods=[],modules=[],
                    next="按同版原单确认图种和对象，保留原标注。")
    return None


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
    route = _specific_task(index, query)
    if route is not None:
        return route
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
        if result.get("family") in sheet_documents()[0]["families"]:
            from cad_sheet_template import issue_standard
            result["issue_standard"]=issue_standard(result["family"])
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
                result={k:result[k] for k in ("family","practice","practice_key","issue_standard")}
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
