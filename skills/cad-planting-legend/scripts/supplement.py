"""Insert ordinary AutoCAD planting graphics using the existing isolated CAD host."""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import math
import msvcrt
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unicodedata import normalize

DEFAULTS = Path(__file__).resolve().parents[1] / "receiver-resources"
COMPONENT = DEFAULTS / "CXPlantingHatchLibrary.dll"
CATALOG = DEFAULTS / "planting-catalog"
HOST = DEFAULTS / "private-cad-host"
FORBIDDEN_MODULES = ("cmloader", "lpwxkr", "sfdatamanager", "sflandscape", "sfpavement", "sfpaving")
PLANT_ROLES = ("tree", "shrub", "groundcover", "water", "legend")


def digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def key(value: str) -> str:
    return normalize("NFKC", value).strip().casefold()


def candidates(folder: Path, query: str) -> dict:
    inventory = load_json(folder / "易达随装填充索引.json")
    verified = load_json(folder / "index.json")["patterns"]
    term = key(query)
    native_matches = [pattern for pattern in verified if any(term in key(pattern.get(field) or "")
                      for field in ("plant_name", "pattern", "category"))]
    raw_matches = [pattern for pattern in inventory["patterns"] if term in key(pattern["name"])
                   or any(term in key(form) for form in pattern["plant_forms"])]
    return {"summary": {**inventory["summary"], "verified_catalog": len(verified)},
            "verified_matches": native_matches, "supplier_matches": raw_matches}


def resolve_plant(catalog: dict, plant: str) -> dict:
    matches = [item for item in catalog["patterns"]
               if key(item.get("plant_name") or "") == key(plant)]
    if not matches:
        raise ValueError(f"图库尚无已验证的植物名称 {plant}。用 search 查候选，也可以指定已核图案名")
    if len(matches) != 1:
        names = ", ".join(item["pattern"] for item in matches)
        raise ValueError(f"{plant} 对应多个已核纹样，请用 --pattern 选择其中之一：{names}")
    return matches[0]


def native_run(stages: Path, seed: Path, dll: Path, job: dict, stage: str, name: str, pat_dir: Path | None = None) -> dict:
    from private_cad import run_private
    from yida_qa import CAD, PROFILE, cad_text, write_script

    root = stages / stage
    root.mkdir()
    host_dwg = root / "host.dwg"
    shutil.copyfile(seed, host_dwg)
    receipt = root / "result.json"
    cfg = root / "job.json"
    cfg.write_text(json.dumps({**job, "receipt": str(receipt)}, ensure_ascii=False), encoding="utf-8")
    arx_log = root / "modules.tsv"
    script = root / "run.scr"
    pattern_lisp = cad_text(Path(name + ".pat"))
    ops = [
        "(vl-load-com)",
        f'(setq qaFile (open {cad_text(arx_log)} "w"))',
        '(setq qaDemand (getvar "DEMANDLOAD"))',
        '(setvar "DEMANDLOAD" 0)',
        f'(write-line (vl-princ-to-string (findfile {pattern_lisp})) qaFile)',
    ]
    if pat_dir:
        ops += [
            '(setq qaFiles (vla-get-Files (vla-get-Preferences (vlax-get-acad-object))))',
            '(setq qaSupport (vla-get-SupportPath qaFiles))',
            f'(vla-put-SupportPath qaFiles (strcat {cad_text(pat_dir)} ";" qaSupport))',
        ]
    ops += ["_.NETLOAD", cad_text(dll), "CXPLANTHATCHLIBRARY"]
    if pat_dir:
        ops.append("(vla-put-SupportPath qaFiles qaSupport)")
    ops += [
        '(write-line (vl-princ-to-string (arx)) qaFile)',
        '(close qaFile)',
        '(setvar "DEMANDLOAD" qaDemand)',
        "_.QUIT",
        "_N",
    ]
    write_script(script, ops)
    host = run_private(CAD, [host_dwg, "/nologo", "/nossm", "/p", PROFILE, "/b", script], root,
                       {"CX_PLANT_HATCH_JOB": str(cfg)}, 60, lambda _: None)
    if host["timed_out"] or host["exit_code"] != 0 or not receipt.is_file():
        raise RuntimeError(f"{stage} did not complete in the isolated AutoCAD host")
    available, modules = arx_log.read_text("gb18030").splitlines()
    if any(module in modules.lower() for module in FORBIDDEN_MODULES):
        raise RuntimeError("A YiDa module was loaded during verification")
    result = load_json(receipt)
    if result.get("status") != "ok":
        raise RuntimeError(result.get("error", f"{stage} failed"))
    return {**result, "host": host, "pat_found_at_start": available != "nil", "loaded_modules": modules}


def compile_pat(args, workspace: Path, seed: Path, dll: Path) -> tuple[Path, dict, dict, str]:
    if args.scale is None or not math.isfinite(args.scale) or args.scale <= 0:
        raise ValueError("An additional PAT needs a positive preview scale in a metre drawing")
    raw = args.pat.resolve(strict=True)
    if raw.name != args.pattern + ".pat":
        raise ValueError("The custom PAT filename needs to match the exact pattern name")
    style = hashlib.sha256(f"{digest(raw)}:{args.scale:.17g}".encode()).hexdigest()
    symbol = {"pattern": args.pattern, "block": "CX_PLANT_CUSTOM_" + style[:16].upper(), "scale": args.scale}
    local_pat = workspace / "PAT"
    local_pat.mkdir()
    shutil.copyfile(raw, local_pat / raw.name)
    swatch = workspace / "swatch.dwg"
    result = native_run(workspace, seed, dll, {"operation": "build", "patterns": [symbol], "output": str(swatch)},
                        "compile_pat", args.pattern, local_pat)
    return swatch, symbol, result, style


def insert(args) -> dict:
    source = args.drawing.resolve(strict=True)
    output = args.output.absolute()
    if source.suffix.lower() != ".dwg" or output.suffix.lower() != ".dwg" or output.exists():
        raise ValueError("Use an existing source DWG and a new output DWG")
    if args.outer is None and args.legend_at is None:
        raise ValueError("Select a model-space outer boundary, a legend insertion point, or both")
    if args.hole and not args.outer:
        raise ValueError("Hole handles require an outer boundary")
    if args.units_per_metre is not None and (not math.isfinite(args.units_per_metre) or args.units_per_metre <= 0):
        raise ValueError("Units per metre must be finite and positive")
    if args.legend_at and not all(math.isfinite(n) for n in args.legend_at):
        raise ValueError("Legend coordinates must be finite")
    if not args.outer and (args.fill_role or args.fill_layer):
        raise ValueError("A planting fill role or layer requires the selected outer boundary")
    if not args.legend_at and args.legend_layer:
        raise ValueError("A legend layer requires the legend insertion point")
    if args.receipt and (args.receipt.exists() or args.receipt.resolve() in (source, output.resolve())):
        raise ValueError("Use a new receipt file separate from the drawings")
    catalog = load_json(args.catalog / "index.json")
    selected_plant = None
    if args.plant:
        if args.pat:
            raise ValueError("--pat 用于新增独立纹样，请和 --pattern 一起使用")
        selected_plant = resolve_plant(catalog, args.plant)
        args.pattern = selected_plant["pattern"]
    known_pattern = selected_plant or next(
        (p for p in catalog["patterns"] if key(p["pattern"]) == key(args.pattern)), None)
    library = (args.catalog / catalog["dwg"]).resolve(strict=True)
    if digest(library) != catalog["dwg_sha256"]:
        raise ValueError("The CAD catalog drawing does not match its index")
    output.parent.mkdir(parents=True, exist_ok=True)
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.host_dir.resolve(strict=True)))
    from yida_qa import RUNS, profile_value

    dll = args.component.resolve(strict=True)
    source_hash = digest(source)
    with TemporaryDirectory(dir=output.parent, prefix=".plant-legend-") as scratch:
        workspace = Path(scratch)
        build = None
        variant = None
        with (RUNS / "profile.lock").open("a+b") as lock:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            if int(profile_value("DEMANDLOAD")[0]) != 0:
                raise RuntimeError("The dedicated CAD profile is not configured for isolated loading")
            if args.pat:
                donor, symbol, build, variant = compile_pat(args, workspace, library, dll)
                if known_pattern:
                    symbol["category"] = known_pattern.get("category")
            else:
                if args.scale is not None:
                    raise ValueError("--scale is only used when generating a swatch from a separate PAT")
                donor = library
                symbol = known_pattern
                if not symbol:
                    raise ValueError("Pattern is not in the verified catalog. Use search and provide its PAT if available")
                args.pattern = symbol["pattern"]
                variant = symbol.get("asset_stamp")
            draft = workspace / "draft.dwg"
            change = native_run(workspace, library, dll, dict(
                    operation="import", source=str(source), output=str(draft), library=str(donor),
                    library_sha256=digest(donor), catalog_stamp=variant, symbol=symbol, outer=args.outer, holes=args.hole,
                    legend_at=args.legend_at, units_per_metre=args.units_per_metre,
                    fill_role=args.fill_role, fill_layer=args.fill_layer, legend_layer=args.legend_layer),
                "insert", args.pattern)
            objects = change["imported"]
            placements = {row["handle"]: row["layer"] for row in (objects["fill"], objects["legend"]) if row}
            reopened = native_run(workspace, library, dll, {"operation": "verify_import", "source": str(draft),
                                                             "handles": list(placements)}, "reopen", args.pattern)
        if digest(source) != source_hash or digest(library) != catalog["dwg_sha256"]:
            raise RuntimeError("The source drawing or catalog changed during execution")
        report = {"source": str(source), "source_sha256": source_hash, "output": str(output),
                  "output_sha256": digest(draft), "plant_name": symbol.get("plant_name"), "pattern": args.pattern,
                  "ma_support_folder": str(args.catalog / "PAT") if not args.pat else str(args.pat.resolve().parent),
                  "component_sha256": digest(dll), "change": change, "reopen": reopened}
        if build:
            report["built_from_pat"] = {"file": str(args.pat.resolve()), "sha256": digest(args.pat), "native": build}
        rows = reopened["imported"]
        if {row["handle"]: row["layer"] for row in rows} != placements or any(
                row["hatch"]["pattern"] != args.pattern for row in rows):
            raise RuntimeError("The requested layers or pattern did not survive reopening")
        if objects["fill"] and next(row["hatch"] for row in rows if row["kind"] == "HATCH") != objects["fill"]:
            raise RuntimeError("The planted hatch's native boundaries or properties changed on reopening")
        draft.rename(output)
    if args.receipt:
        with args.receipt.open("x", encoding="utf-8") as proof:
            json.dump(report, proof, ensure_ascii=False, indent=2)
    return report


def assign_layers(args) -> dict:
    source = args.drawing.resolve(strict=True)
    output = args.output.absolute()
    if source.suffix.lower() != ".dwg" or output.suffix.lower() != ".dwg" or output.exists():
        raise ValueError("Use an existing source DWG and a new output DWG")
    if args.receipt and (args.receipt.exists() or args.receipt.resolve() in (source, output.resolve())):
        raise ValueError("Use a new receipt file separate from the drawings")
    project_layers = {}
    for mapping in args.layer:
        role, separator, name = mapping.partition("=")
        if not separator or role not in PLANT_ROLES or not name or role in project_layers:
            raise ValueError("Use one --layer role=已核项目层 per role")
        project_layers[role] = name
    assignments = [
        {"handle": handle, "role": role, "layer": project_layers.get(role)}
        for role in PLANT_ROLES for handle in getattr(args, role)
    ]
    if not assignments:
        raise ValueError("Pick at least one already identified drawing handle")
    if set(project_layers) - {row["role"] for row in assignments}:
        raise ValueError("Every supplied project layer needs a matching selected role")
    sys.path.insert(0, str(args.host_dir.resolve(strict=True)))
    from yida_qa import RUNS, profile_value

    dll = args.component.resolve(strict=True)
    source_hash = digest(source)
    output.parent.mkdir(parents=True, exist_ok=True)
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".plant-layers-") as scratch:
        workspace = Path(scratch)
        draft = workspace / "draft.dwg"
        with (RUNS / "profile.lock").open("a+b") as lock:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            if int(profile_value("DEMANDLOAD")[0]) != 0:
                raise RuntimeError("The dedicated CAD profile is not configured for isolated loading")
            change = native_run(workspace, source, dll, dict(
                operation="assign_layers", source=str(source), output=str(draft), layer_assignments=assignments),
                "assign_layers", "none")
            expected = [{field: row[field] for field in ("handle", "role", "layer")} for row in change["assigned"]]
            reopened = native_run(workspace, source, dll, dict(
                operation="verify_layers", source=str(draft), layer_assignments=expected), "reopen", "none")
        if digest(source) != source_hash:
            raise RuntimeError("The source drawing changed during execution")
        if len(change["assigned"]) != len(assignments) or len(reopened["assigned"]) != len(assignments):
            raise RuntimeError("The native layer assignment did not cover every selected handle")
        for row, saved in zip(change["assigned"], reopened["assigned"]):
            before = deepcopy(row["before"])
            before["root"]["layer"] = row["layer"]
            if before.get("hatch"):
                before["hatch"]["layer"] = row["layer"]
            if before != row["after"] or row["after"] != saved["after"] or row["layer_properties"] != saved["layer_properties"]:
                raise RuntimeError(f"Native geometry or block properties changed for handle {row['handle']}")
        report = {"source": str(source), "source_sha256": source_hash, "output": str(output),
                  "output_sha256": digest(draft), "component_sha256": digest(dll),
                  "change": change, "reopen": reopened}
        draft.rename(output)
    if args.receipt:
        with args.receipt.open("x", encoding="utf-8") as proof:
            json.dump(report, proof, ensure_ascii=False, indent=2)
    return report


def export_pat_package(args) -> dict:
    folder = args.catalog.resolve(strict=True)
    index = load_json(folder / "index.json")
    drawing = folder / index["dwg"]
    if digest(drawing) != index["dwg_sha256"]:
        raise ValueError("The library DWG does not match its index")
    source = folder / "PAT"
    entries = []
    for row in index["patterns"]:
        sample = source / Path(row["pat"]).name
        if digest(sample) != row["sha256"]:
            raise ValueError(f"PAT checksum differs: {sample.name}")
        entries.append({"file": sample.name, "sha256": row["sha256"]})
    output = args.output.absolute()
    if output.exists():
        raise ValueError("Choose a new package directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    csc = Path("C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe")
    with TemporaryDirectory(dir=output.parent, prefix=".pat-package-") as stage:
        root = Path(stage) / "package"
        pat = root / "PAT"
        pat.mkdir(parents=True)
        for row in entries:
            shutil.copyfile(source / row["file"], pat / row["file"])
        shutil.copyfile(drawing, root / drawing.name)
        (root / "pat-manifest.json").write_text(json.dumps(
            {"library_revision": index["dwg_sha256"], "patterns": entries}, ensure_ascii=False, indent=2), "utf-8")
        script = Path(__file__).with_name("InstallPlantingPat.cs")
        result = subprocess.run([str(csc), "/nologo", "/platform:anycpu", "/target:exe", "/codepage:65001",
                                 "/reference:System.Web.Extensions.dll", "/out:" + str(root / "配置绿化PAT.exe"), str(script)],
                                capture_output=True, timeout=30)
        if result.returncode:
            raise RuntimeError((result.stdout+result.stderr).decode("gb18030", errors="replace"))
        (root / "使用说明.txt").write_text(
            "将整个文件夹带到目标 Windows 电脑，双击「配置绿化PAT.exe」。\n"
            "配置程序为当前用户的默认 AutoCAD 配置复制 PAT 到本机并写入支持路径。"
            "CAD 若已打开，下一次启动读取新配置。CAD 从未启动过时，先启动并关闭一次后运行本程序。\n"
            "图例从本目录的 DWG 左区复制原生填充和边框。回到目标图用 MA 点选源填充，再点目标填充。"
            "可在普通 CAD 的属性面板修改填充比例。\n"
            "用 --discover 可查看配置目标。多个 CAD 版本时可用 --release、--product 或 --profile 定向。"
            "遇到同名的不同 PAT，程序会报告已有文件路径。\n", "utf-8-sig")
        root.rename(output)
    return {"package": str(output), "pattern_count": len(entries),
            "installer": str(output / "配置绿化PAT.exe"), "library": str(output / drawing.name)}


def configure_pat(args) -> dict:
    package = args.catalog / "普通CAD_PAT配置包"
    tool = package / "配置绿化PAT.exe"
    command = [str(tool)]
    if args.discover:
        command.append("--discover")
    for option in ("release", "product", "profile", "destination", "receipt"):
        value = getattr(args, option)
        if value is not None:
            command.extend(["--" + option, str(value)])
    result = subprocess.run(command, cwd=package, capture_output=True, stdin=subprocess.DEVNULL,
                            encoding="utf-8", check=False, timeout=90)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "PAT setup did not complete")
    return json.loads(result.stdout.lstrip("﻿"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    commands = parser.add_subparsers(dest="mode", required=True)
    search = commands.add_parser("search")
    search.add_argument("query")
    portable = commands.add_parser("export-pat-package")
    portable.add_argument("--output", type=Path, required=True)
    setup = commands.add_parser("configure-pat", help="Stage PAT files locally and persist the selected AutoCAD support path")
    setup.add_argument("--discover", action="store_true")
    setup.add_argument("--release")
    setup.add_argument("--product")
    setup.add_argument("--profile")
    setup.add_argument("--destination", type=Path)
    setup.add_argument("--receipt", type=Path)
    run = commands.add_parser("insert")
    run.add_argument("--drawing", type=Path, required=True)
    run.add_argument("--output", type=Path, required=True)
    name = run.add_mutually_exclusive_group(required=True)
    name.add_argument("--plant")
    name.add_argument("--pattern")
    run.add_argument("--outer")
    run.add_argument("--hole", action="append", default=[])
    run.add_argument("--legend-at", nargs=3, type=float)
    run.add_argument("--units-per-metre", type=float)
    run.add_argument("--fill-role", choices=PLANT_ROLES[1:4])
    run.add_argument("--fill-layer")
    run.add_argument("--legend-layer")
    run.add_argument("--pat", type=Path)
    run.add_argument("--scale", type=float)
    run.add_argument("--receipt", type=Path)
    run.add_argument("--host-dir", type=Path, default=HOST)
    run.add_argument("--component", type=Path, default=COMPONENT)
    assign = commands.add_parser("assign-layers", help="Classify confirmed existing entities by handle in a new drawing")
    assign.add_argument("--drawing", type=Path, required=True)
    assign.add_argument("--output", type=Path, required=True)
    assign.add_argument("--layer", action="append", default=[], metavar="ROLE=NAME")
    for role in PLANT_ROLES:
        assign.add_argument(f"--{role}", action="append", default=[], metavar="HANDLE")
    assign.add_argument("--receipt", type=Path)
    assign.add_argument("--host-dir", type=Path, default=HOST)
    assign.add_argument("--component", type=Path, default=COMPONENT)
    args = parser.parse_args()
    try:
        if args.mode == "search":
            result = candidates(args.catalog,args.query)
        elif args.mode == "configure-pat":
            result = configure_pat(args)
        elif args.mode == "export-pat-package":
            result = export_pat_package(args)
        elif args.mode == "assign-layers":
            result = assign_layers(args)
        else:
            result = insert(args)
    except (ValueError, RuntimeError, OSError, KeyError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
