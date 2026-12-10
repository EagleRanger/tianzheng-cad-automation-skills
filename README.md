# 天正 CAD 制图自动化工作流套件 · 2026.12.10-r13

供 AI Agent 调用的天正 CAD 制图、校审与交付工作流。包内有总入口和 16 个 CAD 专项，共 17 个 Skill。从 [总入口](<skills/cad-tianzheng-automation/SKILL.md>) 选择任务，再读 [CAD 生产工作流](<skills/cad-tianzheng-automation/references/production-model.md>)、[项目协作](<skills/cad-tianzheng-automation/references/collaboration.md>) 和 [配套 Skill 索引](<skills/cad-tianzheng-automation/references/companion-skills.json>)。

在 Windows 解压后的包根打开 PowerShell。脚本使用本机 Python 3.11 或以上版本。新目录先预检，再执行安装。

```powershell
.\install.ps1 -All -TargetHost Codex -WhatIf -AsJson
.\install.ps1 -All -TargetHost Codex
.\install.ps1 -All -TargetHost DSH -ProjectRoot '<DSH项目根>'
.\install.ps1 -All -Destination '<目标客户端实际发现的技能目录>'
```

已有同名不同内容时，安装器会报告冲突并保留现有文件。可用 `-Destination` 安装到空目录核验。

在目标客户端加载 `cad-tianzheng-automation`，使用它实际发现的技能目录。总方法、尺寸近排、天正原生参数和控制点规则从安装树相对读取。

## 首次接入

```powershell
$cadSkill = Join-Path '<目标技能目录>' 'cad-tianzheng-automation'
python -B -X utf8 "$cadSkill/scripts/cad.py" doctor
python -B -X utf8 "$cadSkill/scripts/cad.py" --workflow
python -B -X utf8 "$cadSkill/scripts/cad.py" companions
python -B -X utf8 "$cadSkill/scripts/cad.py" start-project --record '<本项目唯一的工作清单.md>'
python -B -X utf8 "$cadSkill/scripts/cad.py" collaboration --help
python -B -X utf8 "$cadSkill/scripts/test_cad_collaboration.py" --tool "$cadSkill/scripts/cad.py" --main-cli
```

总入口提供 CAD 项目计划、按版本组织执行、保存与同版独审的协作命令。首次启用跨对话派单时，接收端按配套索引从各自仓库配置所需 Skill，填本机角色绑定与可用传递入口。送达以目标客户端实际回执为准。离线可生成和核对待传原包、计划和证据，各端也可人工传递。

## 资源条件

- 旧 V736 会话源码、单图尺寸与 V11 固定并行回归来源于 2026-11-20 的内部便携候选，保留各自清单。会话命令 `describe` 和单图 `-Stage Check` 可以离线运行。AutoCAD、天正、SDK、运行时绑定及目标图由接收机提供。
- 需要加载原生组件时，使用目标 AutoCAD 已批准的可信路径与本机正常加载方式。这里只验证源码、加载命令生成和隔离安装；天正宿主加载要在接收机核实。
- 地形库含格网、原生清单 JSON 识别和断面生成。首次用 DWG 提取清单需目标机的原生提取入口。新式成册会话与真实项目的原生工作端按接收工程现有配置绑定。
- 绿化图例专项含操作方法、补图例接口和配置源文件。按用途传 `--catalog`、`--host-dir`、`--component`，资源由本机已核图库与宿主提供。PAT 来源须由接收方确认可使用。
- 现行母样判据随包。目标机原生 CAD 操作用本机已验证的宿主、版本和真实源图。原生 T3 登记组件、厂商素材、项目相关图纸和运行回执由对应工程提供。使用已迁移的开发工程时，可设置 `CAD_AUTOMATION_ROOT` 指向该工程。
