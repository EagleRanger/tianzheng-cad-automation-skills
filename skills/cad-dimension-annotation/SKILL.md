---
name: cad-dimension-annotation
description: 生成、调整和核对AutoCAD或天正的线性尺寸、路宽、圆心角、半径直径标注，检查真实源段、测量语义、原生文字与外带排布。批量多段线命令开发另路由已注册专用Skill。
---

分清同版返修与净稿试排。先核被标注线、实边、压边和视口。已确认的灰色细设计范围线允许压过，不能将真实路缘、铺装边界或尺寸界线按灰线豁免。已有图局部联合排布按[现有图成组返修](<references/grid-native.md#local-bands>)，禁止改成逐件硬写偏距。


[路网与铺装争位](<references/grid-native.md#continuous-road-first>)时先保路网整组连贯，初排可整体选侧，返修只动问题件，先换侧后单独拉远。外移仍放不下广场细部时，允许尺寸就近压铺装，细部弧度交详图。角度统一显示两位小数，保留末尾 0。半径优先在本弧角尺同侧就近引出，优先避免穿过其他道路及其标注。从净底板新做网格尺寸定位图，先走[共用原生批处理](<references/grid-native.md>)。用总入口 grid-dimensions 一次完成，不从散件开始。

实际CAD执行及施工图绘制/校审共用[执行优化 V3](<../cad-check-review/references/construction-drawing-workflow.md#lean-cad-execution-v3>)；首次接入或版本变化读该节，未变直接复用，项目只留差异。

实际新增或改绘CAD对象时，先调用[共用标准画法](<../cad-check-review/references/drafting-standard.md>)，复用用户既有施工图的道路、铺装、图层及专业样式；本项目已选且条件未变的样本直接沿用。只读检查、纯代码开发不因此启动绘图。

# CAD尺寸与圆弧标注

<!-- VIEWPORT-TEXT-20261216 -->
**视口所有标注**按纸面 4.0 mm 布置，紧凑时最低 3.5 mm。普通正文低于下限时重排。天正原生索引以 Height 3.5 为基准，圈内文字由天正自动适配，保留整圈和比例，不按小字放大。生成和返修均按真实视口和出图倍率换算，含底图及叠在图窗的纸空间引出。保存重开后用 [cad.py viewport-text](<../cad-tianzheng-automation/references/river-viewport.md>) 逐窗查显示子件，偏小或未核不通过全图字高。


原生旧角尺的斜杠断口，使用[固定返修入口](<../cad-tianzheng-automation/references/existing-repair.md>)的 `cad.py repair-existing`。先核实物与保护范围，两头实测接合后再看同版印件。

全量返修先做图位和源角色去重，按连续→半径→坐标顺序每步排后核图。不预留坐标位。先排定连续尺寸、路宽和半径，完成各自审美后，坐标只用剩余空位。网格图先列齐放样所需的交点、端点、真实转折和铺装控制。能清楚排下就保留；只有核实拥挤才局部精简，逐点说明。必要点仍放不下才局部微调联验。同幅同净宽无独立作用只留一处。初设先留全量稿，逐项记录真冲突、原句柄与详图去向。坐标和半径必须同框复核，不能把杆穿字许可用于正文互压。
- 原单有 rebuild、marks 和分批写回时，运行 `cad.py dimension-repair 作业.json --batch-receipts 第一批.json 补写.json --reopen-census 重开.json`。保原件需加 `--original-census 原稿.json --preserved-key 作用键`。SAVED 仅代表保存，按 pending 补差，失败不清零，CHECK_PAPER 后再验实印。
- 俯视无旋转原生普查运行 `cad.py dimension-repair 普查.json --native-overlap --handle "*" --dwg-sha 保存版指纹`。按每幅实际冻结、比例和可见字框全组筛查。pairs 逐处核印迹，缺字框只补对应原生件的图证。小范围重排也要连同变化后的邻字、承托、端划、落点检查。

先读项目唯一要求及[六类标注共同判据](<../cad-check-review/references/annotation-control.md#annotation-common>)。真实源几何和测量语义先于排版；普通植物/索引引线的90°规则不能套用尺寸线。图种、尺寸必要性和源轮廓均按当前项目。

建稿、生成尺寸或收到单位及精度意见时，读[单位与精度](<references/units-and-precision.md>)。毫米尺寸默认显示整数，米制测量系数 1000，毫米制系数 1。核实际生效样式及对象覆盖。

<a id="dimension-sheet-steps"></a>

## 尺寸定位图执行顺序

局部尺寸审美用总入口 `cad.py dimension-repair` 复用原保存稿。按句柄固定已合格邻尺，沿同侧实边与 H 共带选位，校审复用同一套实字碰撞判据。[局部返修步骤与输入](<../cad-check-review/references/annotation-local-repair.md>)。

道路全标先用[原始接头与实印核对](<../cad-check-review/references/annotation-local-repair.md#dimension-line-support>)的 `--road-joins` 比较顺、逆两个端头，按当前有效直弧和原图种重新算应标项。依次完成连续尺寸和实印、半径和实印、坐标和实印。候选未合格只返同组调整。半径数字与尺寸数字之间按同幅原基准加两字宽；文字碰端划或实心箭头也退修。

同一轴的连续尺先整排看。相邻直弧共切点处，两边尺寸线端划要落在同一点。前后同侧同带而中间孤立换侧时，若原侧合适可把这一件恢复到两邻尺的原带，拥挤时允许单件换侧，不为避半径杆挪角字。弯道末尾若见孤短直尺，先查[原段是否为补接线](<../cad-check-review/references/approved-plan-tracing.md#terminal-arc>)，按最终实物重建该组。不得只隐藏仍有实际用途的尺寸。

尺寸文字按母样离开本件尺寸线，字下直线或圆弧保持连续。先按纸面读向、母样和左右邻尺定侧。单件拥挤锁住整排原距离及所有合格邻尺。先试问题尺寸本体等距换到被标注线对侧，再试只把它拉远，文字随本体。直尺取中点，角尺取有限尺寸弧的角平分位。正文只有线上、线下两个居中位，普通尺和短尺分别按同类母样核实间距。已确认的实印优先，净底板未排出不能代替原图验收，禁止沿线、沿弧滑字或自由平移。逐项核端划、支路及引线。都放不下只退该件，禁为它挪整排。单独翻字仅在统一读向或必要避让时使用。保测端、圆心和量值，不加辅助线。允许半径杆穿角字不等于允许文字切开本件尺寸线。存在同版重开清单与实印时，按[字下线核对](<../cad-check-review/references/annotation-local-repair.md#dimension-line-support>)运行 `cad.py dimension-repair 普查.json --paper-lines 出图回执.json --dwg-sha 保存指纹`。

修连续尺寸只动目标，不缩小邻字检查集合。以保存版本和责任幅锁定当前字组及前后两侧邻字，角度含度圈，按同版实印笔画运行 `cad.py dimension-repair 同幅.json --handle 目标句柄 --ink --dwg-sha 保存版指纹`。传同显域的独立 `visible_text_handles`、`inventory_basis` 和对应 `owners`，别从已移动对象反建邻字清单。缺一邻字沿 VIEW_INVENTORY_NEEDED 补该处。两串不相交但端划挤，只调局部；下一次仍验另一侧，字间穿压和允许的自杆压字分开。

全量计划从 `--module dimension` 逐行取 `procedure.steps` 及同位 `procedure.step_ids`。首项定范围，其余六项分别登记和交接。已有同版成果标明已验；连续、半径、坐标三次审美各有自己的步骤。字号、字宽和笔画沿[标准图纸面文字模块](<../cad-text-style/references/standard-drawing-text.md>)核母样。

1. 定图幅与本轮任务。按正式视口、当前有效实物和原要求列源段、量测角色及轻量或全量模式。先扣已确认省标和共边重复。
2. 作第一遍连续尺寸。用 dimension_coverage 的 --request 出清单，沿已证原生入口标直段、圆心角和真实横断路宽。
3. 作连续尺寸审美。 角值先在本件尺寸弧旁沿母样就地排字，指定侧能排下就取该侧。沿道路实际行进方向定左右，连通的同宽段先共侧、共用近带。实边加 H，字在外取 1H、夹字按原公式。局部挤处单列。按源段清点缺尺，并在同版图幅核实字、箭和带线连续性。
4. 作半径。选择「弧中点直出」（默认）或「靠角度字边」。后者只在同侧字边容得下箭头和径向杆时采用，拥挤就退回真弧中点。保持道路侧别和原生末端对齐。
5. 作半径审美。先看整段引线方向、杆长、读向和末端是否整齐，再标出实际读不清的局部。R 箭头或杆穿过连续尺寸字允许，R 正文另按字间净距审核。
6. 作明确要求的坐标。按真实放样控制选点，排引出及文字。
7. 作坐标审美和同显自检。核同版的连续尺寸、半径、坐标和保护项，再按本图种核网格、索引及备注。

## 尺寸图的轻量与全量模式

用户分类可直接传 sheets[].families；指定类型的单项指令走 dimension_coverage.py 输入.json --request，传已绑定的 sheets、有效 features，以及 instruction（例如“标半径”）或语义明确的 requested_roles。输出 tasks 的每行是图位、源、段、角色，供对应原生生成器合批执行。当前图种的专项完成与整批全量验收分别结算。

先按[图种与标注角色的识别](<../cad-check-review/references/annotation-control.md#图种与标注角色的识别>)确定本幅职责，再按所选深度从几何生成应标项。

尺寸标注深度由本次交付确定。轻量只做网格、少数主要放样坐标和路宽。全量在此基础上，把本幅有效工程轮廓、道路和定位控制区间逐项展开：直段长度、弧段圆心角（度）、半径 R，以及弧段或按实际直弧里程合并表达的长度和其余有放样用途的坐标尺寸。以共边、分段合并或跨幅承接消除重复时，须把源段与承接尺寸逐一对应。图形密集先近带分排、避让和调整读向。工作清单从几何及图幅独立生成，按源、段、角色、幅号结算；已标R不核销角度，已标弧长也不核销角度。

实际读取 scripts/dimension_coverage.py 的 depth_worklist / --depth，输入 mode=light 或 full、features（source/segment/kind/views）、required_sheets、complete_source_sheets 以及同版已核对象 observed。沿线区间合并时只在同一实际尺寸确已覆盖所需区间且符合项目表达时登记对应关系。先用原生几何/测端、实值及可见性核验后才入 observed；另做整幅审美和用户指定的零索引检查。

源资格先看项目当前实际用途及明确范围。现建或保留道路是否需要新施工定位，按本轮阶段、图种、原条和实际设计联动确认。项目明确省标的源段从连续尺寸、半径及坐标候选清单各自扣除，并核相邻仍有独立用途的控制。缺中线只用于提示核源。

界线过长、起笔离测点远或多幅比例不一时，先判原生类型，按[有效纸面长度](<references/units-and-precision.md#autocad-界线与有效纸面长度>)区分天正整体 Scale 与 AutoCAD 五个长度字段的单次换算。

## 类型路由

米制等比的[现状标准断面](<../cad-check-review/references/terrain-sections.md>)取起终桩的水平距离作为总尺，模型和标注均按米时量值系数为 1。用同一张图上的实距与可靠高差各复尺一次。

| 实际任务 | 方法 |
|---|---|
| LINE或线性路宽/长宽 | 当前合格原生线性尺寸；核实际端点及真实垂直断面 |
| ARC/多段线子弧圆心角 | `TDbDimension2`等当前已证原生角度；表达度数，不用弧长冒充 |
| 半径/直径 | `TDbRadiusDim`等实际类型；保圆心、源弧箭头及R/直径语义 |
| 运行/修改“自动批量多段线尺寸”命令 | 读取`../tianzheng-batch-polyline-dimension/SKILL.md`及其当前能力注册入口；不重写业务算法或默认重放历史命令 |

定向读`由接收工程提供的路径`的N05—N12/N19，以及同根`TIANZHENG_NATIVE_ANNOTATION_ADJUSTMENT_AND_COLLISION.md`的garden42和半径原生联动节。通用标注修改沿本项目当前执行者，不能因为读取批量命令研发Skill便向旧项目派业务。

调整之后按[实际变化与后续联动](<../cad-check-review/references/annotation-control.md#有改动按依赖顺序复核>)接原批次和保存回执。

## 连续尺寸先排、半径后排

连续尺寸先按正式视口筛共边，再排 H 带。把同一物理边界、实际显示层次和有限控制段投影送入 feature.shared_edge_coverage，由 sheet_annotation_roles.annotation_request 和 dimension_coverage.audit_depth 共用判定。投影区间在被覆盖段自身的 0～1 参数上取并集；上层已保留的一段或相邻多段全覆盖、下层没有独立控制用途时，省去该幅该角色的重复尺寸。仅局部覆盖、存在独立施工控制、跨幅不可见或证据缺失时保留核查。02-303 的 2.90° 已归为共边省标，不能作 1H 图面验收样本。

连续尺寸的审美按实测字高 H 计算。取从源线朝尺寸线的局部法向，文字实际锚点相对尺寸线有正负，文字朝源一侧用负号，背离源线一侧用正号，不按屏幕上下判断。保留同类原生字位有符号间隙和切向位置；仅预测时缺字位须看两侧候选，原生图面复核再认定。闽江普通夹字带 B_raw=max(W/2+H/3+T+H/3,1.6H)，T是目标切向字的法向厚度，向上吸附已验候选带。另一侧保留原生有符号字距，用字形实际投影核可见实边净距；不能把夹字所占厚度无条件再加一遍。字形整体在尺寸线外、两线之间无字时，沿局部法向从被标注的可见实边到尺寸线按 **1H** 紧凑起排；实箭体、邻字或尺寸线有实际冲突才局部放宽。母样可提供较宽备选。园路中心线的偏距等于**所选侧实测中线至路边距离 + 从实边起算的单线 H 带**；道路左右分别量，避免以全路宽参与吸附再加一次。路宽横断尺维持就地居中。源见工程 knowledge/USER_REFERENCE_ANNOTATION_SCALE_OFFSET_CONTRACT.md、scripts/plan_road_restored_scale_layout_v1.py。

全量混排按六步执行：连续尺寸 → 连续尺寸审美 → 半径标注 → 半径审美 → 坐标标注 → 三类同显审美。道路沿里程核齐源段，先成一条主尺寸带，再成组排同侧 R；角度字接近留作图审，个别文字不支配相邻 R 换侧。坐标控制可提前只读确认，落图和排字在半径审美之后；单项指令按明确范围。先把直段连续长度、圆心角和横断路宽按真实路线、界面及负责视口排清。保用户认可的角度尺寸带；路与铺装可分侧时分侧。同幅、同一连贯实宽路段、同宽且表达足够时共用一处路宽，可沿该段移到清楚的真实横断，宽度变化或独立放样控制仍须表达。先在暂不显示半径的保存版上核实字、线、箭头、真实铺装边和同幅邻注，按实际图幅冻结已排清部分。一个共享对象涉及多个视口时取这些幅的约束交集。该幅可直接进入第二遍；局部冲突回原图位返修。

默认让半径杆穿本弧角字中心。按角字实显中心投影到本段有限弧，未移字时取弧中点。先核同侧近带，窄位用同尺度原生母样字宽再细排，不能因文字估宽或过粗步长把箭点推到尺寸界线旁。半径正文仍核实际字距，邻注与另一条道路单独检查。重开核 radius_routes 的字中偏差和端线净距。

半径位置有两种排法。弧中点直出取源弧半长处；靠角度字边取同一圆心角实显字串（含度号）的边侧。先量字边至两条尺寸界线的可用空间，再按当前视口实际箭头宽长、杆长与样式净空试放。字跨两界线、选定侧余量过短、箭头或杆与任一实际有限界线叠合，均回中点。R 箭头或杆经过连续尺寸数字允许，保天正原生数字的位置、读向与自动排字。只有 R 正文对尺寸正文核 G₀＋2w。保道路侧别、真源弧、径向及字尾齐端；需要调整的箭位仍取同一有限弧。

施工图前阶段的铺装广场按局部图面降级。连续尺寸清楚、个别 R 经正常分侧、选位和合理延长仍放不下时，仅省对应 R。内外轮廓同时标会互压时，先只标最能表达形状的主外轮廓；主外轮廓单独排仍不可读时，该广场可不标尺寸。仅对明确的广场实物和实际图幅生效，其他道路、共享放样控制、网格和坐标按原要求。将已核局部图面、采用的层级、涉及的源段/角色及原因记入原图位记录。缺证项保留待核。施工图阶段在主图正常分侧、就近排布后仍放不下的必要尺寸，必须补局部放大详图。主图保留能读清的外轮廓、整体定位及必要控制；按项目允许的索引图或明确的范围、部位与图号建立可追溯对应。放大详图逐段补足确需承接的长、宽、角度及半径，核实正式比例、真源、测端及字号，并用同版实际出图检查可读性。实际图号、取景、应标项与实标项对不上，记作“待补详图”；不能以初设简化、隐藏半径或一句“详见大样”销项。

广场坐标同步按[道路先标与广场局部坐标密度](<../tianzheng-coordinate-annotation/SKILL.md#道路先标与广场局部坐标密度>)。验收以 plaza_coordinate_reviews 单列当前幅的坐标排布证据；尺寸拥挤记录不会自动豁免坐标。

已核拥挤的图幅从原 `dimension_coverage.py 作业.json --request` 或 `resolve_cad_method.py --annotation-request 作业.json` 接续。保留全套当前源项，传 `density_evidence` 中同一保存版的 `drawing_sha256`、`geometry_sha256`、`native_sha256` 和 `project_stage`，沿用本图 `--depth` 的 `plaza_reviews`、`plaza_coordinate_reviews` 与 `construction_crowding`。坐标省标另需 `complete_source_sheets` 和 `observed` 中已核道路控制。`tasks` 按真实图幅扣除 `scoped_omissions` 及转入详图的对象；同一构件在其他幅上的职责仍按各幅核对。施工图的转移项留在 `detail_needed`，用原 `detail_transfers` 和 `detail_sheets` 核已落实的详图，未齐列 `detail_pending`。工作单不删除原生对象，已标项按同版实际显示与明确省标范围处理。

道路组排从原 `dimension_coverage.py 作业.json --request` 读取。需组排的源段给 `layout_by_view[图号]`，含道路组号 chain、沿线 station、按走向的 start/end、原图连接容差 join_tolerance，以及由实边和实测字高获得的两侧可选 bands（以 H 计）。已有合格侧用 existing_continuous_side；已定母样用 reference_side；半径带 signed_sweep。杆长先取该连通段原生杆长的中位 H 倍数或实际文字承托所需的长度。选位由下方模式生成，原生重开按选定位置和有限源弧核对。按同版原生读回以 observed 登记角色和句柄。结果 road_layout.runs 给共侧、主带、源段例外及漏项；后续按实印验收。空的可排候选保留该源段。生成任务清单的排列次序不作为路线里程。

<a id="radius-over-paving"></a>

**长 R 先试本段同侧的铺面内空位。** 以当前正式视口、真实有限源弧与原生标注根绑定候选。把已确认属于铺面的填充笔画标为 `paving_hatch`，把真实铺装边界独立标为 `paving_boundary`；不能凭颜色将可见黑线整批忽略。R 正文可落铺面，可与本件引线重合。本件豁免只按具体根句柄认定，邻字、重要真边、他件杆与正文照原规则核。先试近带同侧缩杆；原箭点不容字时可沿同一有限弧试其他合法箭点，保真圆心、半径、道路侧和末端对齐。用同幅实际字高 H 比较杆长/H，同时核 R 正文与连续尺寸正文的实印间距。输出为局部候选，目标宿主读回后由同版实印定案。

## 半径文字与本对象引线

直接指令可说“半径用弧中点直出”或“半径用靠角度字边”。脚本用 `dimension_coverage.py 作业.json --request --radius-placement midpoint` 或 `--radius-placement text_edge` 选模式，JSON 对应 `radius_placement_mode`。靠字边在源段的 `layout_by_view[图号].radius_edge_sample` 给同一视口同一模型 XY 坐标下的 `text_outline`（真实字形边界点或保守的原生有向字框，含度号）、`extension_lines`（两条实际界线的有限端点对）、`head_length/head_width/rod_length/clearance`（当前箭头全长、全宽、预计杆长及含线宽的净空，纸面值按视口换成模型单位）。可用 `edge=start/end` 指定靠哪一端；省略时选余量较宽侧。按结果 `radius_fraction/radius_arrow_point/radius_placement` 写入。缺选位几何时用中点并标明原因。杆长变化后以实际长度复核两界线。

### R 字与连续尺寸字多留两个字符

本次要求“再多拉开两个字符”时，执行与审美共用 `radius_text_spacing.target/evaluate`。在同一纸面坐标系量毫米：冻结本次改前同类基准净距 G₀，取相同字高、字体、宽度因子的实印数字进位中位数 w，目标 G＝G₀＋2w。已够宽且齐端的保持；每次返修沿用原校准指纹。样例园建工程 01-508 实印 w≈2.003 mm，仅适用于其匹配的数字样式与纸面比例。

执行沿道路同侧，以主杆长试位。用完整 R 字与同幅相邻连续尺寸字的笔画边缘量最近距。若 d<G，保持箭尖和向外的单位方向 u，先在同侧延长自由端并保持字尾齐端。沿原杆向以有限笔画之间的实距求满足所有相邻尺寸文字净距的最近可行杆端，再查端齐。共线时可写作 L≥A＋W＋G（A 为邻注最外笔画相对箭尖的投影，W 为整串 R 的投影宽度）。斜交时直接量二维笔画实距。可用杆长不足时保留源段及字对，按所选模式复排。投影重叠而真实间距已足时维持原位。计算单位为纸面毫米，原生写入使用本视口实际变换。

派单在原 `--request` 输入给 `radius_spacing_by_view[图号]`，含 `baseline_gap_mm, baseline_ref, digit_advances_mm, digit_ref`。路段当前侧的 `radius_spacing_sample` 提供实显 SHX 笔画路径、笔宽、箭尖/杆端及可用长度，`paper_text_height_mm` 为该幅实测字高。`--radius-spacing-plan` 可单独核一个 R 的候选。审美用 `--radius-spacing-audit` 核保存后正式出图的笔画；范围必须含相邻连续尺寸字。按最近有限笔画距离扣除双方半笔宽；d≥G、字尾齐本杆自由端才通过。实际轮廓不可辨时留待实图量测。正式 radius 阶段带入原 `radius_spacing_by_view`，`reviewed[图号].radius_text_spacing` 绑定同一校准指纹、DWG/PDF SHA 及逐对象实测；预估值单列。

半径文字贴线要核本对象在当前正式视口实际展开的有限径向杆或合法文字承托段。默认末端对齐：沿本对象径向杆或末段承托朝文字侧自由端的方向，将整串 R 数值的字形外缘齐到该自由端。排版时先查当前半径对象或其原生样式是否提供可选的文字对齐方式；确认归属后直接选末端对齐，脚本按已实证属性写入并读回，几何公式用于校验。对象和样式均未取得可用开关时，再用已验证的显示夹点。核验时辨明真正自由端，折点及箭尖不能代替。取线段方向 u、长度 L，把 R 数值实显字形投影到杆向，并核字基线与杆的夹角；在有限区间 [0,L] 内量字形至线的横向净距，记录字形越出杆端的长度，两者除以本幅字高 H。另算纵向端差 (字形最外投影 − L)/H，零为齐端，负为缩在杆内。按同图同视口合格母样取纸面容差；字贴线但停在杆中仍需调整。错邻线、只靠无限延长线、字线脱离均需处理；缺少实显线、字形或可靠母样时交实际图面核读。最后在成图确认归属紧密且可读，再独立核红线内就近及同弧 R/角度字不叠。

#### 道路侧别与读向的有向字位

半径文字有向偏移以真箭点到实际自由端定杆轴 u，以沿道路里程的局部切向定左右，以实显字基线的实际读向 r 定字侧。纸面角度和距离均用当前正式视口。把同型母样整串实印字带近边在读向左法向的有向偏距乘 sign(u·r)，得到杆左法向目标横距。将整串实印笔画（含半笔宽）投影到从真箭到自由端的杆左法向。整个区间在正侧或负侧，才确定实际落字侧；近边取该区间最靠杆轴的一端。道路侧只用于布置杆，读向只用于换算母样符号，两者均不能代替落字侧。自动试排只接受与实际落字侧匹配的母样；反侧母样返回 `select_same_ink_side_reference`，字带跨轴返回 `review_ink_on_rod`，均不给写入位移。已核贴杆的零偏距从原侧贴近，候选最终字带也须保留原侧。按「目标横距 − 实测横距」沿杆的左法向修正。同一母样已量基线偏距时可并核，两个容差范围无交集就回查原生与实印依据。字尾纵向另核整串实际笔画向自由端的最外投影减杆长。保真箭与道路侧，不为躲杆穿连续尺寸数字移动角度字。两轴补偿后重验字间净距、字尾、基线角和线字接触。

沿原 `--radius-spacing-plan`、`--radius-spacing-audit` 和 `radius_spacing_by_view[图号]` 启用。本幅校准加 `rod_alignment`，给 `reference`、`reading_text_near_edge_mm`、`transverse_tolerance_mm`、`reading_angle_tolerance_deg`，已实测时可加 `reading_baseline_offset_mm`。原 `samples[句柄]` 或 `radius_spacing_sample` 加 `road_tangent_paper`、`road_side`、`reading_baseline_mm`（两端按读向顺序），及 `paper_y_axis`（CAD y 向上为 `up`，PDF y 向下为 `down`，x 均向右）。同一计算内所有坐标须来自同一纸面变换。计划输出纵向 `text_shift_mm`、杆左法向位移 `transverse_text_shift_mm` 和原输入坐标系中的实际位移 `paper_text_displacement_mm`，供既有原生写入按本幅变换换算；保存后重新投影验收。旧的无有向校准批次沿各自已定校验范围，本轮有向专项须给齐输入。

同时用 `rod_stroke_width_mm` 和已按视口核过的 `linework`（`linework_verified_on_sheet=true`），按 `adjacent_arc`、`extension_tick`、`heavy_boundary` 提供原生归属、该幅有限实印笔画和有效笔宽。线条与 R 正文实笔画、整串字带、及 R 自身有限杆分别核，字间空隙被真线切断也记冲突。相邻连续尺寸数字仍放 `dimensions`，只与 R 正文核 G；接本源弧的预期箭尖、本对象承托和普通淡底线无需放进 `linework`。有限杆已触禁止项时，继续延长无法避线，退回同弧局部复核；仅字带触线可在本侧杆长范围内找首个合格位。证据须覆盖影响到的正式视口，原生值与实际图面分别核。样例园建工程的 G=5.047346 mm 仅属该批同幅字间校准。

批量排版先查自由端误差与横向净距，再单列箭头侧笔画外伸。样例改造工程 R29 的完整字形实核中，有两枚字尾已齐、主体受托，但箭头侧局部笔画越过杆首。仅此项超出母样时查看该幅实图；勿为消除杆首投影差而破坏正确字尾或挪动圆心。尺寸按真实控制区间复核，几何可用时给 dimension_coverage.audit 传 measurement（路宽横断两端、区间里程或原生弧弦和 bulge）与 display_measure（实显角色和数值），分别核宽、长、R与度数；图面仍查同幅实字冲突。

半径首轮执行直接按箭头母样生成：从选定的有限源弧位置调用 TDIMRAD 或同型天正母样，核 TDbRadiusDim、圆心、量值、箭尖和自由端。中间轮运行 `radius_arrow.py 请求.json --native-stations`，给 `drawing_sha256 / source_tip_tolerance / native_receipt`，回执含同版 `sha256 / results`，行含 `sheet,h,type,source,segment,arrow,source_arc:{start,end,signed_sweep}`。重开核真正有限弧；如需核本轮落点，行带已选 `radius_station_fraction`。中点偏差仅作读数。正式出图用 `--saved-batch`，另给同版 `plot_receipt / views / tolerance`；按实际图号读取变更页核实心箭头与本杆。原生读回与纸面字距各有独立结论。

调整用原生显示夹点，保圆心、源弧箭点及实际半径，禁止添辅助线模拟贴合。保存后核原生值及同版正式图面。

## 生成与调整

默认把数字按正式母样在线布置，尺寸线就近取实际量测边。对压字或拥挤的标注优先调整正常尺寸线的位置与排布，保持尺寸值、实际测点、原生关联及天正默认线色。初设按批准深度选取主要控制尺寸。

按共用控制先筛尺寸的有效源资格，再排版：旧构件取消的清其失效尺寸，原构件变位的按当前对应源更新；两测量端点/源弧缺同一有效措施支持的直接列“待删除／待改”，不因附近任意边线或显示数字未变而继续美化。不把尺寸线或其延伸线本身当作被标实体，也不将匹配失败的尺寸自动改指最近另一构件。

1. 资格按实际物理构件判定：中线/偏移边线、主轮廓/压边、内外构件、同宽不同断面分别辨认。源句柄+子段+真实拾取位置完整，不能仅凭同数值去重或把侧边线当中线。
2. 先主要轮廓与必要非R尺寸，再按本图已验H归一外带排角度，最后排同侧半径。优先近带连续性，不为零交点把所有尺寸推远；有效细线相交与文字受压分别判断。
3. LINE核长度及单位；路宽取真实垂直断面，不能斜切后盖数字。ARC核圆心角度数、顺逆与bulge符号，不能文字覆盖把反角假改正确；角度异常按同源端点/原生测量修，不交换夹点猜测。
4. 样例园区乙已证半径样本g0圆心、g2源弧标记、g1尺寸线端、g3文字；先按源弧径向调g2让原生联动，再必要时微调文字，实际版本/拓扑先核。不得用曾致崩溃的Reset/猜测ABI恢复样式。模板顺逆、文字在线/线外取当前合格样例，不套另一图常数。
5. 优先原生默认文字关系，只对真实特殊冲突局部调整；不修改真实设计弧/端点或覆盖测量文字。尺寸异常救援只作用异常子集，其它已经合格对象保持。

## 尺寸按有限控制区间双向核漏

正式尺寸从本版独立源清单反查到责任图号、原生对象和纸面实字。依次核每个连续控制区间及关键 R，既有道路、台阶、真实折点和已合并区间按实际用途登记。用 `dimension_coverage.py 输入.json --issued all` 作交付核验；分步可选 `continuous` 或 `radius`。每幅列应印、同版原生匹配、已核实印、缺项和待分类。能创建、试标回滚、路缘尺寸或视口候选仅作各自阶段证据。

沿原工单提供 `drawing_sha256/geometry_sha256/native_sha256/required_sheets/observed`。用 `source_worklist={path,sha256}` 引用同版独立源清单，其中 `drawing_sha256/geometry_evidence/complete_source_sheets/rows` 绑定本次范围。geometry_evidence 取同版原生几何文件的 {path,sha256}，带 drawing_sha256 和 curves[].h/segments；旧读回另用 geometry_readback_receipt 绑定保存版与原生文件指纹。在清单中给 centerlines（本次中线根句柄）和 key_radii（责任图号、源、段），由工程从原生实物正查确定。相应类别无对象时明确给空数组。中线专属项标 source_role=centerline，关键 R 必须落在所指原生有限弧段。按当前中线实有的有限 LINE/ARC 枚举连续尺，段号从零起，缺责任幅或缺用途分类保留未决。每行给 `view/source/segment/role/decision`，`required` 表示应印，`exempt` 附工程理由及依据，角色未定列待核。实物身份和有限测段相同才可对应。同版原生行还须有 `origin=saved_native/drawing_sha256/finite_source_verified/verified/evidence/handle/display_text`；组合标注用 `component` 区分。实字由本对象原生文字投影的 `ink_search_box_pt` 定位，再在正式页该范围读字。

逐幅用 `issued_views[view]={path,plot_sha256,page,review:{path,sha256}}` 引用正式 PDF 和同版独审回执。页码从 1 起，回执给 `view/drawing_sha256/plot_sha256/page/actual_sheet_review/marks`。每个实际印迹给 `source/segment/role/handle/component/text/box_pt/read_by`，位置取该张 PDF 左上为原点的点坐标；可检索文字用 `pdf_text`，实际字形校对用 `reviewed_glyphs` 或 `vector_glyphs`。某幅确无该阶段应印项时，源清单判断与本幅实看各留相同依据（`no_required_in_view[view][阶段]` 与回执 `no_required_reason[阶段]`）。终审以 `method_audit={path,sha256}` 引用 `--issued all` 的输出和本次实际打印批。

尺寸双向核漏先从当前保存版核有效底板（外参或内嵌块及其变换）、现役设计根、有限子段和仍有工程用途的控制。独立列本范围各正式图幅需要的量测角色、控制起终身份和实点；同一根线可以同时有全长、若干有用分段、横向宽度，同一有限弧也可分别有半径及圆心角。沿线长、水平投影、弦长分别计算；回到原生端点或源弧核几何、单位、精度、正文与显示覆盖。用“源根/子段＋量测角色＋具体控制区间＋职责视口”做正查；再从每个实标反查。漏尺、旧控制已退的残尺、未知归属各自列出，不能把同根已有一把尺当作其余区间齐备。全图查漏的集合取全部有效根和应出图幅；局部修订证据只结算所列范围。

用 [dimension_coverage.py](<scripts/dimension_coverage.py>) 回放当前底板及同版原生导出的关系。requirements 的 controls 按真实控制身份给 WCS XY、state、basis 和职责 views；dimensions 每个原生 handle/component 给同构键、已核绑定和实际 visible_views。复合尺寸按可识别的量测分支读，跨幅合并同一分支的可见集合。已有原生尺寸族适配器先核有限弧拾取、圆心或实际端点，才给 native_semantics_verified。未绑定或查无当前用途的对象保留待裁决。已退控制另标，删除仍须原项目有依据。

连续尺寸从真实现役有限源段、当前量测职责和正式视口独立列应标项，随后从同版原生实标反查。depth 的 continuous_missing、continuous_reverse 和 continuous_duplicates 分别指出待补、缺当前控制依据以及重复对象。邻近的角度与直距可佐证同处实际控制，独立的横断、分段或测量角色仍各核实。已有短尺即使数值和端点正确，也要核当前用途及与同部位尺寸的关系。连续尺寸排版交接沿原分幅复核的 continuous_scope 携带该批 depth 输入，同版出图的 continuous_visual 按正式图号记录图纸和出图 SHA、证据、实际字形、箭与尺寸界线、邻注及阻断项。只核有问题的图位和共享对象影响的图幅。公式分数、已有标注集合和中间截图不足以通过正式纸面。

尺寸字形跨类型近碰在[正式视口联合图审](<../cad-check-review/references/joint-annotation-layout.md#同弧半径与角度的可读性>)另行核实。有效半径与角度只调显示，保留两者测量语义。

### 视口搭接处的尺寸验收

跨幅尺寸按同一模型注的句柄、子件、实物测段和量测角色验收。本组任一正式视口完整显示这枚尺寸（文字、尺寸线、箭头或端记及必要界线），且实印可读，即覆盖一次。记录实见的图号和视口，可与试排时指定的位置不同。所有视口都只显示一部分或均无可靠实印时，列为缺完整展示。各幅的片段不能拼作一枚完整标注。

`dimension_coverage.py 输入.json --issued all` 在同版 `issued_views` 中找完整证据。`viewport_inventory={path,sha256}` 复用本模型的实际视口及原生显示几何。源清单 `viewport_ids` 给图号和视口 ID，标注用 `handle/component` 识别。沿用 `plots/views/objects`、实际 `world_to_pt/clip_pt`、显隐、字框和整个标注的 `entity_box`。原生外包框含未打印的构造中心时，可用已展开完整可印的 `line_paths/linework_complete`（含箭头、端记及纸面线宽），或在本幅签认的实印中给 `annotation_complete=true` 和整枚标注的 `annotation_outline_pt`。完整实例可重复出现在不同视口，汇总按同一对象计一次。邻幅裁字、残线及旧的清残提示仅供[分幅交接排版](<../cad-layout-sheet/SKILL.md#分幅交接位置>)，无需为了尺寸通过而另做限显或复拍。

<a id="local-dimension-crossings"></a>

<a id="dimension-text-in-place"></a>

## 尺寸文字就地排与引出用途

**数字先按本件尺寸弧或尺寸线就地排。** 按当前图位、同角色母样和本条的侧别要求试近处位置。区分原有尺寸弧、界线、箭、正常的径向杆／承托和为了外抛正文另添的牵线。数字可与已认可的本件引线合理叠合；这个许可只用于判断现有画法的碰撞。禁止把它当成开启移动文字引线或另画 LINE、LEADER、折线的理由。普通角度位置不够时保留测端、圆心与量值，在原近带局部调整或按该项挂待核。

对已有尺寸分别核母样、准备写的属性、实际读回和同窗笔迹。单独看到 DIMTMOVE=1 只能定位候选；同时出现移动字和附加引出时按该对象原母样判断。用户指定某一枚放在右侧，按该尺寸弧在图面的局部右向、字位、读向与右侧邻尺核验。原设计需要的索引、树组、做法引出及带杆半径保留同角色原生形式。单论角度数值正确、句柄未换或额外牵线连得到自身弧，均不足以证明画法符合。 执行在 `--annotation-request` 的 `local_dimension_scenes` 中取本次对象的 `text_placement` 及候选 `text_display`；复核用 `--local-layout-audit`，正式图位在 `--depth`／`--issued` 的 `required_dimension_text_review` 按图号列这一批实际需查的句柄。

<a id="native-annotation-execution"></a>

**施工优先用目标宿主可写的天正原生标注、属性和控制点。** 先取现行保存稿中同角色、同等纸面表达的母样，读取目标原生根、测端／圆心／实值、实际使用的字位或尺寸线夹点及其联动。排版用已有整体对象的原生命令、属性或经验证的显示夹点，锁实测点、中心、量值和文字覆盖。需要新建或重新挂接时，以真实控制调用该宿主已证同角色的天正命令或原生母样克隆。接口仅能读取代理、导出显示子件或获取包围盒时，该条写入仍待实测；查到的图形只作核验参考。禁用从拆件、附线或换普通对象开始的试排。已确认的原有原生承托和径向杆随整体保留。普通 CAD 当前授权和已确认兼容回退限对应宿主、图种角色及真实对象；同一条已证天正写法可用时先用天正写法。

执行把准备写入的条目送入 `resolve_cad_method.py --annotation-request 输入.json` 或尺寸专项 `dimension_coverage.py 输入.json --request`。`native_execution_context` 每行给 `view/source/segment/role`、当前宿主和写模块的精确身份 `host`、真实控制来源 `source_evidence`、`intent`（`adjust_display` 或 `create_or_rebind`），已有对象另给 `target.handle/native_class`。`routes` 给已查明的 `id/host/native_class/entry/evidence/access`，可写标记为 `verified_write`，`operation` 为 `native_properties`、`native_grips`、`native_command` 或 `native_template_clone`。`template` 给同角色实际 `role/view/handle/native_class/paper_basis/evidence`。`controls` 逐项给真实原生字段或本宿主已辨夹点的 `name/role/evidence`，角色取 `display`、`style` 或 `measurement_control`。兼容路线还需 `compatibility.kind/task/evidence`，kind 为 `current_normal_cad_authorization` 或 `confirmed_native_fallback`，task 为 `[图位, 源, 字符串段号, 角色]`，必须与当次条目一致。

某条路线涉及 `Dimtmove`、`TextPosition` 或 `UsingDefaultTextPosition` 时，先从目标对象与准备写入的属性核其实际生效的字移模式，一并给 `text_motion.effective_dimtmove/evidence`。原母样确有该类正常引出、这次确实沿用现有引出时，才给 `template.leader_use=native_role` 和 `text_motion.preserving_existing_leader=true`。

从 `native_execution[].selected` 取被选的命令、控件和母样，从 `writable_tasks` 取具备写入条件的条目，按已说明的现行入口和本件实际目标值批量执行。已声明原生执行范围时，未知或不合格条目退出本批写入步骤，继续完成其余项。仅调用旧的角色清点仍返回 `tasks`，供备料和核漏。局部场景候选用 `native_execution.route/native_class/controls` 申明实际调用，`controls` 列本次拟写字段或夹点名称。`--local-layout-audit` 保留原场景的 `native_execution_context`，带回 `native_execution.route/native_class/evidence` 以及保存版真实字、箭和线，重读原生根、实际控制与量值。上述入口做写入法和纸面候选筛选，实际更改走已验证的工程后台接口，沿原保存、重开、正式图面和独审收口。

## 密区尺寸先试近排

**先判是谁的线，再判是否需要让。** 以保存版、源对象、有限段、标注根和实际视口建立归属。本件数字与本件引线的叠合允许，仍核数字能读、真锚和量值正确。其他标注或实物的线另计。原生归属未知时记待认，不因位置相近认作同件。保留已经确认的允许关系，例如 R 杆过连续尺寸字及路宽尺压普通路边；R 正文与别件正文的净距仍核。

锁用户手调的同版落位、真圆心和测端。先取本段及相邻尺寸带上的可用位置，同屏看相邻一组，比较能避免的三叉／交线、离本幅合格近带的距离除以实际纸面字高 H，以及引线长度除以 H。近处可读、只与本件引线叠合的候选优先。远处仅少一处普通交线不足以推翻合格近排。拥挤时按同物理控制用途和有效覆盖决定省标或转详图；有空间且有独立用途的有限弧，其 R 仍须单列。


实际任务在 `--annotation-request` 输入的 `local_dimension_scenes` 提供同图位候选。单幅复核运行 `python scripts/dimension_coverage.py 场景.json --local-layout-audit`。原生句柄、视口、场景完整性、候选实显部件和近带均从当次图面取；没有候选只挂该项，不按该项已出图销账。

## 红线内就近排尺与路宽横断

路宽用同视口同类天正自动生成的有效字高，跟其它尺寸统一。文字沿横断方向居中，字底留在量线上侧，禁止把文字中心放到量线上。先确认同角色母样与实际视口，再按[原生字高、夹点与居中字位](<references/grid-native.md#原生尺寸与字位>)执行，读回展开子件并量打印笔画。

尺寸线和数字优先在当前项目红线内就近排，侧别先取同址施工/竣工图或本次用户手调母样；仅在实际同显图面拥挤时局部外引。道路宽度在真实横断处跨两侧现役路缘，读数就地沿横断居中，保真实端点与方向。按本次同角色母样，数字可压道路边线、中线或普通细线，实际字形、箭头和邻注仍须可读；不因单纯穿细线把路宽字远推到草地。红线、净距和纸面尺度依本工程，不推广固定距离或色号。参见用户指定路宽母样（工程侧资料）。

## 核验

实际原生测量值、源端点、单位/角度符号、RXCLASS和夹点联动逐项核。按当前视口看外带连续、文字与弧线、R/角度成对关系及邻注；尺寸线允许的单点交叉不能全当失败，文字穿线/剪半仍须修。程序端点正确不代表原生显示值正确。

同类数据化批量，修改完成保存并在当前文档继续，大项核本次要求的实际图面；重开仅沿共用触发表按具体异常或明确任务触发；不要继承研发命令的默认不保存策略覆盖用户已授权的正式出图要求。新意见区分源资格、测量语义、排版公式和本图取舍，更新对应条款及已验证消费者；不能为一个特殊角落重造整图算法。

**连续尺寸、路宽和半径按同一原生尺寸层管理。** 默认不按图幅或视口克隆图层，连续尺、横断宽尺、R 共用本图认可的尺寸层。坐标和标高各沿本角色天正原生母样层，按有效颜色核实体、ByLayer/ByBlock 及打印映射；只读层名或 ACI 不足。只有明确的独立显隐需求才局部例外。共层后按真控制、图幅核同址重复及可读，不为某幅重做图元。

**路宽可压道路，宽尺正文仍须避开弧度与长度正文。** 横断宽尺保真实两侧测端，优先就地居中。允许压路边、中线和普通背景细线。先在同一有效净宽段试纵向近移，分别核宽尺与轴长、角字与相邻角线、坐标两行与自身竖杆、红线及 R 正文。以本视口实印字形证明互相可辨，单个 H 或两字符净距只验对应指标。 角尺断口按独立重开部件用 `cad.py dimension-repair 重开.json --tick-contact` 核两头斜划中心，缺证据待核。母样导入前后保护标准块身份，勿用缩小端划消缝。

**横断宽字查自身字侧，相邻标注查同幅实际笔画。** 认可母样要求宽字在自身尺寸线上方时，沿纸面实际读向取左法向 n，净距为 min((P−A)·n) 减半笔宽；核有限量线和按母样取得的净距范围。允许宽尺压道路普通线，实际 R 对 R、宽对角字/轴长、坐标对 R 仍按各自实显笔画的最短净距判；取同一版同一幅。相交即退，不能以另一组净距代替。

## 分幅后局部联排

先在现有排距试线上或线下，避免单段抬高整排。支路端划挤主路时仅该支路换侧，纸面同时查端划另一端和相邻文字。见 [平面联排](<references/plan-layout.md>)。

涉及旧图短直段或修改中线，先从[局部联排](<references/plan-layout.md>)用 plan-layout --scan 同读模型和图纸空间，按旋转视口核两测端、偏距、字中和跨幅唯一性。纸空间旧尺不能只挪测端继承原来的偏距。

广场贴路时在排尺寸前按[共边与连续外轮廓](<references/plan-layout.md>)检查真实路缘的完整覆盖、绘制顺序和道路承接标注。独立弧保留。真实端弧先接邻尺同侧，禁止按小角值删弧。
