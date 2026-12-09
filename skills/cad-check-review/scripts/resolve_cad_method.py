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
            if spec.get("condition"):
                row["condition"] = spec["condition"]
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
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
    args = parser.parse_args()
    index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    index["library_root"] = str(library_root(index))
    identity = {"index_path": str(INDEX_PATH),
                "index_sha256": hashlib.sha256(INDEX_PATH.read_bytes()).hexdigest(),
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
    elif args.workflow:
        result = {**identity, "status": "WORKFLOW_MAP", "stages": workflow(index),
                  "project_assembly": {"entry":"--assemble-project", "recipes":str(INDEX_PATH.with_name("cad-project-assembly.json")),
                                       "framework":str(INDEX_PATH.with_name("cad-project-assembly.md"))},
                  "sheet_template":{"entry":"--sheet-template","catalogue":str(SKILL_ROOT/"cad-layout-sheet/references/sheet-frame-templates.json")},
                  "parallel_edits":{"entry":"--parallel-edits","module":"object_relations","read_only":True},
                  "object_change":{"entry":"--object-change","module":"object_relations","read_only":True}}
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
        result = {**identity, "status": "MATCHES_REQUIRE_OBJECT_CHECK" if matches else "NO_MATCH",
                  "query": args.query, "matches": matches[:5],
                  **batch, "first_operation": first_operations,
                  "next": "Read matched current Skill/sections and verify real object/type. No match is not no experience; use existing project CAD recall. Never replay historical jobs."}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result.get("status") == "METHOD_PATH_GAPS" else 0


if __name__ == "__main__":
    raise SystemExit(main())
