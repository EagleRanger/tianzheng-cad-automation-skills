---
name: cad-tianzheng-automation
description: 在 AutoCAD 或天正中从草图、彩图或已有 DWG 推进工程制图、标注深化、出图及返修。按项目阶段、图种和对象调用现行专项，继承原生母样，安排批量执行、同版校审和局部换页。适合整套项目、跨图种任务及从中间工序接手。
---

# 天正 CAD 制图自动化工作流套件

接收方首次装包，先按[生产模式与分工](<references/production-model.md>)接好项目清单、角色和宿主。CAD 工序从本入口运行。通用对话控制 `codex-chat-handoff` 与项目治理 `project-reasoning-loop` 按[自家仓库索引](<references/companion-skills.json>)独立安装。

**先定起点。** 从原项目清单取本次范围、最新保存稿、人工修改、项目阶段、图种、目标图号及要保留的对象。用户指定了图幅、对象或母样就直接定位。新项目才组装全套计划。在途返修从最早受影响的一步接回。

以下命令均在本 Skill 目录运行。首次接入或迁机用 `python scripts/cad.py doctor` 核当前安装位置、专项、方法库和可见 CAD 安装目录。宿主写图能力以该机该版本的原生调用及保存读回为准。

| 收到的工作 | 先做什么 | 选择入口 |
|---|---|---|
| 从零启动一套图 | 定草图／可研／初设／施工图／设代，按交付目录区分自绘、引用、待供 | [绘制流程](<references/drawing-workflows.md>)。`python scripts/cad.py --assemble-project examples/project.json` 可预演 |
| 已有底图，准备深化一张 | 绑定现行模型、布局、视口、比例、采用稿和保护项，按正式图名确定应有内容 | `python scripts/cad.py --sheet-template 图幅作业.json`。只查实物用 `--module geometry`、`hatch` 或相应专项 |
| 按母样标注、发现排版问题 | 定对象角色、真锚和读向，核母样所在正式图位，取原生整组和纸面尺寸 | [标注与审美](<references/annotation-layout.md>)。`--module dimension`、`--module elevation` 或 `--annotation-request 作业.json` |
| 改了一处，需要知道还牵动什么 | 从对象和有限测段追到同显视口、尺寸、索引、断面、表量及正式页 | `python scripts/cad.py --object-change 变更.json`。分稿先用 `--parallel-edits 分稿.json` 判冲突 |
| 要打开宿主、实际落图或接续返修 | 核本次副本和执行者，取已有模块与当前宿主，写后收原生回执 | [运行与交接](<references/execution.md>)。`--module runtime`。原生母样写入用 `python scripts/cad.py native-style --help` 查参数 |
| 完成一幅、交审或整册出图 | 保存，读回本次实改对象，交同版图位。按变化替换原册中的实际页 | `--module visual_review`、`--module delivery`。小批可提前送审并继续下一幅 |

**方法不熟时。** `python scripts/cad.py --workflow` 列工序。`--scenes` 列已登记的场景。`--query "标高 引出 默认字体"` 命中同类问题。`--module 模块名` 给出源依据、实际实现及其适用范围。先读命中步骤，缺哪项证据就补哪项。`--annotation-guide dimension` 等专项详读用于首次接入或规则变化。

**先用天正对象自身调整。** 定位同图种、同角色的合格原件与待改件，先用同类型原生标注的样式选项、尺寸参数或显示夹点满足本次要求。区别显示控制与真实测端、圆心、高程锚点。只有本次已确认且在该宿主验证的兼容途径才加入可写作业。分清工程真值、母样应保持的画法、允许变的字段，以及会随文字或比例联动的几何。天正复合标注沿用原生类、夹点和内部显示文字。普通 CAD 原生图元按真实组成处理。普通控制点首次生成可带新字串。已有标注换文案先用该对象已验证的文字编辑入口，再沿原方向复量承托。`native-style` 在已有组上修样，`expected_text` 是原字串校验值。只要求改圈色时，到圈色为止。没有对应母样的对象记入本批未决，其余照常办理。

**用脚本处理已定规则。** 从作业参数生成应标项和普通尺寸顺序。遇到局部拥挤按阶段分流，保留道路必要控制。施工图需要的控制转入明确详图。遇到填充扣孔后环数已变、事务内面积未变，直接核另存版：`python scripts/cad.py hatch-cut 请求.json`。[经验的脚本入口与样例](<references/execution.md#经验的脚本入口>)

**跨对话派单。** 用 `python scripts/cad.py collaboration --help` 和[项目接续命令](<references/collaboration.md>)沿原清单发出或接回。用 `python scripts/cad.py companions` 找自家仓库的配套 Skill 与接收机配置说明。

**交付状态。** 分开写“已生成”“已保存读回”“已审图”“待核”。交付给原角色时只带当前稿、受影响的图号／对象、未决项和证据位置。