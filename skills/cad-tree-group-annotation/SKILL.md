---
name: cad-tree-group-annotation
description: 创建、修改和核对CAD乔木树组的名称数量、完整成员串线和自由引出，处理图例中心拾取、头尾连接、分组与邻注避让。用于乔木组标注，不用于灌草面积引出或一般尺寸。
---

实际CAD执行及施工图绘制/校审共用[执行优化 V3](<../cad-check-review/references/construction-drawing-workflow.md#lean-cad-execution-v3>)；首次接入或版本变化读该节，未变直接复用，项目只留差异。

实际新增或改绘CAD对象时，先调用[共用标准画法](<../cad-check-review/references/drafting-standard.md>)，复用用户既有施工图的道路、铺装、图层及专业样式；本项目已选且条件未变的样本直接沿用。只读检查、纯代码开发不因此启动绘图。

# CAD乔木组串线与标注

<!-- VIEWPORT-TEXT-20261216 -->
**视口所有标注**按纸面 4.0 mm 布置，紧凑时最低 3.5 mm。普通正文低于下限时重排。天正原生索引以 Height 3.5 为基准，圈内文字由天正自动适配，保留整圈和比例，不按小字放大。生成和返修均按真实视口和出图倍率换算，含底图及叠在图窗的纸空间引出。保存重开后用 [cad.py viewport-text](<../cad-tianzheng-automation/references/river-viewport.md>) 逐窗查显示子件，偏小或未核不通过全图字高。


### 乔木以树心邻近关系分组

- **按实际种植组团定成员，再排字。** 同节点、同种同规格的近邻直接串注。树心和当地株距决定近邻，计数线保持简单并避开别组树心、串线。道路、广场、草地分区、视口和底图显隐都不参与成员划分，无需路网资料。文字、横托与引线的图面避让在合组以后做。保留真实种植点和总株数，原标注组数可以改变。用 `cad.py planting groups` 读树表试分，用 `cad.py planting-layout` 写入副本并复验。


## 既有种植图整批重标

同版已有乔木树组、计数线和单支双行地被，需联动重排时优先走 `cad.py planting-layout 实物关联.json --out 新目录`。本机用已构建的原生模块，输出独立副本与重开实印。不得手填候选点或为个别对象指定避让方向。先读[全组输入及印后检查](<../cad-tianzheng-automation/references/planting-layout.md>)。仅改既有标注，新增分组、合组与缺失标注另走对应专项。


查旧图计数线与地被引线冲突，先按[交叉两端与调整选项](<../cad-tianzheng-automation/references/existing-repair.md#乔木串线与地被引线交叉>)核 `project-audit --execution` 的 `--planting-context`，只在对应地被上比选。正文落区与引线过路分开判断。

混合种植或正式种植平面批量落图，从[写前与同版复核](<../tianzheng-planting-annotation/references/planting-batch.md>)进入；本专项继续提供原生算法。

先读当前项目唯一要求，再按[六类标注共同判据](<../cad-check-review/references/annotation-control.md#annotation-common>)执行本批控制链。样式取本项目正式合格对象；TDbText、普通文字或其他类型是否可用，依项目实际标准，不能把乔木组一律改成灌草TDbSymbMultiLeader。


绿化标注选位、写前和保存后逐幅核查均用[文字优先草坪或空地，引线与承托可跨园路和铺装](<../cad-check-review/references/joint-annotation-layout.md#绿化引出文字优先落草坪和空地>)。

## 当前适用规则

原有三点引线、承托、文字整体调整，按[固定返修入口](<../cad-tianzheng-automation/references/existing-repair.md>)使用 `cad.py repair-existing`，绑定全组当前读回与真实障碍。新建和重新分组继续用原组注入口。

先用 `cad.py planting groups 输入.json` 从全体实测树心查漏。给出同版 `tree_inventory_basis`、`tree_inventory`（id、species、spec、center，可附同显 views）和 `physical_fragments`（id、member_ids，单株也列）。首次不传 `continuous_bands`，看 `adjacency` 的邻对、未列组、阻隔及跨幅。按本图的连续间距和实际通道判断，旧草区、分幅、株数及固定距离均不能直接拆组。近处隔路时再找同侧邻株。

道路等禁穿线传 `road_barriers`（h、path）。`planting_context` 含 barrier_basis、areas（id、kind、surface、holes），kind 取 planting、pit、excluded 或附 basis 的 corridor。分清独立树池与同排通道，缺证据只提示。review_span 是本项目观察距离，可另给 other_tree_clearance。要核树冠邻字，绑定同版 display_basis、crown_bounds（树号到四边界）和 displayed_text（id、text、bounds、views）。外框相交仅定位，回看相同图号实印。

核实后填 `continuous_bands`，每带给 fragments、basis、max_span、surface、holes 和 barriers。保留可用原串线，必要时在本带内重排，禁跨实边、穿组。已有串线且可沿用原引出的局部改组，可用 `cad.py planting regroup 输入.json` 产出 native_job、guard_job，需绑定 write_context 中的独立块变换、当前实物、母样、可修改根及视口证据。单株新建串线走项目已核的新建入口。按 `planting write` 复核实际载荷，独立重开核树心、引出、数量和相邻幅印件。局部写前通过不代表全树带已无漏项。

- 一组真实成员、一套名称数量、一条完整串线；跨视口自然显示不重复计组。 `quantity`是独立源注或项目已核批准的期望数量，不能用待检`len(members)`反算后再证明数量一致；数量来源/冲突沿项目记录保存。原数量/身份与实际成员矛盾时，只挂该组，不能增删树去凑数。顶点数不是株数，末点重复也不是多一株。
- 旧注归属沿实际拓扑追溯：文字/引线可能先接中间连接线，再接树组串线。保留这条来源链及真实端点证据；不能因中间线位于置石层、0层或不是LEADER就排除，也不能把附近所有相交线当成同一组。近邻只能提示候选；有间隙或多义连接时结合本图精度、原图显示和独立源注核对，不套固定跨工程容差。原来源串线的归属与新标注的中心/头尾要求分别判断；不得复制不合格的旧连接形式。
- 串线对应树图例的**真实中心**。优先使用已核实的符号基点、变换后的原生圆冠中心等，处理嵌套块/转角/缩放；世界包围框中点、圆冠内任意点不等于中心。未知中心来源先挂局部，不能写个`center_verified=true`冒充实测。 同一块定义的符号中心核过后可按定义指纹缓存，每株只应用当前已核世界变换；不为每次排版重新展开或另开CAD取同一中心。
- 自由引线从完整组串线首端或末端实际连接引出；首末仍是本组真实端株中心。不从中段顶点/线段拉出，不加无用途尾巴或绕行伪造组端。单株指自身中心。实测旧引线仅作归属/位置参考，若与当前头尾/中心规则冲突，按当前规则重排。
- 内容及成员已核时优先只移动文字/自由外引。需修组线，只修当前错误中心与无用途绕行，不移动植物本体；不要用偏离中心的冠内搜索躲其他注。项目明确固定高程文字和测点时，将它们作为固定对象；若当前授权是调整坐标显示来避让，则只调整坐标的允许显示夹点，不把高程文字加入可移动邻注。
- 按实际视口从两端找就近合格直引。直引不成时用钝角转入竖腿再接水平承托，或沿本图有依据的单折母样。每折用从折点发出的两条射线量内角，串线末段接自由引线首段处也单独量，任何小于90°的尖折退回换端或换形。组内连接保真实树心并独立核自交、互交、穿字和重要工程。普通草坪、普通细地形按实际图面选位。
- 原生文字沿已定字高、字体、颜色与样式；要求白色串线时核实际ByLayer/对象色及视口显示。不能靠隐藏不合格对象、文字遮罩或截掉邻幅掩盖问题。

**先从全体真实树心反查，再验组端接头。** 固定本次来源的实物全集，按唯一树心ID与各标注的成员取差，找漏组、重复、串线和正文缺失；同一实物跨幅只计一次。自由引线从串树线末端起，内角用该点向相邻树心及向引线首折点的两条出射向量计算。自由引线自身折角另验，组内串树线随真实树心自然转折。本批已保护的原生高程按其原ID、值及位置保留。 全体树心找漏组。核实连续后可用 planting regroup 生成局部参数。每次改折点、正文或托线都走 planting write，组端及每折至少90°。重开全组与地被同显联查。 入口为 `cad.py planting groups 全树心.json`，另存后用 `cad.py planting turns 全组.json --dwg 保存副本.dwg`。 仅隔一条园路的相邻同种同规格树可合注，计数线可跨路。文字与横托遇路边先比较另一侧。

## 可执行前置检查

新建、改组、换端、移字、挪承托和局部避让都以最后一次实际几何复算。连续重复点只去零长段。每个有效折角和串线端部内角均不得小于 90°，检查横托与文字的同向关系。联排后重新核同显邻注。全组读回用 `cad.py planting turns 全组.json --dwg 保存稿.dwg`，独立盘点树心、全部注名、成员、串线、实际引线、派生字形与同显范围，保留缺证项。冠幅外包只定位，原生轮廓和实印判碰墨。局部写入的合格对象不能替全组签结。

`scripts/preflight_tree_groups.py`用标准库检查树组的中心顶点、成员唯一性、首尾相接、两点直引或三至四点外引，以及组端接头内角。只需把现有机器计划或原生导出适配成`tree_groups`记录；保持在现有job/证据里。

每批提供本图`geometry_tolerance`、`angle_tolerance_degrees`和`allowed_elbow_degrees`，数值来自本次坐标单位、读回精度与标准，脚本不设跨工程米制容差。每组提供：

```json
{"id":"source-group-id","quantity":2,
 "members":[{"id":"tree-a","center":[0,0],"center_basis":"validated_block_basepoint"},
            {"id":"tree-b","center":[4,0],"center_basis":"transformed_native_crown_center"}],
 "chain":[[0,0],[4,0]],"external":[[4,0],[4,3],[7,3]]}
```

`center_basis`只允许有原生证明的`native_symbol_center`、`validated_block_basepoint`、`transformed_native_crown_center`；原生中心证明保存在现有快照。组内所有顶点应对应真实成员，禁止偏心/额外尾巴。折点角度依本图 `allowed_elbow_degrees`，组端接头只核最小内角。不同拓扑或数量未定的组用`status: hold`及具体原因。

规划器直接调用`audit_group`或`audit_batch`；原生生成前用最终目标再检，原生落图后从**实际导出**再检。同批`ready_ids`继续执行，`hold_ids/failed_ids`留本组修，不把一组未知锁住全专业。几何预检不核来源连接链/成员归属，也不检查字形、主要工程、全视口和真实树种，不能作为语义或完整图面通过。

## 物理组团与同幅种植联排的实际入口

用原 `scripts/preflight_tree_groups.py --prepare-regroup plan.json`。源表 `source_groups` 每条给出组 ID、树种、完整成员 ID 和归属依据；`tree_inventory` 提供当前每株身份、树种和实证中心。同一草地及同一树种是筛查条件，尚无边界或归属依据时保留待判。先核物理组，再传每组需要表达的视口和候选布局，候选仅改变串线走向和文字引出。总株数来自独立成员表；跨幅的同一组沿同一身份引用。新建与返修均可用，本模块不推定跨项目的距离阈值或每组株数上限。

整批覆盖用 `tree_inventory_basis` 定位独立原图树心清单、底图版本及全图或当批有效范围。先由有效乔木实物枚举，每株用图内稳定 ID，同一株显示在邻幅时仍用原 ID。报告按这份分母核尚未归物理组、原生组无对应成员、重复归组以及实显名称株数或串线缺项。旧结果只有组内成员或 `eligible_member_ids` 时，局部合格项可继续，整批覆盖记 `UNVERIFIED`。对不全或不清的图位补原生读回。

`required_views` 按组列本批需表达的视口；`planting_views` 每幅绑定当前图面的 `inventory_basis`、`inventory_families`（tree、groundcover）、完整 `expected_labels`、纸面净距及实际可见 `labels`。每个标签带稳定 ID 和族，显示部件 `parts` 用纸面 text 多边形（标明 name/quantity/area、实显正文）、chain 和 leader 点列及相同单位的线宽。多文字子件按所属显示行整理。树组在相邻图幅可分段显示；仅展示延续串线的一幅由该幅 `continuations[group_id]` 指向同组实际有完整注记的视口，按原图种核承接。缺树名株数、草名面积、该幅的线或清单时挂该幅；碰撞输出双方 ID 及具体文字/线。粗包络只作筛查，精确图形与同版纸面仍由校审核定。

`candidates[group_id]` 沿已确认的就近侧别/次序提供 chain、external、label_text、text_insert、text_rotation 和各需表达视口的 displays。返回的 `guard_input`、`guard_result` 直接放原作业，逐组消费 ready_ids。可复用树组生成入口对 regroup 作业在启动宿主前调用 `--writer-job`，复核实际将写的成员、株数、中心、路径、引出和文字位置，并绑定输入 DWG 指纹。旧作业的纯几何结果仅在原范围解释。保存后同一工具以原 guard_input、`--saved-export 实际导出.json --saved-dwg 保存稿.dwg` 再核；导出绑定 drawing_sha256、basis=saved_native_export、原生 tree_groups 与各幅实显 planting_views。策划目标和示意框不得当保存后读回。

同版重开独立重读 `tree_inventory`、`tree_inventory_basis` 和实际组，复核树心原位、实际标签和串线。需保护高程等已有注记，在该幅 `fixed_annotation_parts` 提供实际纸面部件和 ID，`protected_annotations` 提供对应原生 ID、`text` 和世界 `anchor`；保存后按相同 ID 对读原生值、锚点和纸面避让。

逐幅传入 `placement_surfaces={basis,areas}`，basis 定位本版园路、铺装和可用地面的读取依据；areas 各含 id、role（road/paving/lawn/open）、rings（纸面外环及扣除的岛孔）。道路按实际两边围合，不用中心线或外包矩形代替。无道路时由本幅实际盘点确认后传空集合。可用 `preflight_tree_groups.py --audit-views 实显导出.json` 单独核乔木与地被；返回命中的视口、标签、部件及源面 ID。

当前任务含“识图校审规划位置”“挪开后又撞邻注”时，沿[校审联合选位](<../cad-check-review/references/joint-annotation-layout.md#在识图校审中给出可执行的目标位置>)调用 `scripts/review_planting_layout.py scene.json --drawing 保存稿.dwg`。可加 `--preview 视口 新文件.png` 看原图上的目标文字边界和引线。输入在原场景上添加同版 SHA、每幅 paper_clip / fixed_annotation_parts / image_basis、各目标 native_space / native_text_origin / native_leader / native_to_paper / reference_view / paper_aims。参考幅可用 image_aims 的 pixel 和经已知控制点验证的 pixel_to_paper；核验点取原截图原始像素。视口变换按 [a,b,c,d,tx,ty]，输出 x′=ax+by+tx、y′=cx+dy+ty。图外隐藏文字的局部残片不能作整行包络；涉及多个可见视口必须全部带入。跨侧候选只在已知对齐联动时给 flip_basis；实际其它专业标注作固定障碍。现有 prepare_regroup 多组候选同样按影响范围联合求解。

已确认自由引线有很短的垂直腿且本图允许直引时，在该目标传本图核定的 `straight_tree_max_leg_paper`。脚本会从原树组头尾端评估一条水平直引，保留成员串线，检查每一责任幅的邻注、裁边和园路铺装占字。可行时返回 `rewrite_straight_tree_polyline`，写入须使用已核原生折线入口并读回两端；一般三点折线调整继续用原入口。样例园建工程 E012C 纸面 0.40mm 短折的候选已由原生副本验证；尺寸上限按当前图位使用，本例数值留作该回归样本。

## 来源与实际核验

定向读`由接收工程提供的路径`的“正式种植整组串线”和N07/N15/N18/N19。来源成员映射、原生世界变换、当前可见集合与数量分开核；原生文字+串线完整可编辑，不能只凭同组或bbox归属通过。

批次结束核所有实际修改的组、被联动邻注、目标层全局/视口显示及跨幅；当前对象真图面看中心、头尾、方向和就近程度。检查与重开的频率沿[共用触发表](<../cad-check-review/references/annotation-control.md#检查按触发条件执行不按每次微调重复>)，常规复用已验原生区域截图，不为每组全图导出、固定多幅PDF或独立重开。用户反例先纳入此类型检查再回查同类，完整大项再统一项目验收。后续意见按共用控制链回写本小节，保留项目原话和覆盖关系。

**种植先核可编辑平面，再从确认版计量。** 按源设计与用户圈定区域选允许的树种和图例，核实可编辑树点、疏密与草坪围合；局部补植按要求的品种和实际连贯地形修自然组团边界。确认平面后同步种植分图、种植总索引及苗木表，排除旧株数和旧图例。交付按此次约定，明确只交 DWG 时以保存重开为准，不为交付另出整批 PDF。

**种植承托与设计范围线同幅复核。** 已定范围线和 PA 水平承托按实际有限显示段进入原联合排布及保存回读。[范围线接口](<../cad-check-review/references/revision-sheet-checks.md>)。
