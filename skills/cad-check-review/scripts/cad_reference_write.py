"""Apply native CAD reference styles to an isolated drawing with the registered Core Console."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4

from cad_saved_file import verify
from reference_drafting import check_style_fields, compare_native_support


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def record(path, data):
    temp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def arguments(parser, bindings=None):
    parser.add_argument("--input-dwg", type=Path, required=True, help="已保存的输入 DWG")
    if bindings is None:
        parser.add_argument("--job", type=Path, required=True, help="原生母样与目标句柄 JSON")
    else:
        bindings.add_argument("--job", type=Path, help="原生母样与目标句柄 JSON")
    parser.add_argument("--run-dir", type=Path, required=bindings is None, help="本批独用的新目录；同批重入复用回执")
    parser.add_argument("--cad-dir", type=Path, help="已验证的 AutoCAD 2021 安装目录")
    parser.add_argument("--prepared", type=Path, help="已有原59证据 prepare 输出时直接绑定同批参数")
    parser.add_argument("--reopen", action="store_true", help="另开后台进程只读核刚保存的候选")
    return parser


ROLES = {"control_point", "axis_leader", "station_support", "create_control_point"}


def check_job(job):
    rows = job.get("rows")
    if job.get("schema") != 1 or not re.fullmatch(r"[0-9a-fA-F]{64}", str(job.get("input_sha256", ""))):
        raise ValueError("作业缺输入 DWG 的完整 SHA-256 或版本不受支持")
    if not isinstance(rows, list) or not rows:
        raise ValueError("需要至少一组原生母样与目标")
    targets, donors, new_anchors = set(), set(), set()
    modes = {row.get("role") == "create_control_point" for row in rows if isinstance(row, dict)}
    if len(modes) != 1 or not all(isinstance(row, dict) for row in rows):
        raise ValueError("首次生成与既有组修样分批执行")
    for row in rows:
        role = row.get("role")
        if role not in ROLES or not isinstance(row.get("target"), str) or not row["target"].strip():
            raise ValueError("需明确目标与支持的角色")
        if "authorized_style_fields" in row:
            check_style_fields(role,row["authorized_style_fields"])
        parts = {"text", "leader", "marker"} if role in ("control_point", "create_control_point") else {"text", "leader"}
        for key in ("source", "dest"):
            group = row.get(key)
            if role == "create_control_point" and key == "dest":
                if not isinstance(group, dict) or set(group) != {"anchor", "owner", "text"}:
                    raise ValueError("首次生成需给纸空间目标、真实三维落点和显示字串")
                anchor = group["anchor"]
                if not isinstance(anchor, list) or len(anchor) != 3 or not all(
                        type(n) in (int, float) and math.isfinite(n) for n in anchor):
                    raise ValueError("落点需三个有限坐标")
                if (not isinstance(group["text"], str) or not group["text"].strip()
                        or not re.fullmatch("[1-9A-Fa-f][0-9A-Fa-f]*", str(group["owner"]))):
                    raise ValueError("缺有效纸空间目标或原生显示文字")
                identity = (group["owner"].upper(), tuple(anchor))
                if identity in new_anchors:
                    raise ValueError("同一目标纸空间的同一落点重复创建")
                new_anchors.add(identity)
                continue
            if not isinstance(group, dict) or not parts <= group.keys() or group.keys() - (parts | {"viewport"}):
                raise ValueError(f"{row['target']} 的 {key} 原生组件不全或有未知组件")
            if not all(isinstance(h, str) and re.fullmatch("[1-9A-Fa-f][0-9A-Fa-f]*", h) for h in group.values()):
                raise ValueError("只接受有效的原生十六进制句柄")
            handles = {group[p].upper() for p in parts}
            if len(handles) != len(parts) or group.get("viewport", "").upper() in handles:
                raise ValueError("同组原生组件句柄重复")
            if key == "dest":
                if handles & targets:
                    raise ValueError("目标组件重复写入")
                targets.update(handles)
            else:
                donors.update(handles)
    if targets & donors:
        raise ValueError("目标与本批受保护的母样重叠")


def bind_prepared(job, prepared):
    if not prepared:
        return
    if isinstance(prepared, Path):
        prepared = read(prepared)
    if prepared.get("stage") != "prepare" or not prepared.get("ok"):
        raise ValueError("参数准备结果仍有待核项")
    roles = {"plan_control_point":"control_point", "plan_axis_leader":"axis_leader",
             "toe_break_station":"station_support"}
    plans = {}
    for part in prepared["generation"]:
        if part["kind"] != "style" or part["role"] not in roles:
            raise ValueError("该参数批含其它工序，请选当前要写的原条")
        key = (part["view"], part["target"], roles[part["role"]])
        if key in plans:
            raise ValueError("生成参数重复绑定同一目标")
        plans[key] = part
    if len(plans) != len(job["rows"]):
        raise ValueError("待写范围与本批准备的母样目标未一一对应")
    for row in job["rows"]:
        role = "control_point" if row["role"] == "create_control_point" else row["role"]
        part = plans.pop((row["view"], row["target"], role), None)
        if not part:
            raise ValueError("写入项的角色、目标或图位偏离准备结果")
        source = {v.upper() for k, v in row["source"].items() if k != "viewport"}
        if source != {h.upper() for h in part["source_handles"]}:
            raise ValueError("实际写入指定了不同的母样原生对象")
        fields = part.get("authorized_style_fields")
        if fields is not None:
            check_style_fields(row["role"], fields)
            if "authorized_style_fields" in row and set(row["authorized_style_fields"]) != set(fields):
                raise ValueError("实际写入改动字段偏离准备阶段授权")
            row["authorized_style_fields"] = fields
        comparison = part.get("support_comparison", {})
        if comparison.get("input_sha256"):
            destination = {v.upper() for k, v in row["dest"].items() if k != "viewport"}
            if (comparison["input_sha256"] != job["input_sha256"] or
                    destination != {h.upper() for h in comparison["target_handles"]}):
                raise ValueError("承托分析对应另一个保存版或目标句柄")
        row["reference_key"] = part["reference_key"]
        row["method_role"] = part["role"]
        row["expected_parameters"] = part["parameters"]
        row["target_paper_scale"] = part["target_paper_scale"]
        row["source_paper_scale"] = part["source_paper_scale"]
    job["requirements_revision"] = prepared["requirements_revision"]


def build_module(cad, clone=False):
    sources = [Path(__file__).with_name("ReferenceStyleWriter.cs")]
    if clone:
        sources.append(Path(__file__).with_name("ReferenceControlClone.cs"))
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    api = [cad / name for name in ("acdbmgd.dll", "acmgd.dll", "accoremgd.dll")]
    stamp = [*(digest(src) for src in sources), *(str(p.resolve())+":"+str(p.stat().st_mtime_ns)+":"+str(p.stat().st_size)
                               for p in [compiler, *api])]
    key = hashlib.sha256(json.dumps(stamp).encode()).hexdigest()[:32]
    root = Path(os.environ["LOCALAPPDATA"]) / "Temp/cad_ref_style" / key
    root.mkdir(parents=True, exist_ok=True)
    dll = root / "ReferenceStyleWriter.dll"
    if not dll.is_file():
        with tempfile.TemporaryDirectory(dir=root) as temp:
            built = Path(temp) / dll.name
            args = [str(compiler), "/nologo", "/target:library", "/out:"+str(built),
                    *(f"/r:{p}" for p in api), "/r:System.Web.Extensions.dll", *(str(src) for src in sources)]
            result = subprocess.run(args, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:
                raise ValueError("CAD 模块编译失败 "+(result.stdout+result.stderr).decode(errors="replace")[-1600:])
            if not dll.exists():
                try:
                    os.rename(built, dll)
                except FileExistsError:
                    pass
    return dll


@contextmanager
def exclusive(run):
    import msvcrt
    # Windows releases this byte lock if the launching process exits.
    with (run / ".writer.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise ValueError("本批后台写入尚在执行") from exc
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def launch(cad, module, drawing, command, native_result):
    run = drawing.parent
    # SCR command text remains ASCII even when the DWG, CAD installation or user
    # directory has a Unicode name. NETLOAD resolves the local DLL by its full path.
    with tempfile.TemporaryDirectory(prefix="cad_ref_") as tmp:
        loader = Path(tmp) / "run.scr"
        binary = os.path.normpath(str(module))
        if not binary.isascii():
            import ctypes
            buf = ctypes.create_unicode_buffer(32768)
            length = ctypes.windll.kernel32.GetShortPathNameW(binary, buf, len(buf))
            if not length or length >= len(buf) or not buf.value.isascii():
                raise ValueError("无法为模块解析有效的 ASCII 加载路径")
            binary = buf.value
        loader.write_bytes((f'_.NETLOAD "{binary}"\r\n{command}\r\n_.QUIT\r\n_Y\r\n').encode("ascii"))
        with (run / (command+".log")).open("wb") as log:
            try:
                result = subprocess.run([str(cad/"accoreconsole.exe"), "/i", str(drawing), "/s", str(loader),
                                     "/l", "en-US"], cwd=run, stdout=log, stderr=subprocess.STDOUT,
                                    creationflags=subprocess.CREATE_NO_WINDOW, timeout=120)
            except subprocess.TimeoutExpired as exc:
                raise ValueError(f"{command} 超时，专属进程已结束。请核原生回执与 {command}.log") from exc
        if result.returncode or not native_result.is_file():
            raise ValueError(f"{command} 无成功原生回执（退出码 {result.returncode}），见 {command}.log")
        native = read(native_result)
        if native.get("status") in ("error", "mismatch"):
            raise ValueError(f"{command}: {native.get('error') or native.get('reason') or native.get('status')}；{native_result}")
        return native


def linked_writes(job, native, candidate_sha, comparisons=None):
    """Return direct written evidence for reference_drafting; do not fabricate a review."""
    results = {row["target"]: row for row in native["rows"]}
    if len(results) != len(job["rows"]) or len(native["rows"]) != len(results):
        raise ValueError("原生回执未逐组覆盖本批目标")
    bindings = []
    for row in job["rows"]:
        actual = results[row["target"]]
        if not row.get("method_role"):
            continue
        if actual.get("reference_key") != row["reference_key"]:
            raise ValueError(f"{row['target']} 的写入回执未确认实际母样版")
        group = actual.get("output_handles") or actual["dest"]
        handles = [group[k] for k in ("text", "leader", "marker") if group.get(k)]
        if not handles:
            raise ValueError("原生落图回执缺目标句柄")
        bindings.append(dict(target=row["target"], view=row["view"], role=row["method_role"],
                             reference_key=row["reference_key"], parameters=row["expected_parameters"],
                             drawing_sha256=candidate_sha, handles=handles))
        if comparisons and row["target"] in comparisons:
            bindings[-1]["support_comparison"] = comparisons[row["target"]]
        if "style_action" in actual:
            bindings[-1]["style_action"] = actual["style_action"]
            bindings[-1]["actual_style_fields"] = actual.get("changes", [])
    return bindings


def discard_working_copy(directory):
    # Only our fixed input and its auto-created backup. The saved candidate and
    # the native receipts stay available to the project and independent reviewer.
    for name in ("input.dwg", "input.bak"):
        (directory / name).unlink(missing_ok=True)


def run(args, validate=None, *, job=None, prepared=None):
    source = args.input_dwg.resolve(strict=True)
    if not args.run_dir:
        raise ValueError("本次有实际写入，请指定工作副本的 --run-dir")
    work = args.run_dir.resolve()
    if job is None:
        job = read(args.job.resolve(strict=True))
    if not isinstance(job, dict):
        raise ValueError("原生作业须为 JSON 对象")
    check_job(job)
    bind_prepared(job, prepared or args.prepared)
    if validate:
        validate(job)
    if source.suffix.lower() != ".dwg" or not verify(source, job["input_sha256"])["matches"]:
        raise ValueError("输入 DWG 版本与作业不符")
    if source.parent == work or (args.job and args.job.resolve().parent == work):
        raise ValueError("输入与作业须位于独立输出目录之外")
    cad = (args.cad_dir or Path(os.environ["ProgramFiles"])/"Autodesk/AutoCAD 2021").resolve(strict=True)
    if not (cad/"accoreconsole.exe").is_file():
        raise ValueError("需要已安装的 AutoCAD 2021 Core Console")
    clone = job["rows"][0]["role"] == "create_control_point"
    work.mkdir(parents=True, exist_ok=True)
    with exclusive(work):
        manifest = work / "reference-job.json"
        receipt = work / "saved.json"
        job_bytes = json.dumps(job, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
        job_sha = hashlib.sha256(job_bytes).hexdigest()
        if manifest.exists() and digest(manifest) != job_sha:
            raise ValueError("此目录已有其他版本作业")
        module = build_module(cad, clone)
        build_id = module.parent.name
        if receipt.exists():
            saved = read(receipt)
            if saved.get("module_build") != build_id:
                raise ValueError("本次模块已有修订，请在新副本目录按新版本执行")
            if (saved["job_sha256"] != job_sha or saved["input_sha256"] != job["input_sha256"] or
                    not verify(Path(saved["drawing"]), saved["drawing_sha256"])["matches"]):
                raise ValueError("已有保存回执与本批输入或输出不符")
        else:
            if any(p.name != ".writer.lock" for p in work.iterdir()):
                raise ValueError("此目录已有运行痕迹，先查原生回执或错误日志")
            manifest.write_bytes(job_bytes)
            working_copy = work / "input.dwg"
            shutil.copyfile(source, working_copy)
            if not verify(working_copy, job["input_sha256"])["matches"]:
                raise ValueError("复制期间输入版本发生变化")
            native_file = work / "reference-result.json"
            native = launch(cad, module, working_copy, "CADREFCLONE" if clone else "CADREFAPPLY", native_file)
            status = native.get("status")
            if status not in ("saved", "unchanged"):
                raise ValueError("原生回执未确认已保存或确无改动")
            drawing = work / "candidate.dwg" if status == "saved" else source
            saved = dict(status=status, module_build=build_id, job_sha256=job_sha, input_sha256=job["input_sha256"],
                         drawing=str(drawing), drawing_sha256=digest(drawing) if status=="saved" else job["input_sha256"],
                         native_receipt=str(native_file), changed_count=native["changed_count"])
            comparisons = {r["target"]: analysis for r in native["rows"]
                           if (analysis := compare_native_support(r)) is not None}
            if comparisons:
                saved["support_comparisons"] = comparisons
            saved["written"] = linked_writes(job, native, saved["drawing_sha256"], comparisons)
            record(receipt, saved)
            discard_working_copy(work)
        if args.reopen and not saved.get("reopened"):
            # Core Console can write to its input on exit. Check an independent
            # copy so that an exit-time write can never change the deliverable.
            verify_dir = work / "reopen"
            verify_dir.mkdir(exist_ok=False)
            reopened = verify_dir / "input.dwg"
            shutil.copyfile(saved["drawing"], reopened)
            if not verify(reopened, saved["drawing_sha256"])["matches"]:
                raise ValueError("重开副本与实际保存版本不一致")
            shutil.copyfile(manifest, verify_dir / manifest.name)
            native_file = verify_dir / "reference-check.json"
            if clone:
                shutil.copyfile(saved["native_receipt"], verify_dir/"reference-result.json")
            verified = launch(cad, module, reopened,
                              "CADREFCLONECHECK" if clone else "CADREFCHECK", native_file)
            if verified.get("status") != "verified":
                raise ValueError("同版重开未证实原生目标与母样一致")
            saved.update(reopened=True, reopen_receipt=str(native_file))
            record(receipt, saved)
            discard_working_copy(verify_dir)
        return saved


if __name__ == "__main__":
    try:
        print(json.dumps(run(arguments(argparse.ArgumentParser(description=__doc__)).parse_args()),
                         ensure_ascii=False, indent=2))
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
