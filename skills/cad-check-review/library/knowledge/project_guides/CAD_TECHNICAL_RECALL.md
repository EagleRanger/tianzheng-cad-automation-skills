# CAD 技术优先恢复

## 原生整套导入与过程稿保护（2026-11-08）

方法选择统一取 `config/cad_shared_contract_graph_v1.json#performance_policy`，普通召回、`-TechnicalFirst` 与 `-ProjectOnly` 均读取同一来源。用户已明确废弃整组旧内容且已另存过程稿时，优先用已验证的原生整体操作，不为保留废弃内容追加逐对象映射、测量、对齐、扫描或管理中转。过程稿只保护旧数据，不扩大删除授权；混有须保留或未知工程内容的局部清理，仍核相应对象与依赖。确切宿主/文档、范围、所需保存读回、实际成果和受影响保护项继续核实。

已实测例见样例水工地区 CAD 组件入口（工程侧资料）的“原生布局导入与清理”：过程稿 → `paper_patch` 清理指定旧图框/视口 → `Database.Purge` 清未引用定义 → `layout_import` 调原生 `-LAYOUT Template` 整套导入 → 本专业图名/文字/视口图层等整理 → 保存读回与图面检查。精确源路径、源布局和未占用目标布局名取本任务实际值；不复制样本句柄、数量、旧任务或整图授权。原生导入尚不替代专业内容整理。

证据入口为该项目 `execution_status.json#session_client_validation.layout_native_20261108`，本次只复用其隔离样本通过及 57 项离线检查，不宣称整套施工图通过。反例：自写纸空间克隆虽字段相符，曾出现黑屏/空显示，须核真实可见结果；通用 PU All 可清除零长度模型内容，不能代替只清未引用定义的已验证实现。效率比较取正确交付总耗时、返工与维护成本，不以少调几个接口或单项 PASS 代替验收。

## 2026-11-01 全套施工图的类型化调用

当前通用方法导航在`由接收工程提供的路径`：按对象/工序用`--module`或`--query`召回对应Skill和本库已验证实现/小节，`--workflow`看全套依赖。索引只存导航，来源仍是本库现有规则、实现和限定证据；不复制旧run业务状态，不重放固定job。用户新意见的原话/对象/参数先保留项目唯一MD，可复用原则回写对应Skill和本页关联的经验小节；规则进入实际规划、生成及原生后态自检后才算调用生效。


## 2026-10-26 两类复盘与执行清单入口

日常排布、字高/符号、填充/比例：[现有规则顶部A1—A7](<../CAD_ANNOTATION_AESTHETIC_USER_REQUIREMENTS.md>)。设计变更、版本与关联校核、单双对话实践比较：[专项工作流](<CAD_DESIGN_CHANGE_ASSOCIATED_REVIEW.md>)。每轮要求、执行与检查：[清单模板](<../templates/CAD_执行清单模板.md>)，当前实例取样例改造工程入口（工程侧资料）。

既有召回：`scripts/get_cad_iteration_context.ps1 -CommandFamily garden_annotation_review -TechnicalFirst -PassThru`。
专项候选：`scripts/get_cad_iteration_context.ps1 -CommandFamily design_change_review -Tags change_dependencies -TechnicalFirst -PassThru`。显式标签进入诊断召回，记录尚为observed_partial/recheck_before_reuse，不冒充已验证生产配方；知识查询分类不新增执行route、CAD授权或审批。

## 2026-10-26 样例改造工程批注对应召回入口

后续相同对象先调用现有经验及反例，再核当前文件；不可直接重放历史job。当前案例最终状态仅取 `runs/20261025_sample_renovation_revision11/CURRENT_TASK.md` 末节。

- 尺寸近带与执行顺序：`USER_REFERENCE_ANNOTATION_SCALE_OFFSET_CONTRACT.md` 的“实际H与最近默认带”；真实测量方向→实际H→现有公式→长度/角度→R→坐标/索引。
- 标注避让、真实落点、坐标分幅、植物串线与道路误填：`CAD_ANNOTATION_AESTHETIC_USER_REQUIREMENTS.md` 的“样例改造工程集中复核”分工序表。每项按当前图实际构件核验，旧PASS不抵消新截图反例。
- 多落点索引完整性、原生图名整组、空引线识别、保存后差异：`TIANZHENG_NATIVE_ANNOTATION_ADJUSTMENT_AND_COLLISION.md` 的“完整拓扑与独立重开”。
- A2布局/A3缩印、实际视口、最小字观感和长索引后的图名净距：`CAD_ANNOTATION_VIEWPORT_SCALE_CONTRACT_V1.md` 的2026-10-26补充。
- 填充先确认实际绿地而非红线全内，必要边线隔离复制→高程清零和闭合→按原样式填充→逆位移→两专业同步核对；底图按原坐标与有效颜色对齐，中心线线型统一与几何保护分验。


2026-10-14 用户纠正：先读已总结的技术细节和适用范围、已证伪的尝试及原因；不默认回放试错流程。此页是检索导航，不是第二份执行权威。原生任务 ID、当前版本与许可仍从登记/合同实读。

## 样例园区乙项目结项经验：按任务对象调用（2026-10-21）

本节是现有操作经验的导航与执行顺序，不新造公式或执行入口。用户本轮认可成果并要求归纳；技术证据、用户要求、适用参数分别保留。已验收内容冻结，只有同类问题受影响对象进入下一次修复。

| 下次遇到的任务 | 先调用的现有知识 | 本次消除的主要误判 |
|---|---|---|
| 灌木、草本、地被引出 | `TIANZHENG_NATIVE_ANNOTATION_ADJUSTMENT_AND_COLLISION.md` 的 green41 节；审美要求 N16—N18、§7.14—7.16；经验卡005 | 先认当前有效填充，再用天正原生整体控制；文字能放附近完整空地/GRASS/等高线背景则外置，不能为“空白”拉远或穿园建；确无空间可内标90°，外引折角90°/135°；锚点取有效内部核心。 |
| 跨视口、补丁合并和显示 | 同上“排布约束及验收”和审美要求 N17/N18 | 按真实视口裁剪检查整组，不只检查文字框；交叠窄区能完整放下可共享。灌草可见面积不足总有效面积1/4不专门补注；补丁仅并邻近同种有效面积，不累加重复分幅面积；乔木规则独立。 |
| 园路、广场尺寸与R | 原生操作 garden42 节、审美要求“园建最新纠正”、当前尺寸/半径合同 | 先判中线/边线与材料，补齐外圈及内圈主轮廓，再叠加R和其他标注。宽度取局部中线法向；偏距比较距道路边线净距。一般调标注线让字联动，先恢复原生合理姿态再验碰撞；不用粗Extents把正常在线R判为相撞。 |
| 坐标、铺装/台阶/道路索引 | 原生操作 garden42 节 | 定位点有工程意义；移点后同时核真实坐标值。铺装源点取可见内部核心，不能整体质心落空后吸边；台阶索引锁踏步，级数文字跟箭头留在台阶。正文、图号按当前图保留。 |
| 节点范围与总图分幅索引 | 原生操作“总图双圈索引”与“儿童活动区”节 | 节点详图承接完整才简化父图为范围框+索引。总图每框一条引线+两圈末三位图号、不写图名；不与节点详图混用。指向号读最新手改稿，不照抄历史227/228。 |
| 手改后交付、打印、目录 | 下方“打印与目录收口”；`runs/20261021_pdf43/sources.json`、`human_changes.json`、`pdf_audit.json` | 最新手改稿优先；保存磁盘、当前RAM、打印快照分开核实，不把旧正式文件或对象数当恢复目标。 |

**统一判断顺序：** 当前用户有效对象与用途 → 真实源几何/坐标系/单位/视口 → 原生类型及控制拓扑 → 主轮廓尺寸完整性 → R配对 → 索引/坐标/文字整组近距离排布 → 全部相关视口完整性 → 保存独立读回与图面核验。已完成且不受本次修改影响的环节复用，不机械重跑全部步骤。

**碰撞分层：** 草地、等高线、普通地形是可压背景；建筑实体占用区、有效园建内容、其他文字/箭头是实际避让对象。一般尺寸线必要少量清楚交叉可接受；本套索引引线要求不交叉重叠。按原生文字、箭头、引线分别精查，粗包围框仅筛候选。背景可压不改变定位语义：湖底标高符号必须确实在湖底，不能放在坡面等高线带。

**适用范围：** 本套1:200的灌草补注1/4、范围线比例3、陆地等高线比例1、纸面字高及模型35°均属于本项目条件；不是下一张图的固定数值。GRASS保留、稠密灌木填充在种植总平面/乔木视口隐藏，不能全局删除。夹点编号、单/多分支拓扑、角度制、X/Y轴序及双圈移动步长只在已验证模板/宿主内复用。

### 打印与目录收口

1. 打印基线取实际用户已保存稿；记录路径、哈希、Saved/DBMOD及未保存边界。允许的打印副本隔离，原图不被打印状态回写；不为清除DBMOD而保存或丢弃用户工作。
2. 本机 AutoCAD 2021 + T20 V10 已观察：在园建活动文档下直接绘制另一绿化侧数据库，页数、视口参数和输出回执均可正常，但画面串用缓存。源几何正确不证明出图正确；失效范围是该跨文档侧数据库路径，不泛化为全部只读数据库不可用。
3. 修复实测：经明确授权载入精确绿化只读副本并立即恢复原前台，随后使用实际活动文档数据库原生打印。先试总图/分幅及特征区域，确认与目标文档对应，再批量。复用 `runs/20261021_pdf43/Pdf44.cs` 的方法，重新绑定当前路径/任务；禁止直接重放其固定job、旧PID/句柄。未来前台权限仍取当轮授权。
4. 本次A3横向按真实图框窗口，黑白，ACI251淡显50%、253淡显30%，其他100%。专用CTB不覆盖旧样式。读回CTB，核PDF纸张/页序/灰度/图框与内容，所有图面检查后交付；首张通过不等于整套通过。
5. 图纸目录从实际图签抽取序号、图名、完整图号，与最终PDF逐页对应。分幅索引的末三位简称不用于目录；比例“-”不能并进图名。本次园建28、绿化27是核对结果，不作为生成张数。
6. 需要复制粘贴时交付真正可编辑XLS：园建/绿化分表，三列独立且不合并，序号为数值、图号为文本。按源目录全55行逐格读回；本次文件经OLE/BIFF格式及xlrd读取验证，不能把CSV/HTML改扩展名冒充XLS。作者与转换器位于 `runs/20261021_pdf43/catalog_excel/`，只作方法参考。

**证据与失效条件：** green41 的 delivery/reopen/protected；garden42 的 final/doubleindex 验收；pdf43 的 human_changes、sources、pdf_audit、final_source_state；目录的数据源为 catalog_final.json。宿主/模板/拓扑/单位/视口/当前手改变化须重核受影响部分。静态卡片可被召回，只证明入口可达；后续新窗口实际读取、执行并验收仍要各自留证，不宣称全局算法已自动升级。

## 一份事实只有一个归属

| 范围 | 默认继承 | 不应带入 |
|---|---|---|
| 总控 | 跨命令目标、共享接口、成熟度、整体风险、下一交接责任 | 各研究逐次工具输出与全部实验过程 |
| 尺寸 | 类型分派、角度语义、统一外侧带、异常坍缩救援、文字锚点公式和相应反例 | 半径私有算法、所有开关窗试错 |
| 半径 | 当前源弧/圆心/半径、配对尺寸文字边缘净距、垂线拾取及原生联动 | 尺寸夹点编号的机械套用 |
| 分幅排版 | 接受底稿、原WCS/模型单位、真实视口比例、图框图名/指北针及当前计划 | 每个旧分幅候选的完整发布细节 |
| 接口 | 精确owner、已证生命周期、类/属性/夹点读链、命令协议、通信阶段及失败边界 | 标注审美私有试错和全部UI遍历树 |
| 执行 | 当次不可变READY、对象、动作、验收、期限、恢复与回传 | 完整研发聊天、旧run待办 |

归属与路径唯一取 `config/cad_native_task_registry.json`、`config/cad_command_research_routing_v1.json`；不根据标题猜测。不同项目只传有适用条件的共性技术经验，不传CAD对象、参数或执行权限。

## 读取顺序

研究执行索引的 `context_read_partition.technical_first.research_entry`。先读适用的已验证细节，再读相关反例；缺具体公式/接口/版本时沿 source_pointer 补读，不以短摘要替代原生语义或证据。没有适用技术卡明确记缺口，不能用附近的成功记录填充。

总控读PROJECT_LOOP的权威、职责、原生语义、验收与导航章节；单次profile准入段仅在匹配该route和阶段时读。执行读唯一当次READY，不回放来源研发过程。旧回执不是新包结果，旧PID不是重启后的owner。

## 已提炼技术与不可越过的反例

- 尺寸：ARC为原生夹角度数，LINE为长度。成熟外侧共同带不重造；异常坍缩、文字不随动只修运行时识别的异常子集。径向标量不能被切向XY差误判失败。入口：`config/annotation_quantized_layout_formula_v5.json`、`config/annotation_special_text_peer_normal_formula_v2.json`、`config/cad_batch_polyline_dimension_skill_v1.json`，先核对当前组件资格。`cad_iteration_pattern_registry.json`记录统一带及原生typed dispatch的适用成功样本；样本数/handle/偏距不是通用业务常数。
- 半径：由配对尺寸数字边缘净距确定局部垂线，与同一原弧交点作为拾取点；后续沿该垂线伸缩/换侧，文字随线联动。不能把切向平移冒充同一方案；确需另取点时走已授权失败对象重生成。按 `knowledge/contracts/cad_annotation_aesthetic_v1.json` 及半径当前检查点继承，不套尺寸grip语义。
- 比例：`Lp=Lm*C`，`C=U/N`，`H=h/C`；U须有物理单位证据，不能单凭INSUNITS猜。C取实际覆盖目标的视口，不取全图高频值。入口：`knowledge/contracts/cad_annotation_viewport_scale_v1.json`。
- 原生接口：命令输入点、实体grip、文字定位点并非同一概念。运行时发现类型/夹点拓扑和语义，不能要求所有原生尺寸一律五夹点。共用技术目录：`reports/cad_tianzheng_shared_capability_matrix_20260905.md`；协议：`knowledge/TIANZHENG_T20V10_COMMAND_PROTOCOLS.md`。原生文字统一 `CAD-NATIVE-TEXT-READBACK-V1`，不得用盖字修正“角度变弧长”。
- 通信：发布、SendCommand进入/返回、CAD ACK/COMPLETE、模块注册、真实业务报告和独立验收分别结算。只有ACK不能证明业务执行；超时后杀掉自有助手不能证明外部CAD无持续活动或资源风险。未知发送不原样重发，也不把只读/短耗时自动当无整机风险。
- 图审：REGEN后判断曲线；黑图、旧图、像素碰撞提示不推翻已证业务，也不构成视觉通过。对象/语义/审美/持久化分项验收；普通开发一次，最终稳定性才连续三次。

## 经验提炼与历史冷藏

沿既有 `cad_iteration_pattern_registry.json` 和 `cad_iteration_learning_policy.json` 更新一条经验，不另建逐run记忆库。最小卡片：适用对象/版本、技术公式或调用约定、直接证据、已证结果、反例与失效条件、下一次如何调用。失败先区分已证伪、原因未知、已替代；不把一个失败泛化为整类接口禁止。

完整聊天、截图、raw日志和不可变回执保留原处，仅存精确路径/必要哈希。重复进度、交接往返、等待播报不进入技术卡；不为提速删除未解风险或当前用户纠正。不全量扫描/复制超大原生日志，不把图片/base64或完整工具输出搬进恢复材料。

本轮只精简默认读取集合，不改CAD算法/窗口/READY，也未物理压缩原生聊天。原生对话的内存改善与死机原因仍需独立验证；不能把文本缩短当作整机故障已修复。


### 2026-10-26 样例改造工程 leaders15：逐项语义、跨空间引线与专业图号
召回“线位说明/设计范围对应错误/纸空间引线交叉/生态专业图号”时，先读CAD_ANNOTATION_AESTHETIC_USER_REQUIREMENTS.md同名节及TIANZHENG_NATIVE_ANNOTATION_ADJUSTMENT_AND_COLLISION.md同名实测节。关键顺序：真实构件与文字逐项映射→模型/纸空间统一到每幅打印平面避让→图签及通知单完整图号同步→保存独立重开→最终PDF核验。消费者与反例在runs/20261026_sample_renovation_leaders15/runtime/audit15.py、verify15.py；本例证据不替代新图验收，不机械套用句柄/偏移。


### 2026-10-26 plant16：紧凑排布、断面统一和项目内交付
召回“表格过松/植物横引线太长/桩号悬空/绿化断面统一/厂区粗灰虚线/同名DWG误绑定/成果不要放桌面”时，读CAD_ANNOTATION_AESTHETIC_USER_REQUIREMENTS.md与TIANZHENG_NATIVE_ANNOTATION_ADJUSTMENT_AND_COLLISION.md的同名节。实际入口仍为runs/20261025_sample_renovation_revision11/CURRENT_TASK.md末尾plant16，证据在runs/20261026_sample_renovation_plant16/reports/final_delivery.json。真实字形决定紧凑留白、断面端点连真实中心线、块内复合虚线按几何配对、文档激活/关闭按完整路径。尺寸默认公式不被本例断面3H替换。当前成果已移到H盘项目“平面调整/变更”，桌面路径仅为历史；不恢复已取消的14页汇总册。


### 2026-10-26 leader17：引线须脱离轮廓走向，符号按组成清理
召回“斜引线贴道路/贴轮廓/垂直引出/底图三角形没删净/改引线后擦标高字”时，先读CAD_ANNOTATION_AESTHETIC_USER_REQUIREMENTS.md与TIANZHENG_NATIVE_ANNOTATION_ADJUSTMENT_AND_COLLISION.md同名节。顺序为真实落点→附近空位及纸面竖直候选→全部可见文字/符号避让→贴轮廓歧义复看→保存重开及打印。边界仍斜不强迫引线跟斜，合规折角不代替图面清晰；HATCH＋轮廓三角按组成清理。当前工程与交付仍从runs/20261025_sample_renovation_revision11/CURRENT_TASK.md末尾leader17继续，不新建状态入口或重放旧命令。


### 2026-10-26 blueprint18：索引原图来源、纸面符号和剖切到位

召回“详蓝图/标准图索引不一致/引出点没有同步变大/A2缩A3/剖切线没切到虚线/底图253-40与网格251-60”时，读CAD_ANNOTATION_AESTHETIC_USER_REQUIREMENTS.md和TIANZHENG_NATIVE_ANNOTATION_ADJUSTMENT_AND_COLLISION.md本节。来源优先按本次用户确认的标准DWG及配套详图DWG；同倍原生属性不代表同纸面直径，四处剖切终点须真实求交。入口仍为runs/20261025_sample_renovation_revision11/CURRENT_TASK.md末尾blueprint18，成果与证据为runs/20261026_sample_renovation_blueprint18/reports/final_delivery.json。用户要求只改已发现数字时收敛修改，不能用过度扩大复审替代迅速修正；不重放已完成jobs。


## 2026-10-26 coord19：坐标十字遗漏、全套页码与水工例外

召回“坐标圆点改十字/只放大未换形状/原生坐标Style/园建共8页/拦水坝不要蓝图”时，读原生标注及审美经验的coord19节。blueprint18未做形状切换的结论已纠正：本机实际TDbSymbCoord GetStyle/SetStyle读回3并核垂直线几何，不能混用COM文字形式Style=XY。各项用户要求独立验收，不能只测脚本已改字段；保留原g0、坐标值和非符号几何。本例75处已切换并放大，全套8页页码与7处水工文字已改。当前入口仍为runs/20261025_sample_renovation_revision11/CURRENT_TASK.md末尾coord19，最终证据为runs/20261026_sample_renovation_coord19/reports/final_delivery.json。不重放历史修改任务。
