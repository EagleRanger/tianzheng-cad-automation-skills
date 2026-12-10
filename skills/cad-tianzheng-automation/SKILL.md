---
name: cad-tianzheng-automation
description: 在 AutoCAD 或天正中从草图、彩图或已有 DWG 推进工程制图、标注深化、出图及返修。按项目阶段、图种和对象调用现行专项，继承原生母样，安排批量执行、同版校审和局部换页。适合整套项目、跨图种任务及从中间工序接手。
---

# 天正 CAD 制图自动化工作流套件

接收方首次装包，先按[生产模式与分工](<references/production-model.md>)接好项目清单、角色和宿主。CAD 工序从本入口运行。通用对话控制 `codex-chat-handoff` 与项目治理 `project-reasoning-loop` 按[自家仓库索引](<references/companion-skills.json>)独立安装。

**做法与入口分开。** 图名入口返回当前页可用的 practices。要执行某场景，例如尺寸连续带，运行 `python scripts/cad.py --sheet-kind "网格尺寸定位图" --practice continuous`，读取适用条件、已登记的原公式/程序和能判失败的反例。工程数据取项目，通用公式统一由总 Skill 的规范目录管理。

**拿到具体图名，先运行** `python scripts/cad.py --sheet-kind "图纸名称"`，取得本页起点、制作次序、允许内容、母样要求、命令及成图检查；有多个图种候选时按实际页职责选择。

**按图种限定成图内容。** 每幅先套[图种模板](../cad-layout-sheet/references/sheet-frame-templates.md#新增或改写文字的准入范围)，确定允许的文字和标注位置、字段来源及母样做法。未列的不生成；实印多出的退回该图位。已批准的实测/初拟/待核表达按原指令保留。

**新对话先看项目入口。** 新建 CAD 清单时，`start-project` 会把短目录写入清单同目录的 AGENTS.md；已有项目用 `start-project --record 原清单.md --sync-guide` 接入。宿主未自动载入项目入口时，在总 Skill 用 `--workflow --compact` 看同一目录。已知步骤按派单编号直接取规则；陌生请求用 `--query "原话" --compact` 选候选，最终看真实图纸、对象或保存回执。

**先定起点。** 从原项目清单取本次范围、最新保存稿、人工修改、项目阶段、图种、目标图号及要保留的对象。用户指定了图幅、对象或母样就直接定位。新项目才组装全套计划。在途返修从最早受影响的一步接回。

以下命令均在本 Skill 目录运行。迁移到新机用 `python scripts/cad.py host hosts` 列实装 CAD；按[宿主选择与诊断](<../cad-check-review/references/receiver-quickstart.md>)绑定项目的版本。首次接入或迁机用 `python scripts/cad.py doctor` 核当前安装位置、专项、方法库和可见 CAD 安装目录。宿主写图能力以该机该版本的原生调用及保存读回为准。

| 收到的工作 | 先做什么 | 选择入口 |
|---|---|---|
| 从零启动一套图 | 定草图／可研／初设／施工图／设代，按交付目录区分自绘、引用、待供 | [绘制流程](<references/drawing-workflows.md>)。`python scripts/cad.py --assemble-project examples/project.json` 可预演 |
| 已有底图，准备深化一张 | 绑定现行模型、布局、视口、比例、采用稿和保护项，按正式图名确定应有内容 | `python scripts/cad.py --sheet-template 图幅作业.json`。只查实物用 `--module geometry`、`hatch` 或相应专项 |
| 批量种植标注、草地重划 | 乔木、地被及同幅邻注合批检查，地被核真锚与母样，重划核原范围净量 | `cad.py planting write` 核实际载荷，`cad.py planting saved` 核保存版。[作业格式](../tianzheng-planting-annotation/references/planting-batch.md) |
| 局部退修、接续或合册 | 连续尺与半径定后再调坐标；种植、指北、图幅显隐按母样分项销账 | [任务顺序、接口及保存复核](../cad-check-review/references/revision-sheet-checks.md) |
| 现有标注按样式修改、尺寸重新排版 | 取原保存句柄、侧别和源段，合格邻尺固定，只核受影响图位 | `cad.py annotation-repair`、`cad.py dimension-repair`。[批量改字与尺寸局部审美](../cad-check-review/references/annotation-local-repair.md) |
| 按母样标注、发现排版问题 | 定对象角色、真锚和读向，核母样所在正式图位，取原生整组和纸面尺寸 | [标注与审美](<references/annotation-layout.md>)。`--module dimension`、`--module elevation` 或 `--annotation-request 作业.json` |
| 改了一处，需要知道还牵动什么 | 从对象和有限测段追到同显视口、尺寸、索引、断面、表量及正式页 | `python scripts/cad.py --object-change 变更.json`。分稿先用 `--parallel-edits 分稿.json` 判冲突 |
| 要打开宿主、实际落图或接续返修 | 核本次副本和执行者，取已有模块与当前宿主，写后收原生回执 | [运行与交接](<references/execution.md>)。`--module runtime`。原生母样写入用 `python scripts/cad.py native-style --help` 查参数 |
| 完成一幅、交审或整册出图 | 保存，读回本次实改对象，交同版图位。按变化替换原册中的实际页 | `--module visual_review`、`--module delivery`。小批可提前送审并继续下一幅 |

**先分清“描出新边”还是“在已有边内填充”。** 按当前清单为道路指定的底图生成道路，先锁每条路左右可见的原像素边、遮挡和端点，再拟合／派生，保存并重开最终外缘，按同侧双向最大偏差及区间覆盖复验。即使同单还有树位、绿地，也先走[道路描图专项](<../cad-check-review/references/approved-plan-tracing.md#bilateral-visible-road-edges>)。规格可写 `trace_subjects: ["road_edges"]`。仅改已有闭区填充时沿用同版边界。

接手派单时，优先用单内 `--method-id 模块/方法` 从当前安装包定位本步规则与实现；无编号先用 `--query`，按图种或对象再用 `--module` 核来源。搜索未命中时，说明所用入口、版本与实际缺项。规则已定位时直接按正文和已登记工具执行，回传原生回执或同版成图。当前聊天首次按编号读方法；同一工序再次调用可加 `--if-method-key 上次读回值`，规则来源或登记实现变化后重读。新聊天不继承其他聊天的已读状态。

**方法不熟时。** `python scripts/cad.py --workflow` 列工序。`--scenes` 列已登记的场景。`--query "标高 引出 默认字体"` 命中同类问题。`--module 模块名` 给出源依据、实际实现及其适用范围。先读命中步骤，缺哪项证据就补哪项。`--annotation-guide dimension` 等专项详读用于首次接入或规则变化。

**先用天正对象自身调整。** 定位同图种、同角色的合格原件与待改件，先用同类型原生标注的样式选项、尺寸参数或显示夹点满足本次要求。区别显示控制与真实测端、圆心、高程锚点。只有本次已确认且在该宿主验证的兼容途径才加入可写作业。分清工程真值、母样应保持的画法、允许变的字段，以及会随文字或比例联动的几何。天正复合标注沿用原生类、夹点和内部显示文字。普通 CAD 原生图元按真实组成处理。普通控制点首次生成可带新字串。已有标注换文案先用该对象已验证的文字编辑入口，再沿原方向复量承托。`native-style` 在已有组上修样，`expected_text` 是原字串校验值。只要求改圈色时，到圈色为止。没有对应母样的对象记入本批未决，其余照常办理。

**用脚本处理已定规则。** 从作业参数生成应标项和普通尺寸顺序。遇到局部拥挤按阶段分流，保留道路必要控制。施工图需要的控制转入明确详图。遇到填充扣孔后环数已变、事务内面积未变，直接核另存版：`python scripts/cad.py hatch-cut 请求.json`。[经验的脚本入口与样例](<references/execution.md#经验的脚本入口>)

**跨对话派单。** 用 `python scripts/cad.py collaboration --help` 和[项目接续命令](<references/collaboration.md>)沿原清单发出或接回。用 `python scripts/cad.py companions` 找自家仓库的配套 Skill 与接收机配置说明。

**交付状态。** 分开写“已生成”“已保存读回”“已审图”“待核”。交付给原角色时只带当前稿、受影响的图号／对象、未决项和证据位置。
