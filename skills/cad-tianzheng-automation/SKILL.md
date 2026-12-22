---
name: cad-tianzheng-automation
description: 在 AutoCAD 或天正中从草图、彩图或已有 DWG 推进工程制图、标注深化、出图及返修。按项目阶段、图种和对象调用现行专项，继承原生母样，安排批量执行、同版校审和局部换页。适合整套项目、跨图种任务及从中间工序接手。
---

[索引下栏与避让](<../cad-check-review/references/section-index.md#同卷下栏与索引自身碰撞>)按全册目录核。同一卷唯一页号只显数字，保留前导零和内部全号，跨卷保留卷别。上、下行正文逐根核自身竖腿、折点及背景灰字。改号前后均看同版实印。

**天正原生号圈**按[原尺寸与原生默认](<../cad-check-review/references/section-index.md#原尺寸与原生默认>)分角色。新图优先使用同类天正原生样式，承接页详图编号直径 14 mm、圈线宽 0.50 mm，图名编号直径 12 mm，平面索引直径 10 mm。圈内字随原生适配。按同页阅读顺序重编时以图样身份联动全部指针，保留构造名称内的数字、原剖号及落点。

# 天正 CAD 制图自动化工作流套件

首次安装先看[接收机原生环境配置](<references/receiver-native.md>)。方法文件、已编译组件及宿主实测分别核对。

绿化标注和重印都要带上实物对应的正式铺装填充。按[种植与铺装同窗](<references/planting-layout.md#种植标注与铺装一起出图>)核原生关联、逐窗冻结和打印笔画。辅助边界保持不打印，不要把绿地或整条园路涂灰。


## 既有图返修与新标注

种植正文偏小时先按实际视口放大，再重算文字和邻组，见[原生字号和联排](<references/planting-layout.md>)。同版重印不能替代写入。道路首轮用新标注 3.5 mm 下限，保留原母样信息。遇到旧宽尺子样式，先核实际派生字高，只给新建宽尺用独立样式，逐件复读真测端和单位。新接岔先联排，单个尺寸换侧不得挪整排。首轮开发检查可在原参数上加 --first-native-only，只核新副本保存和重开。已有首轮测试记录用 --review-first 对应运行目录复核同版印迹。两者都不代表完整半径和坐标成图。

## 按对象找执行入口

用 `cad.py task "原要求"` 先看对象和动作。只有数字或前文指代时，先查本项目原单及保存回执。优化程序且不出图时只做开发回放。按 `--method-id` 读取 coverage、condition 和真实调用范围。execute_partial 只负责相应子步骤，check 与 check_partial 只检查，manual 由人工判断。doctor 可列出缺少归类的条目。

分幅后先做视口首排检查（工程侧资料）。局部尺寸冲突用 `dimension-repair` 绑定保存版、原生普查、实印和本件句柄，先查同弧中位及读向，按换侧、单件调距试位，保相邻已认可项。种植合注先核树心再排引线。全套字高复查走 `viewport-text`。断面先读实测支撑与缺口，模板可用不代表原地面通过。


<!-- NATIVE-SECTION-20261216 -->
**平面重剖与母样出图。** 已绑定断面用 [section-generate 实际入口](<../cad-check-review/references/section-generation.md>) 关联剖切位置、有限实边、实测地形和设计参数。设计标高、坡脚、墙趾和水位可调整。核保存重开与原图同位实印。


<!-- NORTH-SHEET-20261216 -->
分幅后用 [cad.py north-layout](<../cad-layout-sheet/references/north-layout.md>) 核每幅右上角的整组实际留白，计入北字和偏角最高笔画。正北保留居中原位，不继承旋转母样的偏字。旋转图先量实印净距，需要避让时按纸面针尖方向，东北沿原字位半径向右、西北向左。随整组移动角度和基准线。


<!-- CAD-PEN-20261216 -->
保存 DWG 前关闭屏幕线宽显示（LWDISPLAY=0），重开按文件实值核验。普通线保留多段线实际宽度、对象及图层线宽，用项目既定 CTB 出 PDF。只有明确要求多段线加粗时才调整指定对象的实体宽度。 园路实边在 01-园建 层按 ACI 30、实体颜色及连续线型随层；不得把填充用的 253 灰色写给园路实体。重合线中园路在铺装辅助界上方。


<!-- PAVING-DISPLAY-20261216 -->
[按图种同步铺装显示](<../cad-check-review/references/paving-viewport.md>)。描图以实际相邻闭区识别可顺弧的共边。绿化辅助闭合线保留关联并默认关闭、不打印，种植图保留独立铺装斜纹。平面填充全部完成后将园建实体图层的所有对象一次置顶，分幅及重印核视口显隐。


<!-- VIEWPORT-TEXT-20261216 -->
**视口所有标注**按纸面 4.0 mm 布置，紧凑时最低 3.5 mm。普通正文低于下限时重排。天正原生索引以 Height 3.5 为基准，圈内文字由天正自动适配，保留整圈和比例，不按小字放大。生成和返修均按真实视口和出图倍率换算，含底图及叠在图窗的纸空间引出。保存重开后用 [cad.py viewport-text](<references/river-viewport.md>) 逐窗查显示子件，偏小或未核不通过全图字高。

**涉河平面**按[河名与流向规范](<references/river-viewport.md>)逐窗核对。分幅后用 `cad.py river-labels`，沿实测两岸居中顺岸排，按原测箭头和视口旋角定流向。河名用天正 `_TCH_DIM`（SIMPLEX / GBCBIG），纸面 4.0 mm。只标流向须有明确依据。改窗用 `--refresh` 重投，重开用 `--audit` 核同版实印。


### 乔木以树心邻近关系分组

同节点、同种同规格的近邻直接串注。树心和当地株距决定近邻，计数线保持简单并避开别组树心、串线。道路、广场、草地分区、视口和底图显隐都不参与成员划分，无需路网资料。文字、横托与引线的图面避让在合组以后做。保留真实种植点和总株数，原标注组数可以改变。用 `cad.py planting groups` 读树表试分，用 `cad.py planting-layout` 写入副本并复验。


## 既有种植图整批重标

同版已有乔木树组、计数线和单支双行地被，需联动重排时优先走 `cad.py planting-layout 实物关联.json --out 新目录`。本机用已构建的原生模块，输出独立副本与重开实印。不得手填候选点或为个别对象指定避让方向。先读[全组输入及印后检查](<references/planting-layout.md>)。仅改既有标注，新增分组、合组与缺失标注另走对应专项。


重画道路接点，先沿[主支路顺接](<../cad-check-review/references/approved-plan-tracing.md#岔口与主路顺接>)核实测与派生控制。派生交点有双侧边证据时用 `cad.py fit-junction` 比较原接法及相邻位置，保留核实过的单弧与净宽。

已有乔木引线折角或角尺斜杠断口，按[旧标注原位返修](<references/existing-repair.md>)用 `cad.py repair-existing --job 本次返修.json --out 新目录`。本机已编译，直接读取原生对象，保留未选中项。查跨幅计量和关系库副本用 `cad.py relations --help`。

共用缺陷按[项目登记的技术回传路径](<references/production-model.md#共用缺陷回传与原项目实测>)走 `cad.py feedback`。若 status 返回 via_project=true，执行、校审只报项目管理，由管理判断是否转开发。普通改图和交付留原项目。[全量重新生成核对](<../cad-check-review/references/linked-sheet-audit.md#全量重新生成核对>)先在隔离稿按新画工序完整生成，保存后再与旧稿、旧标注逐项比。只在合稿和出图时复用不变项。

按当前客户端选定的模型调用本机既有程序。先程序复核，疑难图面由已登记独审处理。脚本开发和母样提炼分开，见[职责](<references/production-model.md#cad-执行与独审分工>)。

**网格尺寸定位图，从净底板开始。** 有已分幅、同尺度、正投影图框，图签含节点名和图号，图内有同类天正原生母样时，直接执行一次

```text
python scripts/cad.py grid-dimensions --drawing "底板完整路径.dwg" --area "图签中的节点名" --out "新成果目录"
```

本命令完成原生取数、连续尺寸和路宽、半径、坐标、保存重开与实印检查。先看结果里的两页或多页 PDF、差量和待核项。尚在运行就接回同一次调用。遇到 CHECK_REQUIRED 只核对应问题，禁止另写替代生成器或拿散件凑通过。已有标注的局部改图走 dimension-repair。纯审查不启动写图。见[适用范围和复核](<../cad-dimension-annotation/references/grid-native.md>)。

接收方首次装包，先按[生产模式与分工](<references/production-model.md>)接好项目清单、角色和宿主。CAD 工序从本入口运行。通用对话控制 `codex-chat-handoff` 与项目治理 `project-reasoning-loop` 按[自家仓库索引](<references/companion-skills.json>)独立安装。

**按图种限定成图内容。** 每幅先套[图种模板](<../cad-layout-sheet/references/sheet-frame-templates.md#新增或改写文字的准入范围>)，确定允许的文字和标注位置、字段来源及母样做法。未列的不生成；实印多出的退回该图位。已批准的实测/初拟/待核表达按原指令保留。

**先看公共整改。** 执行与独审取相同的 correction_index。按图号、对象、分稿或版本用 [cad.py corrections](<../cad-check-review/references/cad-project-assembly.md#公共整改清单>) 定位。局部退原作者，公共下游等合稿再统一修一次，改完必须同版复审。

**先接原计划。** 已有绘图计划用 `python scripts/cad.py next --record 原清单.md --node 节点号`，按需加 `--role execution` 或 `--role review`。返回一项当前动作和实际输入版本。observe_original、verify_original 先收回原请求和结果；await_dependency 等所列依赖；obtain_source 只补缺失资料。只执行当前角色的可执行工序。完成后用原 collaboration plan 的同版回执更新原清单。需要新任务时再用 task。

**按构件重排和复查整册。** 使用[现有对象库和同版读回](<../cad-check-review/references/linked-sheet-audit.md>)运行 `python scripts/cad.py project-audit --relations 本批输入.json --out 新目录/比对.json`。先按图名生成应有内容，再对照当前源、视口、图签、图例、索引和断面。只回有差异或证据不足的项。

**旧项目与目录。** Word 目录和带书签图册用 `python scripts/cad.py project-audit --help`，按图号、图名、当前保存回执核对。 有正式目录时先运行 `python scripts/cad.py project-check --record 原清单.md --sheets 图纸目录.csv`。按编号、图名和文件角色合批，来源为标准图的构造页沿标准图入口。有冲突的图号单列。已验范围未变复用原结论，不能凭目录核对判图纸通过。旧项目 next 带原角色，返回 read_original 时沿 reader_args 只读原清单。首次接手先核当前要求，已握有同版范围才用 --steps-only。没有在办指令不启动。

**私有宿主。** 仅已有原生 TDbRadiusDim 替换，原项目已核 DLL、授权范围和独立宿主时，由原执行调用 `execution_kernel.submit_private_radius`。每单隔离输入、另存和回执置于同一新目录。内核校核并交给原宿主一次。ALREADY_SUBMITTED 先看原回执。保存后仍需重开、查差量及同版出图。通用安装不提供该项目插件。

**网格尺寸。** 共边先按实际显示、有限测段和作用判定，连续尺寸及审美→半径及审美→少量坐标落余白及联审。坐标不预留，末排仍挤才对必要点微调空间。不同坐标的斜段、水平承托不能交叉或搭接；末验按 `dimension-repair --native-overlap` 读 coordinate_conflicts 并核实际印迹。

**识图与校审。** 本件杆、邻黑线、灰网格分开量。取笔画中心线最小距离减两笔半宽，负值表示印迹相交。核邻线实际归属、正式纸面和项目约定。灰网格可穿且字仍清楚时只提示，同条件优先贴边少穿字。相同版本和范围的少量局部图直接附图，附对象、判据、量值和未决项，一次审完。子任务只回本版图号和差异。旧稿、依据冲突、跨幅关联、独审签结由原责任人处理。

**共用执行内核。** 新项目直接用同一安装目录的 `cad.py session`，每个项目显式绑定自己的状态文件。用 `session capabilities` 读取内核版本、SHA 与本机支持的命令。旧项目原入口保留宿主适配、图纸边界与角色保护；锁、版本检查、幂等派发、等待、失败核对由共用 execution_kernel.py 处理。接到已登记请求或超时沿原号读回。更换版本时只在安全保存点接续。

**用量与时间。** 按已登记的原返修批次运行 `cad.py trials --db 原计量库 --batch 批次号 [对照批次号]`。在途读已发生的阶段和实测用量。只对同源、同任务、同范围、同独审及已记录实际档位的通过结果作对照；缺失值保留未知。计费与 Token 分开，模型档位由当前配置决定。

**接单。** 在本目录运行 `python scripts/cad.py task "本次要求"`。如已有图号、当前工序或方法编号，直接沿原记录接续。多个图种分别核职责。命中结果只提供可用方法，缺实际对象、测点或工程取值时只核该处。

**执行。** 用返回的 `next` 读取这一步。例：`python scripts/cad.py --sheet-kind "尺寸定位图" --practice continuous --compact`。同时返回判据、代码入口和反例。需要某个参数的具体适用条件时只展开对应 `--method-id`。同一聊天、同一工序复用 `--if-practice-key 上次的practice_key`；收到规则变化、进入新工序或更换聊天时重新读该步。

**原生接口。** `python scripts/cad.py session describe 命令名` 取当前参数。需要预检时用 `host check-params --kind 命令名 --params 作业.json`。沿本项目已绑定状态提交，已有原号用 `session --state 项目状态.json status --id 原号 --wait 20 --compact` 等同一回执。仅 `SUBMITTED` 或等待超时不能销项。遇已登记派发异常，按 stage、error、send_attempted 核后态。项目专用 batch、deliver 等以当地实际客户端帮助为准。

**统一建项。** `python scripts/cad.py start-project --record "项目/清单.md"` 先验证本机统一模块目录，再建立原清单及带目录版本的短入口。已有项目加 `--sync-guide` 仅同步托管段。运行 `project-check --record "项目/清单.md"` 核当前目录与原清单的绑定。项目只记录图号、来源、参数、角色、当前工序和变更，模块与公式从选中的一套安装实时读取。不同项目的宿主连接以各自会话状态为准。

**先定起点。** 从原项目清单取本次范围、最新保存稿、人工修改、项目阶段、图种、目标图号及要保留的对象。用户指定了图幅、对象或母样就直接定位。新项目才组装全套计划。在途返修从最早受影响的一步接回。

以下命令均在本 Skill 目录运行。迁移到新机用 `python scripts/cad.py host hosts` 列实装 CAD；按[宿主选择与诊断](<../cad-check-review/references/receiver-quickstart.md>)绑定项目的版本。首次接入或迁机用 `python scripts/cad.py doctor` 核当前安装位置、专项、方法库和可见 CAD 安装目录。宿主写图能力以该机该版本的原生调用及保存读回为准。

| 收到的工作 | 先做什么 | 选择入口 |
|---|---|---|
| 从零启动一套图 | 定草图／可研／初设／施工图／设代，按交付目录区分自绘、引用、待供 | [绘制流程](<references/drawing-workflows.md>)。`python scripts/cad.py --assemble-project examples/project.json` 可预演 |
| 已有底图，准备深化一张 | 绑定现行模型、布局、视口、比例、采用稿和保护项，按正式图名确定应有内容 | `python scripts/cad.py --sheet-template 图幅作业.json`。只查实物用 `--module geometry`、`hatch` 或相应专项 |
| 批量种植标注、草地重划 | 乔木、地被及同幅邻注合批检查，地被核真锚与母样，重划核原范围净量 | `cad.py planting write` 核实际载荷，`cad.py planting saved` 核保存版。[作业格式](<../tianzheng-planting-annotation/references/planting-batch.md>) |
| 局部退修、接续或合册 | 连续尺与半径定后再调坐标；种植、指北、图幅显隐按母样分项销账 | [任务顺序、接口及保存复核](<../cad-check-review/references/revision-sheet-checks.md>) |
| 现有标注按样式修改、尺寸重新排版 | 取原保存句柄、侧别和源段，合格邻尺固定，只核受影响图位 | `cad.py annotation-repair`、`cad.py dimension-repair`。[批量改字与尺寸局部审美](<../cad-check-review/references/annotation-local-repair.md>) |
| 按母样标注、发现排版问题 | 定对象角色、真锚和读向，核母样所在正式图位，取原生整组和纸面尺寸 | [标注与审美](<references/annotation-layout.md>)。`--module dimension`、`--module elevation` 或 `--annotation-request 作业.json` |
| 改了一处，需要知道还牵动什么 | 从对象和有限测段追到同显视口、尺寸、索引、断面、表量及正式页 | `python scripts/cad.py --object-change 变更.json`。分稿先用 `--parallel-edits 分稿.json` 判冲突 |
| 要打开宿主、实际落图或接续返修 | 核本次副本和执行者，取已有模块与当前宿主，写后收原生回执 | [运行与交接](<references/execution.md>)。`--module runtime`。原生母样写入用 `python scripts/cad.py native-style --help` 查参数 |
| 完成一幅、交审或整册出图 | 保存，读回本次实改对象，交同版图位。按变化替换原册中的实际页 | `--module visual_review`、`--module delivery`。小批可提前送审并继续下一幅 |

**路口接续。** 读 `geometry/junction_continuity`。同一路线按长弧趋势顺接合并。岔路从原始偏移中线沿原段接入，交不上时单列讨论，不自动补线或换弧。

**改动与铺装共边的路缘。** 用[实边联动](<../cad-check-review/references/approved-plan-tracing.md#先道路三条线与广场实边再填充>) `python scripts/cad.py paving-sync plan` 生成整组待写对象。另存后 `verify` 加局部实印。

**先辨描图目标。** 只描边时用 `python scripts/cad.py --method-id geometry/visible_single_edge`，执行 `trace-edge`。锁同侧原图实边，逐段验线后停。已有该步回执，要求最小拐点或简化边线时调用 `reduce-edge`，不再重新选边。若要求降低最大偏差或处理树影，沿同一底图读 `geometry/refine_visible_edge`，用 `refine-edge` 做精度复拟。彩平概括主路时锁接点、切向和主要弯势。浅色铺装与路面连片先读 `python scripts/cad.py --method-id geometry/paired_pavement_source`，调用 `trace-corridor`。原始边与复测候选同行保留，路宽冲突另列。精确描边仍核最终双侧。

**先分清“描出新边”还是“在已有边内填充”。** 按当前清单为道路指定的底图生成道路，先锁每条路左右可见的原像素边、遮挡和端点，再拟合／派生，保存并重开最终外缘，按同侧双向最大偏差及区间覆盖复验。即使同单还有树位、绿地，也先走[道路描图专项](<../cad-check-review/references/approved-plan-tracing.md#bilateral-visible-road-edges>)。规格可写 `trace_subjects: ["road_edges"]`。仅改已有闭区填充时沿用同版边界。

接手派单时，优先用单内 `--method-id 模块/方法` 从当前安装包定位本步规则与实现；无编号用 `task` 定位，按返回步骤接续。搜索未命中时，说明所用入口、版本与实际缺项。规则已定位时直接按正文和已登记工具执行，回传原生回执或同版成图。当前聊天首次按编号读方法；同一工序再次调用可加 `--if-method-key 上次读回值`，规则来源或登记实现变化后重读。新聊天不继承其他聊天的已读状态。

**方法不熟时。** `python scripts/cad.py --workflow` 列工序。`--scenes` 列已登记的场景。`--query "标高 引出 默认字体"` 命中同类问题。`--module 模块名` 给出源依据、实际实现及其适用范围。先读命中步骤，缺哪项证据就补哪项。`--annotation-guide dimension` 等专项详读用于首次接入或规则变化。

**先用天正对象自身调整。** 定位同图种、同角色的合格原件与待改件，先用同类型原生标注的样式选项、尺寸参数或显示夹点满足本次要求。区别显示控制与真实测端、圆心、高程锚点。只有本次已确认且在该宿主验证的兼容途径才加入可写作业。分清工程真值、母样应保持的画法、允许变的字段，以及会随文字或比例联动的几何。天正复合标注沿用原生类、夹点和内部显示文字。普通 CAD 原生图元按真实组成处理。普通控制点首次生成可带新字串。已有标注换文案先用该对象已验证的文字编辑入口，再沿原方向复量承托。`native-style` 在已有组上修样，`expected_text` 是原字串校验值。只要求改圈色时，到圈色为止。没有对应母样的对象记入本批未决，其余照常办理。

**用脚本处理已定规则。** 从作业参数生成应标项和普通尺寸顺序。遇到局部拥挤按阶段分流，保留道路必要控制。施工图需要的控制转入明确详图。遇到填充扣孔后环数已变、事务内面积未变，直接核另存版：`python scripts/cad.py hatch-cut 请求.json`。[经验的脚本入口与样例](<references/execution.md#经验的脚本入口>)

**跨对话派单。** 用 `python scripts/cad.py collaboration --help` 和[项目接续命令](<references/collaboration.md>)沿原清单发出或接回。用 `python scripts/cad.py companions` 找自家仓库的配套 Skill 与接收机配置说明。

**交付状态。** 分开写“已生成”“已保存读回”“已审图”“待核”。交付给原角色时只带当前稿、受影响的图号／对象、未决项和证据位置。

## 分幅后局部联排

用 `cad.py plan-layout --job 作业.json --out 新目录` 联排园建实边、角尺、坐标、双岸河名。先核候选，加 --apply 写隔离稿并实印，--check 复验。双岸已核的 river-labels 使用 confirmed_banks 按双岸居中，保留原测流向。
