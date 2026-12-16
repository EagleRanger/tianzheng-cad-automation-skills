"""One portable module catalogue for new projects, existing plans and role handoff."""
import hashlib
import json
from pathlib import Path


def catalogue(base):
    core = base / "cad-check-review"
    refs = core / "references"
    index = json.loads((refs/"cad-method-index.json").read_bytes())
    recipes = json.loads((refs/"cad-project-assembly.json").read_bytes())
    templates = json.loads((base/"cad-layout-sheet/references/sheet-frame-templates.json").read_bytes())
    modules = index["modules"]
    methods = {name: {row["id"] for row in m.get("first_use", [])} for name,m in modules.items()}
    missing = set()
    registered = {}
    required = {"cad-tianzheng-automation","cad-check-review","tianzheng-batch-polyline-dimension",
                "tianzheng-planting-annotation","cad-planting-legend"}
    for key, item in modules.items():
        path = item["skill"]
        if path.startswith("@skills/"):
            required.add(path.split("/")[1])
            if not (base/path[len("@skills/"):]).is_file():
                missing.add(path)
        registered[key]=path
        entries={obj.get("entry") for obj in item.get("implementations",())}
        for rule in item.get("first_use",()):
            for entry in set(rule.get("implementation_entries",())) - entries:
                missing.add(key+"/"+rule["id"]+" -> "+entry)
    for path in ("resolve_cad_method.py","cad_project_assembly.py","cad_drawing_plan.py",
                 "cad_sheet_template.py","cad_sheet_review.py","cad_dispatch_contract.py"):
        if not (core/"scripts"/path).is_file():
            missing.add("cad-check-review/scripts/"+path)
    for name in sorted(required):
        if not (base/name/"SKILL.md").is_file():
            missing.add(name+"/SKILL.md")
    for step in index["workflow"]:
        missing.update(set(step["modules"])-modules.keys())
    for name, step in {**recipes["operations"], **recipes["dimension_phases"]}.items():
        chosen = step["modules"]
        missing.update(set(chosen)-modules.keys())
        for key in step.get("method_ids", []):
            if not any(key in methods.get(m, ()) for m in chosen):
                missing.add(name+"/"+key)
    practices = recipes["practice_groups"]
    for key, group in practices.items():
        for ref in group["methods"]:
            name, _, method = ref.partition("/")
            if method not in methods.get(name, ()):
                missing.add(key+"/"+ref)
    for name in templates["families"]:
        spec=recipes["operations"].get(name)
        if not spec:
            missing.add("sheet/"+name)
        else:
            missing.update(set(spec.get("practice_groups",[]))-practices.keys())
    kernel=core/"runtime/cad_runtime/execution_kernel.py"
    if not kernel.is_file():missing.add("cad_runtime/execution_kernel.py")
    if missing:
        raise ValueError("CAD_CATALOGUE_INCOMPLETE: " + ", ".join(sorted(missing)))
    # Host paths and drawing data are intentionally absent from the portable key.
    routes = {key: {"skill":registered[key],"methods":sorted(methods[key])} for key in sorted(modules)}
    signature=json.dumps([routes,index["workflow"],recipes["operations"],recipes["dimension_phases"],
                          practices,recipes.get("task_terms",{}),recipes["family_aliases"],sorted(templates["families"])],
                         sort_keys=True,ensure_ascii=False,separators=(",",":"))
    return {"schema":"cad-project/1","kernel_sha256":hashlib.sha256(kernel.read_bytes()).hexdigest(),
            "catalogue_key":hashlib.sha256(signature.encode()).hexdigest(),
            "modules":sorted(modules),"stages":[s["id"] for s in index["workflow"]],
            "families":sorted(templates["families"]),"skills":sorted(required),
            "practices":sorted(practices),"source":"@skills/cad-check-review/references/cad-method-index.json"}


def attachment(base, record):
    project = Path(record).expanduser().resolve(strict=True)
    if not project.is_file() or project.suffix.lower()!=".md":
        raise ValueError("项目入口需要原 Markdown 工作清单")
    info=catalogue(base)
    guide=project.parent/"AGENTS.md"
    text=guide.read_text(encoding="utf-8-sig") if guide.is_file() else ""
    line="<!-- CAD-CATALOGUE " + info["catalogue_key"] + " -->"
    marker="<!-- CAD-SKILL-DIRECTORY "
    end="<!-- /CAD-SKILL-DIRECTORY -->"
    attached=False
    if text.count(marker)==text.count(end)==1:
        # Verify original bytes, including the receiver's own CRLF convention.
        raw=guide.read_bytes().split(marker.encode(),1)[1]
        head,_,body=raw.partition(b"\n")
        checksum=head.rstrip(b"\r").removesuffix(b" -->").decode("ascii",errors="replace")
        body=body.partition(end.encode())[0]
        attached=(hashlib.sha256(body).hexdigest()==checksum and line.encode() in body and
                  ("当前项目清单："+project.name+"。").encode() in body)
    return {"record":str(project),"catalogue":info,"guide_current":attached,
            "next":"task <本次指令>" if attached else "start-project --record <原清单> --sync-guide"}
