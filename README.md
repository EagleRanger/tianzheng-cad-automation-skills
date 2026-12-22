# 天正 CAD 制图自动化工作流套件

**2026.12.22-r17** · Windows · 17 个 Skill · 26 个方法模块 · 14 类图纸 · 8 个工作阶段

面向 AutoCAD 与天正的 AI 制图工具。可以从已确认的平面、已有 DWG 或原生对象清单开始，按项目目录组织图纸，调用脚本处理道路、铺装、种植与标注，再用保存后的对象和同版 PDF 检查结果。

[下载发布包](https://github.com/EagleRanger/tianzheng-cad-automation-skills/releases/latest) · [更新记录](<CHANGELOG.md>) · [总 Skill](<skills/cad-tianzheng-automation/SKILL.md>) · [原生环境配置](<skills/cad-tianzheng-automation/references/receiver-native.md>) · [许可与来源](<LICENSES.md>)

## 从一个实际任务开始

> 把广场和园路重合的边找出来，保留道路放样尺寸。把弯道右侧偏远的连续角尺收近，核对坐标引线和半径文字。给我看调整前后的同一处实印。

1. 确认项目、版本、图种、真实测量对象和要保留的控制。先生成候选，列出共边、独立边及未能确定的区间。
2. 比较原位置、换侧和局部调距。尺寸文字保持在本段中点或角平分位，半径箭头只能落在对应的有限弧上。
3. 写入独立副本，保存、重开，读实际角度、半径、宽度及坐标。实印后复核文字接触、端划、引线、图框留白及相邻分幅。

这条路径对应 `plan-layout`。仓库提供[作业字段与复核方式](<skills/cad-dimension-annotation/references/plan-layout.md>)。具体图层、母样、实测取值、可省略的独立控制及出图范围由项目确认。

## 能处理哪些工作

| 工作 | 主要能力 | 从这里开始 |
| --- | --- | --- |
| 建项与分工 | 按图号识别工作内容，记录来源、模板、执行角色、返修项和独立复验 | [生产工作流](<skills/cad-tianzheng-automation/references/production-model.md>) · `task`、`project-check`、`next` |
| 地形与道路 | 读取测点与格网，沿可信边线拟合直线和圆弧，比较岔口接点、两侧宽度及路缘连续性 | [地形参照](<skills/cad-terrain-reference/SKILL.md>) · `trace-edge`、`fit-junction`、`trace-corridor` |
| 铺装与填充 | 核真实共边及扣孔，跟踪关联填充、实边打印样式、辅助边界和图层次序 | [填充与视口](<skills/cad-check-review/references/paving-viewport.md>) · `paving-sync`、`hatch-cut` |
| 尺寸、半径与坐标 | 按源段分阶段生成，重排旧尺寸，检查两端实测值、角尺端划、文字与引线净距 | [网格尺寸](<skills/cad-dimension-annotation/references/grid-native.md>) · `grid-dimensions`、`plan-layout`、`dimension-repair` |
| 种植与地被 | 从真实树心出发，按品种规格和邻近关系合注，检查计数线、折角、冠幅与文字，草地名称和面积同行，保留独立铺装，按同窗核实印 | [种植联排](<skills/cad-tianzheng-automation/references/planting-layout.md>) · `planting-layout`、`repair-existing` |
| 分幅与注记 | 按真实窗口、比例和转角核字高与指北针，按实测两岸和流向布置河名与箭头，逐窗复核天正字样 | [河名与字高](<skills/cad-tianzheng-automation/references/river-viewport.md>) · [指北针](<skills/cad-layout-sheet/references/north-layout.md>) |
| 剖切与断面 | 按已确认的剖位、实测地形和母样准备断面，设计标高、水位、墙趾和坡脚由设计者确认 | [断面作业](<skills/cad-check-review/references/section-generation.md>) · `section-generate` |
| 详图与索引 | 分开核两端剖号和详图号，按阅读顺序联动重编。单卷唯一目标显示页号，跨卷保留卷别。核查上下行文字、引线与背景字 | [索引规则](<skills/cad-check-review/references/section-index.md>) · `section-index`、`project-audit --index-ink` |
| 对象关系与计量 | 追踪对象和图幅关系，核对版本和来源，迁移 SQLite 副本，处理跨幅重复计量 | [关系库](<skills/cad-check-review/references/relation-audit.md>) · `relations`、`project-audit` |
| 校审与返修 | 按图种核应有内容，区分专项与整页，核对同版保存、重开、实印和返修前后差异 | [同版联查](<skills/cad-check-review/references/linked-sheet-audit.md>) · [旧标注返修](<skills/cad-tianzheng-automation/references/existing-repair.md>) |

## R17 的使用范围

逐图读取出图要求。普通正文按纸面 4.0 mm 排，紧凑时最低 3.5 mm。天正索引的圈内字由原生样式适配。平面索引、图名编号和详图编号分别按各自母样复核。

修改详图编号前先确认图样顺序、完整目标图号和所有引用。改后分别看实测端、上栏编号、下栏页号、承接图样和实际打印页。数字改对仍可能压字，`GEOMETRY_ONLY` 只代表专项几何核对结果。新图和旧图的原生对象类型不同，先查支持范围。

## 安装与离线试用

适用 Windows、PowerShell 和 Python 3.11 及以上。建议在独立 Python 环境中安装依赖。下载发行版 ZIP 并解压，在含 `install.ps1` 的目录打开 PowerShell。下面的命令把套件装到一个单独目录，适合首次检验。

```powershell
python -m pip install -r .\skills\cad-tianzheng-automation\requirements.txt
$dest = Join-Path $HOME "cad-skills-2026.12.22-r17"
.\install.ps1 -All -Destination $dest -WhatIf -AsJson
.\install.ps1 -All -Destination $dest -AsJson
$cadSkill = Join-Path $dest "cad-tianzheng-automation"
$cad = Join-Path $cadSkill "scripts\cad.py"
python -B -X utf8 $cad doctor
python -B -X utf8 $cad --workflow --compact
python -B -X utf8 $cad task "检查园路中线和广场共边的尺寸标注"
python -B -X utf8 $cad --assemble-project "$cadSkill\examples\project.json"
```

示例只读取随包的合成数据。自检中的 `methods_ready` 表示方法目录和源文件就绪。查看 `native_setup_required` 确定哪些原生组件仍需配置，`runtime_verified` 单独表示宿主验证状态。命令参数可用 `python -B -X utf8 $cad plan-layout --help` 查询。

### 让 AI 客户端发现这些 Skill

按实际客户端任选一种方式安装。已安装到上面的单独目录时，也可以让支持自定义 Skill 根目录的客户端直接读取它。

```powershell
.\install.ps1 -All -TargetHost Codex -WhatIf -AsJson
.\install.ps1 -All -TargetHost Codex
# DSH 项目内安装，先填入本机项目路径
.\install.ps1 -All -TargetHost DSH -ProjectRoot "D:\CAD-Project"
```

安装器核对文件清单。遇到同名但内容不同的 Skill 会保留原目录并报告冲突。升级时先在新目录验证，再切换客户端的 Skill 路径，保留旧版和本机配置供回退。运行环境取实际安装树，勿将不同版本的入口、方法库和组件混装。

### 连接 CAD

- 已有 DWG、原生写入、重开和出印还需要本机适配。按[接收机指南](<skills/cad-tianzheng-automation/references/receiver-native.md>)核对 AutoCAD、天正、SDK、原生模块、相对参照、字体与打印样式。
- 需要多人或多对话协同的项目，先看[项目协作](<skills/cad-tianzheng-automation/references/collaboration.md>)和[配套 Skill 索引](<skills/cad-tianzheng-automation/references/companion-skills.json>)。跨对话传递与项目治理独立安装，按接收端实际身份、权限和回执配置。
- 用 `start-project --record` 创建项目清单，`session capabilities` 查看会话能力，`trials` 读取已有返修批次的耗时与用量。客户端和模型选择由使用方决定。

## 如何判断一次作业是否完成

- **候选**只说明找到了排法。**保存**需核对目标 DWG 的指纹和对象。**复验**还要核对原生重开、实际出印和受影响的图幅。
- 对网格尺寸作业，`CHECK_REQUIRED` 可能伴随部分保存稿。请保留 `result.json`、`issues.json` 和对应图纸。只有程序生成且校验通过的保存点可以用于 `--resume`。`READY_FOR_VISUAL_REVIEW` 仍要审图。
- 图面质量、原始设计取值、图种完整性及最终签发由项目人员核定。局部修订通过只覆盖对应对象与版本。
- 本仓库发布通用源码、方法文档及合成示例。接收机需自行准备软件授权、原生依赖、图库、字体、CTB、项目 DWG 与业务数据。各版本验证范围详见[更新记录](<CHANGELOG.md>)。
