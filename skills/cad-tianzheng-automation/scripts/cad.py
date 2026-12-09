"""Single entry to the installed CAD method library. No implicit DWG writes."""
import argparse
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
    "hatch-cut": ("cad-area-hatch", "audit_hatch_cut.py"),
    "native-style": ("cad-check-review", "cad_reference_write.py"),
}
HELP = """CAD 天正自动化
python scripts/cad.py doctor                     检查本机依赖，仅读
python scripts/cad.py companions                 查自家仓库配套 Skill 与本机安装位置
python scripts/cad.py start-project --record 项目/工作清单.md   建立或识别唯一项目清单
python scripts/cad.py collaboration --help         查看原计划及跨对话交接命令
python scripts/cad.py --workflow                  查看项目工序
python scripts/cad.py --module dimension          读一个专项和已登记实现
python scripts/cad.py --query "标高 引出 默认字体"  按现象查已有做法
python scripts/cad.py --assemble-project examples/project.json
python scripts/cad.py --annotation-request 作业.json  生成本幅应标任务和局部省标决定
python scripts/cad.py hatch-cut 请求.json          复核内孔扣量，只读
python scripts/cad.py native-style --help         查看原生写入参数，显式调用才执行
python scripts/cad.py methods-help                查看原读取器全部选项
可用 --skills-root 目录 指向同批安装的专项。CAD_AUTOMATION_ROOT 可指定项目工具库。"""


def skill_root(chosen):
    if chosen or os.environ.get("CAD_SKILLS_ROOT"):
        return Path(chosen or os.environ["CAD_SKILLS_ROOT"]).expanduser().resolve()
    return SELF.parent


def start_project(base, argv):
    parser = argparse.ArgumentParser(prog="cad.py start-project", description="使用显式指定的项目清单；已有文件保持原文。")
    parser.add_argument("--record", required=True, type=Path, help="项目根内的正式 Markdown 清单路径")
    parser.add_argument("--with-loop", action="store_true", help="调用已安装的 project-reasoning-loop 初始化本项目")
    args = parser.parse_args(argv)
    path = args.record.expanduser().resolve()
    if path.suffix.lower() != ".md" or path.is_dir():
        raise ValueError("请选择本项目的 Markdown 工作清单")
    optional = companion_entry(base,"project-reasoning-loop")
    init = optional.parent/"scripts/init_project.py" if optional else None
    if args.with_loop and (init is None or not init.is_file()):
        raise ValueError("完整 Project Loop 从 companions 列出的自家仓库安装。单清单可省略 --with-loop")
    template = (SELF / "examples/project-record.md").read_bytes()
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
    content = path.read_text(encoding="utf-8-sig").split("<!-- HISTORY_BEGIN -->",1)[0]
    has_current = "<!-- CTX:common -->" in content
    if args.with_loop:
        subprocess.run([sys.executable,"-B","-X","utf8",str(init),"--root",str(path.parent)],
                       check=True, stdout=sys.stderr)
    print(json.dumps({"record":str(path), "created":created, "current_section":has_current,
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
    index = SELF / "references/companion-skills.json"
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
    binding = os.environ.get("CAD_AUTOMATION_ROOT") or config.get("library_root","")
    library = base / binding.removeprefix("@skills/") if binding.startswith("@skills/") else Path(binding)
    hosts = []
    if os.name == "nt":
        default = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Autodesk"
        for cad in sorted(default.glob("AutoCAD */acad.exe")):
            hosts.append({"directory":str(cad.parent),
                          "core_console_present":(cad.parent/"accoreconsole.exe").is_file()})
    coordination = (SELF/"scripts/cad_collaboration.py").is_file()
    loop = companion_entry(base, "project-reasoning-loop")
    optional_loop = bool(loop and (loop.parent/"scripts/init_project.py").is_file())
    return {"status": "methods_ready" if not (missing or missing_scripts) and coordination else "missing_methods",
            "collaboration": {"project_entry_present":coordination, "project_loop_installed":optional_loop,
                              "external_index":str(SELF/"references/companion-skills.json"),
                              "chat_transport_verified":False,
                              "transport_check":"用接收机真实角色做一次投递和接收端回读，再记录开工和独审。"},
            "skills_root": str(base), "modules":len(config["modules"]), "workflow_stages":len(config["workflow"]),
            "specialty_count":len(expected)-len(missing), "missing_skills":missing, "missing_scripts":missing_scripts,
            "library_root":str(library), "library_exists":bool(binding) and library.is_dir(),
            "cad_found_in_default_directories":hosts, "runtime_verified":False,
            "next":"用 --module 或 --query 取本步；首次写图按目标 CAD、天正版本在独立副本验原生读写。"}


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
    if args[:1] == ["start-project"]:
        return start_project(root,args[1:])
    if args[:1] == ["collaboration"]:
        command = SELF/"scripts/cad_collaboration.py"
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
        return 0 if result["status"]=="methods_ready" else 2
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
    return subprocess.run([sys.executable,"-B","-X","utf8",str(command),*args]).returncode


if __name__=="__main__":
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(str(error),file=sys.stderr)
        raise SystemExit(2)
