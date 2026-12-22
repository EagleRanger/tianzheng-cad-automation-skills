"""Single entry to the installed CAD method library. No implicit DWG writes."""
import argparse
import hashlib
import re
import shutil
import json
import os
from pathlib import Path
import subprocess
import tempfile
import sys
from urllib.parse import urlparse

SELF = Path(__file__).resolve().parents[1]
EXTRA_METHODS = {"tianzheng-batch-polyline-dimension", "tianzheng-planting-annotation",
                 "cad-planting-legend"}
ACTIONS = {
    "sheet-preflight": ("cad-check-review","cad_sheet_preflight.py"),
    "north-layout": ("cad-layout-sheet","north_layout.py"),
    "river-labels": ("cad-tianzheng-automation","river_notes/river_after_tiling.py"),
    "viewport-text": ("cad-tianzheng-automation","river_notes/viewport_text.py"),
    "planting-layout": ("cad-tianzheng-automation","plant_print/run.py"),
    "repair-existing": ("cad-tianzheng-automation","repair_existing.py"),
    "relations": ("cad-check-review","cad_relation_audit.py"),
    "corrections": ("cad-check-review","cad_corrections.py"),
    "feedback": ("cad-check-review","cad_feedback.py"),
    "paving-sync": ("cad-check-review","paving_links.py"),
    "refine-edge": ("cad-check-review","refine_visible_edge.py"),
    "reduce-edge": ("cad-check-review","simplify_visible_edge.py"),
    "trace-edge": ("cad-check-review","trace_visible_edge.py"),
    "fit-junction": ("cad-check-review","junction_placement.py"),
    "trace-corridor": ("cad-check-review","corridor_material.py"),
    "section-index": ("cad-check-review","section_index.py"),
    "section-generate": ("cad-check-review","section_native/generate_section.py"),
    "section-sample": ("cad-check-review","bind_section_sample.py"),
    "project-audit": ("cad-tianzheng-automation","cad_project_audit.py"),
    "annotation-repair": ("cad-check-review","annotation_repair.py"),
    "coordinate-clearance": ("cad-check-review","coordinate_clearance.py"),
    "grid-dimensions": ("cad-dimension-annotation","grid_dimensions.py"),
    "dimension-repair": ("cad-dimension-annotation","dimension_repair.py"),
    "plan-layout": ("cad-dimension-annotation","plan_layout.py"),
    "planting": ("cad-tree-group-annotation", "planting_batch.py"),
    "hatch-cut": ("cad-area-hatch", "audit_hatch_cut.py"),
    "native-style": ("cad-check-review", "cad_reference_write.py"),
}
HELP = """CAD 天正自动化
python scripts/cad.py doctor                     检查当前安装、命令和方法库
python scripts/cad.py sheet-preflight --job 布图清单.json  首排同图种视口、图外漏项及纸面内容检查
python scripts/cad.py north-layout --job 任务.json --out 新目录 [--apply]    指北针按实际图框留白，旋转角与北字联排
python scripts/cad.py river-labels --job 任务.json --out 新目录 [--apply]  分幅后按原测河岸标河名及流向
python scripts/cad.py viewport-text --job 字高任务.json --out 新目录 [--trial]    全视口有效字高检查，试排仅写副本
python scripts/cad.py planting-layout 关联.json --out 新目录    既有图全组乔木与地被联排、重开及实印
python scripts/cad.py repair-existing --job 返修.json --out 新目录    旧角尺及乔木引线原生返修、重开、实印
python scripts/cad.py relations --help            关系库只读核对、副本迁移和跨幅去重
python scripts/cad.py project-check --record 项目/清单.md    只读核共用模块目录
python scripts/cad.py trials --db 返修台账 --batch 批次号    只读对照实际进度、耗时及用量
python scripts/cad.py next --record 原清单.md --node 节点号    按原计划只取当前一步
python scripts/cad.py project-check --record 原清单.md --sheets 图纸目录.csv   按图号核做法
python scripts/cad.py task "本次实际要求"         定位图种、当前做法或命令，只读
python scripts/cad.py --sheet-kind 种植平面图 --practice plant --compact
python scripts/cad.py session describe inspect   只查看一项已安装的原生命令合同
python scripts/cad.py session --state 状态.json status --id 原号 --wait 20 --compact
python scripts/cad.py companions                 查自家仓库配套 Skill 与本机安装位置
python scripts/cad.py start-project --record 项目/工作清单.md   建立或识别唯一项目清单
python scripts/cad.py corrections --record 原清单.md --node 节点号    查原整改项、图位、对象和供稿来源
python scripts/cad.py feedback status --record 原清单.md    查共用缺陷开发回传与原项目实测路径
python scripts/cad.py collaboration --help         查看原计划及跨对话交接命令
python scripts/cad.py --sheet-kind "竖向索引图"   按图种查起稿材料、绘制步骤及实印检查
python scripts/cad.py --workflow --compact        查看短目录；去掉 --compact 展开工序
python scripts/cad.py --module dimension          读一个专项和已登记实现
python scripts/cad.py --query "标高 引出 默认字体" --compact  按现象查已有做法
python scripts/cad.py --assemble-project examples/project.json
python scripts/cad.py --annotation-request 作业.json  生成本幅应标任务和局部省标决定
python scripts/cad.py annotation-repair 原生读回.json 返修.json   仅生成有差异的原生修改参数
python scripts/cad.py coordinate-clearance 范围.json 读回.json   核指定坐标外引与尺寸的实墨净距
python scripts/cad.py paving-sync trial --native --job 作业.json --out 新目录    广场共边顺弧、关联填充、图层置顶和复印
python scripts/cad.py paving-sync --help      随实边联动铺装接点与填充，查重开缺口
python scripts/cad.py refine-edge --help      识别树冠与阴影，按目标精度复拟单侧路缘
python scripts/cad.py reduce-edge --help      从同版单侧边线试减自由接点，输出可编辑多段线
python scripts/cad.py trace-edge --help       只描可见单侧实边，输出直线与真弧 DXF
python scripts/cad.py fit-junction --job 路口.json --out 比选.json   主路有限段接点试位及双侧复核
python scripts/cad.py trace-corridor --help   彩平主路断面取边复核
python scripts/cad.py section-index --job 剖切索引.json --out 参数.json  两端标剖号，独立编号指向详图
python scripts/cad.py project-audit --section-index 剖切索引.json --readback 重开.json --out 核查.json
python scripts/cad.py section-generate --job 断面作业.json --out 新目录 [--parameters 人工调整.json] [--apply]  从真实剖轴、平面交点和母样生成断面
python scripts/cad.py section-sample --help   复核历史断面、原生量端、图例与试样
python scripts/cad.py project-audit --help    目录、历史成册与本次成果核对
python scripts/cad.py project-audit --execution 保存稿.dwg [--dispatch 原派发.json]  只读核地被写入路径及实际模块
python scripts/cad.py project-audit --controls 检查依据.json   同版核分幅、索引落点、标高、图层、字号实墨和半径贴杆
python scripts/cad.py project-audit --page-sources 本次页源.json --against 上轮页源.json --returned 原退图号  核退回旧页沿用、实际差量和尺寸笔画
python scripts/cad.py project-audit --relations 输入.json --out 核验.json   按对象、图种与视口比对应有和实有
python scripts/cad.py grid-dimensions --drawing 净底板.dwg --area 节点名 --out 新目录    完成网格尺寸定位
python scripts/cad.py plan-layout --job 作业.json --out 新目录 [--apply]  同版园建边界、局部角尺、坐标和双岸河名联排
python scripts/cad.py dimension-repair 同版方案.json --joint-bands  真弧角尺和半径分边联排，或保留原尺带只校正居中字位
python scripts/cad.py dimension-repair 保存回执.json --handle 原生句柄   局部尺寸审美
python scripts/cad.py planting write 作业.json     按实际载荷预检树组与地被
python scripts/cad.py planting groups 输入.json    从全部树心找漏组，核实际通道及邻注
python scripts/cad.py planting turns 全组.json --dwg 保存稿.dwg    独立查全组转角、横托和邻注
python scripts/cad.py planting regroup 输入.json   按核实的同版局部组生成原生参数与写前检查
python scripts/cad.py dimension-repair 重开.json --tick-contact   查角尺弧端与斜划中心
python scripts/cad.py planting saved 作业.json --dwg 保存稿.dwg --readback 原生读回.json
python scripts/cad.py hatch-cut 请求.json          复核内孔扣量，只读
python scripts/cad.py native-style --help         查看原生写入参数，显式调用才执行
python scripts/cad.py methods-help                查看原读取器全部选项
可用 --skills-root 目录 指向同批安装的专项。CAD_AUTOMATION_ROOT 可指定项目工具库。"""


def skill_root(chosen):
    if chosen or os.environ.get("CAD_SKILLS_ROOT"):
        return Path(chosen or os.environ["CAD_SKILLS_ROOT"]).expanduser().resolve()
    return SELF.parent


def project_guide(base, record, *, enable, catalogue_key):
    marker=b"<!-- CAD-SKILL-DIRECTORY "
    end=b"<!-- /CAD-SKILL-DIRECTORY -->"
    target=record.parent/"AGENTS.md"
    # Historical records are read-only until the caller explicitly adopts the guide.
    if not enable and (not target.is_file() or marker not in target.read_bytes()):
        return {"status":"available","enable":"start-project --record <原清单> --sync-guide"}
    if target.is_symlink() or (target.exists() and target.stat().st_nlink!=1):
        return {"status":"existing_link_preserved","path":str(target)}
    # Use the same project writer lock as plan updates, including concurrent initializations.
    sys.path.insert(0,str(base/"cad-check-review"/"scripts"))
    try:
        from cad_sheet_review import project_lock
    finally:
        sys.path.pop(0)
    with project_lock(record.parent):
        return _update_guide(base, record, target, marker, end, catalogue_key)


def _update_guide(base, record, target, marker, end, catalogue_key):
    if target.is_symlink() or (target.exists() and target.stat().st_nlink!=1):
        return {"status":"existing_link_preserved","path":str(target)}
    before=target.read_bytes() if target.exists() else b""
    try:
        before.decode("utf-8-sig")
    except UnicodeDecodeError:
        return {"status":"existing_encoding_preserved","path":str(target)}
    newline=b"\r\n" if b"\r\n" in before else b"\n"
    lines=["## CAD 项目入口", "", "当前项目清单："+record.name+"。从本机已安装的 cad-tianzheng-automation 目录运行 scripts/cad.py。",
           "<!-- CAD-CATALOGUE "+catalogue_key+" -->",
           "全项目共用模块目录。运行 `python scripts/cad.py --workflow --compact` 看当前目录；本项目只维护范围、母样、参数、角色及进度。",
           "原单用 `python scripts/cad.py next --record 原清单.md --node 节点号` 取当前一步。新要求用 `python scripts/cad.py task '本次要求'`，按 next 取本步；指定做法用 --method-id。",
           "执行、独审发现共用程序或规则缺陷，直接用 cad.py feedback report --record 原清单.md --input 缺陷.json --queue 回开发。开发沿原号回原执行实测，按首次原生回执发送。普通返修留项目。角色沿用项目协作绑定。",
           "同一聊天复用已读做法用 --if-practice-key。按当前宿主的 session capabilities 选择支持的命令；以原生结果和同版图面验收。"]
    body=newline.join(l.encode("utf8") for l in lines)+newline
    block=marker+hashlib.sha256(body).hexdigest().encode()+b" -->"+newline+body+end
    if marker in before or end in before:
        match=re.search(re.escape(marker)+rb"([0-9a-f]{64}) -->\r?\n(.*?)"+re.escape(end),before,re.S)
        if (not match or before.count(marker)!=1 or before.count(end)!=1 or
                hashlib.sha256(match[2]).hexdigest().encode()!=match[1]):
            return {"status":"edited_block_preserved","path":str(target)}
        after=before[:match.start()]+block+before[match.end():]
    else:
        after=before+(newline*2 if before else b"")+block+newline
    if before==after: return {"status":"current","path":str(target)}
    with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as stream:
        temp=Path(stream.name);stream.write(after);stream.flush();os.fsync(stream.fileno())
    try:
        if target.exists():
            if target.read_bytes()!=before: raise ValueError("项目入口已被更新，保留并重新读取")
            shutil.copymode(target,temp);os.replace(temp,target)
        elif os.name=="nt": os.rename(temp,target)
        else: os.link(temp,target)
    finally: temp.unlink(missing_ok=True)
    return {"status":"installed","path":str(target),"bytes":len(block)}


def start_project(base, argv):
    parser = argparse.ArgumentParser(prog="cad.py start-project", description="使用显式指定的项目清单；已有文件保持原文。")
    parser.add_argument("--record", required=True, type=Path, help="项目根内的正式 Markdown 清单路径")
    parser.add_argument("--with-loop", action="store_true", help="调用已安装的 project-reasoning-loop 初始化本项目")
    parser.add_argument("--sync-guide",action="store_true",help="让已有项目也采用短目录")
    args = parser.parse_args(argv)
    path = args.record.expanduser().resolve()
    if path.suffix.lower() != ".md" or path.is_dir() or path.name.lower()=="agents.md":
        raise ValueError("请选择本项目的 Markdown 工作清单")
    from project_catalogue import catalogue
    contract = catalogue(base)
    optional = companion_entry(base,"project-reasoning-loop")
    init = optional.parent/"scripts/init_project.py" if optional else None
    if args.with_loop and (init is None or not init.is_file()):
        raise ValueError("完整 Project Loop 从 companions 列出的自家仓库安装。单清单可省略 --with-loop")
    template = (base / SELF.name / "examples/project-record.md").read_bytes()
    path.parent.mkdir(parents=True, exist_ok=True)
    created = False
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            temp = Path(tmp.name)
            tmp.write(template)
            tmp.flush()
            os.fsync(tmp.fileno())
        try:
            if os.name == "nt":
                os.rename(temp,path)
            else:
                os.link(temp,path)
            created = True
        except FileExistsError:
            pass
        finally:
            temp.unlink(missing_ok=True)
    has_current=False
    with path.open(encoding="utf-8-sig") as record:
        for line in record:
            current,marker,_=line.partition("<!-- HISTORY_BEGIN -->")
            if "<!-- CTX:common -->" in current:
                has_current=True
                break
            if marker:
                break
    if args.with_loop:
        subprocess.run([sys.executable,"-B","-X","utf8",str(init),"--root",str(path.parent)],
                       check=True, stdout=sys.stderr)
    guide=project_guide(base,path,enable=created or args.sync_guide,catalogue_key=contract["catalogue_key"])
    print(json.dumps({"feedback":"cad.py feedback status --record \""+str(path)+"\"","record":str(path), "created":created,"project_guide":guide,"catalogue_key":contract["catalogue_key"],"kernel_sha256":contract["kernel_sha256"], "current_section":has_current,
                      "project_loop_present":(path.parent/".project-reasoning/PROJECT_LOOP.md").is_file(),
                      "next":("从原要求组装或恢复当前计划。" if has_current else
                              "保留原清单；要用通用计划提交时，把模板中的 CTX:common 当前段接入此原文件。")},
                     ensure_ascii=False, indent=2))
    return 0


def companion_entry(base, name):
    folders = [base] + [Path(value).expanduser() for value in os.environ.get("CAD_COMPANION_SKILLS_ROOT","").split(os.pathsep) if value]
    return next((folder/name/"SKILL.md" for folder in folders if (folder/name/"SKILL.md").is_file()), None)


def companions(base):
    """Read the release-controlled index. Discovery never downloads or installs a skill."""
    index = base / SELF.name / "references/companion-skills.json"
    rows = json.loads(index.read_bytes())
    seen = set()
    entries = []
    for row in rows:
        name = row["skill"]
        if (not isinstance(name,str) or not name or not all(c in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in name)
                or name in seen):
            raise ValueError("配套 Skill 索引的名称无效或重复")
        seen.add(name)
        for field in ("url","release_url","download"):
            if not row.get(field):
                if field == "url":
                    raise ValueError(f"{name} 缺已登记仓库地址")
                continue
            address = urlparse(row[field])
            if (address.scheme != "https" or address.netloc != "github.com" or address.username
                    or address.path.split("/")[:2] != ["", "EagleRanger"]):
                raise ValueError(f"{name} 的地址未指向已核的自家仓库")
        local = companion_entry(base, name)
        entries.append({**row, "local_entry":str(local.resolve()) if local else None})
    return {"index":str(index), "skills":entries}


def doctor(base):
    core = base / "cad-check-review"
    reader = core / "scripts/resolve_cad_method.py"
    index = core / "references/cad-method-index.json"
    if not reader.is_file() or not index.is_file():
        return {"status": "missing_methods", "skills_root": str(base),
                "next": "将发布包内整套 Skill 安装到同一目录，或用 --skills-root 指向该目录。"}
    config = json.loads(index.read_bytes())
    from project_catalogue import catalogue
    try:
        contract=catalogue(base)
    except (ValueError, KeyError, OSError, TypeError) as exc:
        return {"status":"missing_methods","skills_root":str(base),"issue":str(exc),
                "next":"按当前安装根目录补齐原包中缺少的目录或方法。"}
    expected = {v["skill"].split("/")[1] for v in config["modules"].values()
                if v["skill"].startswith("@skills/")} | EXTRA_METHODS
    # Dependencies with their own installed entries can also be referenced in
    # method sources, even when the primary module belongs to the review skill.
    for module in config["modules"].values():
        for entry in module.get("sources", []):
            source = entry["path"]
            if source.startswith("@skills/"):
                expected.add(source.split("/")[1])
    missing = [name for name in sorted(expected) if not (base/name/"SKILL.md").is_file()]
    missing_scripts = [filename for family,filename in ACTIONS.values()
                       if not (base/family/"scripts"/filename).is_file()]
    # Check the routed implementation, not just the dispatcher. No CAD start.
    methods={}
    for name,route in config.get("operational_routes",{}).items():
        missing_in_route=[]
        paths=[path for path,_ in route["code"]]
        paths.extend(f"{family}/scripts/{filename}" for verb,(family,filename) in ACTIONS.items()
                     if verb in {route["before"].split()[0],route["after"].split()[0]})
        for rel in paths:
            if not (base/rel).is_file():
                missing_scripts.append(rel)
                missing_in_route.append(rel)
        methods[name]={"present":not missing_in_route,"missing":missing_in_route}
    binding = os.environ.get("CAD_AUTOMATION_ROOT") or config.get("library_root","")
    library = base / binding.removeprefix("@skills/") if binding.startswith("@skills/") else Path(binding)
    hosts = []
    if os.name == "nt":
        default = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Autodesk"
        for cad in sorted(default.glob("AutoCAD */acad.exe")):
            hosts.append({"directory":str(cad.parent),
                          "core_console_present":(cad.parent/"accoreconsole.exe").is_file()})
    coordination = (base/SELF.name/"scripts/cad_collaboration.py").is_file()
    runtime = core/"runtime"
    manifest = runtime/"source-manifest.json"
    drift = []
    if manifest.is_file():
        for relative, meta in json.loads(manifest.read_bytes())["files"].items():
            path = runtime/relative
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=meta["sha256"]:
                drift.append(relative)
    entries = {name: (runtime/name).is_file() for name in ("cad_components.py","cad_session_client.py")}
    missing_inputs = [str(p.relative_to(base)) for p in
                      [core/"references/cad-project-assembly.json",base/"cad-layout-sheet/references/sheet-frame-templates.json",
                       base/SELF.name/"examples/project-record.md", base/SELF.name/"references/companion-skills.json"]
                      if not p.is_file()]
    loop = companion_entry(base, "project-reasoning-loop")
    optional_loop = bool(loop and (loop.parent/"scripts/init_project.py").is_file())
    # Resolve every registered method from this installation on doctor only.
    # Requests still load the one selected method; no bulk prompt injection.
    import runpy
    sys.path.insert(0,str(reader.parent))
    try:
        locate=runpy.run_path(str(reader))["locate_method"]
        ids=[m+"/"+r["id"] for m,module in config["modules"].items() for r in module.get("first_use",[])]
        gaps={}
        for key in ids:
            try:
                info=locate(config,key,base)
                if info["status"]!="METHOD_READY":
                    gaps[key]=[dict(state=row.get("availability"),missing=row.get("missing_implementations",[]),
                                    source=row.get("source_error")) for row in info.get("methods",[]) if row.get("availability")!="READY"]
            except (OSError, ValueError, KeyError, ImportError) as error:
                gaps[key]=str(error)
    finally:
        sys.path.pop(0)
    # A source file, compiled capability and live host are three distinct facts.
    # Probe existing local records; never select a host or manufacture a release.
    native={}
    for kind,filename in (("groundcover_create","NativeGroundcoverV1.release.json"),
                          ("groundcover_update","NativeGroundcoverUpdateV1.release.json")):
        rows=[]
        for receipt in [runtime/filename,*(runtime/"receiver-releases").glob("*/"+Path(filename).stem+"/"+kind+".json")]:
            if not receipt.is_file():continue
            try:
                reg=json.loads(receipt.read_bytes())
                dll=Path(reg["dll"])
                raw=dll.read_bytes()
                state="file_changed" if hashlib.sha256(raw).hexdigest()!=reg["sha256"] else (
                        "dual_shelf_present" if b"PlaceDual\x00" in raw else "old_module")
                rows.append(dict(record=str(receipt),module=state,receipt_status=reg.get("status")))
            except (ValueError, KeyError, TypeError, OSError):
                rows.append(dict(record=str(receipt),module="cannot_verify"))
        native[kind]=dict(records=rows,registration="found" if rows else "not_found",host_verified=False)
    repair=base/"cad-dimension-annotation"/"scripts"/"grid_runtime"
    repair_state="not_installed"
    if (repair/"repair-build.json").is_file():
        try:
            build=json.loads((repair/"repair-build.json").read_bytes())
            raw=(repair/"GridNative.dll").read_bytes()
            intact=(hashlib.sha256(raw).hexdigest()==build["assembly"]
                    and all(c in raw for c in (b"CADREPAIRREAD",b"CADREPAIRWRITE"))
                    and set(build["sources"])=={"GridNative.cs","ExistingRepair.cs"}
                    and all(hashlib.sha256((repair/f).read_bytes()).hexdigest()==v for f,v in build["sources"].items()))
            repair_state="prebuilt" if intact else "build_mismatch"
        except (OSError, ValueError, KeyError, TypeError):
            repair_state="build_mismatch"
    native_needed=[]
    if repair_state!="prebuilt":
        native_needed.append("cad-dimension-annotation/scripts/grid_runtime/repair-build.json + GridNative.dll")
    sql=core/"scripts"/"relation_migration_0_2.sql"
    if not sql.is_file():missing_inputs.append("cad-check-review/scripts/"+sql.name)
    notes=base/SELF.name/"scripts/river_notes"
    for folder,source in [("native","River.cs"),("textnative","ViewText.cs")]:
        # Detect missing native text/river module before dispatch.
        dr=notes/folder
        try:
            rec=json.loads((dr/"build.json").read_bytes())
            for rel,key in [(source,"source"),("GridNative.dll","sha")]:
                if hashlib.sha256((dr/rel).read_bytes()).hexdigest()!=rec[key]:raise ValueError(rel)
            if not all((dr/n).is_file()for n in ["host.json","PlotHost.dll"]):raise ValueError(folder)
        except (OSError,ValueError,TypeError,KeyError):
            native_needed.append("river_notes/"+folder)
    north=base/"cad-layout-sheet/scripts/north"
    try:
        north_build=json.loads((north/"build.json").read_bytes())
        for filename,field in (("NorthSheet.cs","source"),("GridNative.dll","sha")):
            if hashlib.sha256((north/filename).read_bytes()).hexdigest()!=north_build[field]:
                raise ValueError(filename)
        if not all((north/f).is_file()for f in ["host.json","PlotHost.dll"]):raise ValueError("north")
    except (OSError,KeyError,ValueError,TypeError):
        native_needed.append("cad-layout-sheet/scripts/north")
    for rel in ('cad-dimension-annotation/scripts/layout_native','cad-check-review/scripts/pavinghost',
                'cad-tianzheng-automation/scripts/plant_print/native','cad-check-review/scripts/section_native/native'):
        folder=base/rel
        try:
            manifest_file=json.loads((folder/'build.json').read_bytes())
            if hashlib.sha256((folder/'GridNative.dll').read_bytes()).hexdigest()!=manifest_file['sha']:raise ValueError(rel)
            if not all((folder/n).is_file()for n in ('host.json','PlotHost.dll')):raise ValueError(rel)
        except (OSError,ValueError,TypeError,KeyError):
            native_needed.append(rel)
    for rel in ('cad-dimension-annotation/scripts/grid_runtime/GridNative.cs','cad-dimension-annotation/scripts/grid_runtime/ExistingRepair.cs',
                'cad-dimension-annotation/scripts/layout_native/LayoutEdits.cs','cad-check-review/scripts/pavinghost/SharedPaving.cs',
                'cad-tianzheng-automation/scripts/plant_print/native/PlantLayout.cs','cad-layout-sheet/scripts/north/NorthSheet.cs',
                'cad-tianzheng-automation/scripts/river_notes/native/River.cs','cad-tianzheng-automation/scripts/river_notes/textnative/ViewText.cs','cad-check-review/scripts/section_native/SectionNative.cs','cad-check-review/scripts/section_native/SectionIndex.cs'):
        if not (base/rel).is_file():missing_scripts.append(rel)
    if not (base/'cad-check-review/scripts/section_native/SectionIndex.dll').is_file():native_needed.append('cad-check-review/scripts/section_native/SectionIndex.dll')
    methods_ok = not (missing or missing_scripts or missing_inputs or gaps) and coordination and bool(binding) and library.is_dir()
    def verified_shelf(kind):
        # Summary for abbreviated console output; the current release record
        # and binary take precedence over dated project reports.
        return any(x["module"]=="dual_shelf_present" and x.get("receipt_status")=="ISOLATED_NATIVE_VERIFIED"
                   for x in native[kind]["records"])
    # Coverage describes a method's boundary, never a grant to execute it.
    from collections import Counter
    coverage = Counter()
    unclassified = []
    for module,item in config["modules"].items():
        for rule in item.get("first_use", []):
            kind=rule.get("coverage")
            if (kind not in {"execute","execute_partial","check","check_partial","manual"}
                    or not rule.get("condition")
                    or (kind!="manual" and not rule.get("implementation_entries"))):
                unclassified.append(module+"/"+rule["id"])
            else:
                coverage[kind]+=1
    return {"status": "methods_ready" if methods_ok else "missing_methods",
            "native_setup_required":native_needed, "native_ready_for_live_validation":not native_needed,
            "native_shelf_registered":{kind:verified_shelf(kind) for kind in native},
            "existing_repair":repair_state,"relation_migration_sql":sql.is_file(),
            "catalogue_key":contract["catalogue_key"],"kernel_sha256":contract["kernel_sha256"],
            "runtime_status":"verify_local_changes" if drift else "files_present" if all(entries.values()) else "runtime_incomplete",
            "runtime_files":entries,"missing_inputs":missing_inputs,"routed_files":methods,"native_shelf":native,
            "coverage":{"counts":dict(coverage),"unclassified":unclassified,
                        "status":"REVIEW_NEEDED" if unclassified else "CLASSIFIED",
                        "scope":"method boundaries only, not evidence of execution or acceptance"},
            "method_resolution":{"registered":len(ids),"resolved":len(ids)-len(gaps),"gaps":gaps},
            "implementation_links":sum(bool(r.get("implementation_entries")) for m in config["modules"].values() for r in m.get("first_use",[])),
            "manual_procedures":[m+"/"+r["id"] for m,module in config["modules"].items()
                                 for r in module.get("first_use",[]) if r.get("coverage")=="manual"],
            "runtime_manifest":("changed" if drift else "matched") if manifest.is_file() else "not_installed",
            "runtime_differences":drift,
            "collaboration": {"project_entry_present":coordination, "project_loop_installed":optional_loop,
                              "external_index":str(base/SELF.name/"references/companion-skills.json"),
                              "chat_transport_verified":False,
                              "transport_check":"用接收机真实角色做一次投递和接收端回读，再记录开工和独审。"},
            "skills_root": str(base), "modules":len(config["modules"]), "workflow_stages":len(config["workflow"]),
            "specialty_count":len(expected)-len(missing), "missing_skills":missing, "missing_scripts":missing_scripts,
            "library_root":str(library), "library_exists":bool(binding) and library.is_dir(),
            "cad_found_in_default_directories":hosts, "runtime_verified":False,
            "next":("原生组件待本机配置，先查看 native_setup_required 和安装说明。" if native_needed else "核版本差异与本机适配记录，按实际宿主选组件。" if drift else
                    "用 task 定位当前步骤，首次写图按本机真实宿主验证原生读写。")}


def directory_routes(root, path):
    """One read-only route per real sheet. Keep an explicit file role distinct from a title suffix."""
    import csv,runpy
    path=Path(path).resolve(strict=True)
    with path.open(encoding="utf-8-sig",newline="") as fp:
        reader=csv.DictReader(fp)
        if not {"编号","图名"}.issubset(reader.fieldnames or ()):
            raise ValueError("图纸目录需有编号、图名，可另列文件、图层空间和图种")
        rows=list(reader)
    if not rows:
        raise ValueError("图纸目录为空")
    directory=root/"cad-check-review/scripts"
    sys.path.insert(0,str(directory))
    try:
        lookup=runpy.run_path(str(directory/"resolve_cad_method.py"))
        index=json.loads(lookup["INDEX_PATH"].read_bytes())
        families=lookup["sheet_documents"]()[0]["families"]
        seen=set()
        output=[]
        for row in rows:
            code=(row.get("编号") or "").strip()
            title=(row.get("图名") or "").strip()
            if not title or not code or code.casefold() in seen:
                raise ValueError("图号重复或缺少图名图号："+code)
            seen.add(code.casefold())
            explicit=(row.get("图种") or "").strip()
            signals={str(row.get(k) or "").strip() for k in ("文件","图层空间")}
            template="标准图" in signals
            selected=lookup["sheet_candidates"](explicit) if explicit else []
            named=lookup["sheet_candidates"](title)
            if template:
                # A standard atlas page may have a detail title. Contradictory uses need a decision.
                if explicit and selected!=["standard"] or any(t not in {"detail","standard"} for t in named):
                    selected=[]
                else:
                    selected=["standard"]
            elif not explicit:
                selected=named
            elif named and not set(selected).intersection(named):
                selected=[]
            if len(selected)!=1 or selected[0] not in families:
                output.append(dict(code=code,title=title,status="check_sheet_role",family=None))
                continue
            key=selected[0]
            method=lookup["task_entry"](index,key)
            if method.get("family")!=key or not method.get("next","").startswith("--sheet-kind "):
                raise ValueError("未绑定做法："+key)
            output.append(dict(code=code,title=title,family=key,next=method["next"],
                               basis="file_role" if template else "sheet_kind" if explicit else "title"))
        return {"source":str(path),"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                "read_only":True,"unresolved":[r["code"] for r in output if not r["family"]],"sheets":output}
    finally:
        sys.path.remove(str(directory))


def main(argv=None):
    args=list(sys.argv[1:] if argv is None else argv)
    if not args or args==["--help"] or args==["-h"]:
        print(HELP)
        return 0
    # Everything after the selected action belongs to its original CLI.
    parser=argparse.ArgumentParser(add_help=False,allow_abbrev=False)
    parser.add_argument("--skills-root", type=Path)
    opts,args=parser.parse_known_args(args)
    root=skill_root(opts.skills_root)
    # An explicitly selected package owns the action table and helper imports too.
    selected = root/"cad-tianzheng-automation"/"scripts"/"cad.py"
    if root != SELF.parent and selected.resolve()!=Path(__file__).resolve():
        if not selected.is_file():
            raise ValueError("选定的技能目录缺总入口 cad-tianzheng-automation/scripts/cad.py")
        return subprocess.run([sys.executable,"-B","-X","utf8",str(selected),*args],
                              env=dict(os.environ,CAD_SKILLS_ROOT=str(root))).returncode
    if args[:1] == ["task"]:
        if len(args)!=2 or not args[1].strip():
            parser.error("task 需要一条实际制图要求")
        args=["--task",args[1]]
    if args and args[0] in ("host", "session"):
        filename = "cad_session_client.py" if args[0]=="session" else "cad_components.py"
        command = root/"cad-check-review"/"runtime"/filename
        if not command.is_file():
            raise ValueError("当前方法目录未装便携运行时；请从套件安装目录运行 host。")
        return subprocess.run([sys.executable,"-B","-X","utf8",str(command),*args[1:]]).returncode
    if args[:1] == ["project-check"]:
        from project_catalogue import attachment, catalogue
        check_parser=argparse.ArgumentParser(prog="cad.py project-check")
        check_parser.add_argument("--record",type=Path)
        check_parser.add_argument("--sheets",type=Path,help="一次按图号、图名和来源角色核目录 CSV")
        selected=check_parser.parse_args(args[1:])
        result=attachment(root,selected.record) if selected.record else {"catalogue":catalogue(root)}
        if selected.sheets:
            result["directory"]=directory_routes(root,selected.sheets)
        print(json.dumps(result,ensure_ascii=False))
        return 0
    if args[:1] == ["start-project"]:
        return start_project(root,args[1:])
    if args[:1] == ["trials"]:
        config=json.loads((root/"cad-check-review/references/cad-method-index.json").read_bytes())
        library=os.environ.get("CAD_AUTOMATION_ROOT") or config["library_root"]
        base=root/library[len("@skills/"):] if library.startswith("@skills/") else Path(library)
        command=base/"scripts/cad_revision_measurement.py"
        if not command.is_file():
            raise ValueError("当前安装缺返修计量读取器")
        return subprocess.run([sys.executable,"-B","-X","utf8",str(command),*args[1:]]).returncode
    if args[:1] == ["next"]:
        args=["collaboration",*args]
    if args[:1] == ["collaboration"]:
        command = root/SELF.name/"scripts/cad_collaboration.py"
        if not command.is_file():
            raise ValueError("迁移包缺少协作入口，重新核本批安装清单。")
        env = dict(os.environ, CAD_SKILLS_ROOT=str(root))
        return subprocess.run([sys.executable,"-B","-X","utf8",str(command),*args[1:]],env=env).returncode
    if args==["companions"]:
        print(json.dumps(companions(root), ensure_ascii=False, indent=2))
        return 0
    if args==["doctor"]:
        result=doctor(root)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0 if result["status"]=="methods_ready" and result.get("runtime_status")=="files_present" else 2
    if args and args[0] in ACTIONS:
        family,filename=ACTIONS[args.pop(0)]
    else:
        family,filename="cad-check-review","resolve_cad_method.py"
        if args==["methods-help"]:
            args=["--help"]
    command=root/family/"scripts"/filename
    if not command.is_file():
        print(f"缺 {family}/scripts/{filename}，请运行 doctor 检查同目录依赖。",file=sys.stderr)
        return 2
    if filename=="resolve_cad_method.py" and set(args).intersection(
            {"--task","--sheet-kind","--method-id","--query","--workflow"}):
        # Short read-only routes run in this interpreter. Use the selected installation, not a cached module.
        import runpy
        sys.path.insert(0, str(command.parent))
        try:
            return runpy.run_path(str(command))["main"](args)
        finally:
            sys.path.remove(str(command.parent))
    return subprocess.run([sys.executable,"-B","-X","utf8",str(command),*args]).returncode


if __name__=="__main__":
    sys.dont_write_bytecode=True
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(str(error),file=sys.stderr)
        raise SystemExit(2)
