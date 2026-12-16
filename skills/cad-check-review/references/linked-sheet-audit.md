# 按构件和图册重排核对

用 `python scripts/cad.py project-audit --relations 本批输入.json --out 新目录/比对.json`。同版同参数重复调用读回已验文件。命令输出短回执，详细记录与既有对象库同结构的 SQLite 留在本地。按本步图号或句柄查详情。只读比对不代替写图、实印与独审。

1. 先从已确认的图纸目录生成每页 code、title、page、layout 和 source_kind。标准图为 standard，其他主图为 main。通过图名选用图种和应有要素。图号尾数不决定图种。用纸空间标题栏文字、原生图名、命名打印窗及实印分别反查。双布局同窗坐标按布局分开。保留已批准的局部省标及图例分工。
2. 附 dwg、scan、survey 三个绝对路径及同名 _sha256，另给 project_id、model_units 和 sheets。scan 由原执行提取纸空间 rows、视口 camera 与 frozen、图层和命名 plots。survey 取模型 rows、锁定视口 vw、errors。原生快照没有内置版本时用隔离重开同字节证据给 survey_dwg_sha256。遇 eCannotExplodeEntity 查天正模块与原生读取，缺对象不给通过。此入口支持米制平面、正投影矩形视口和带扭角分幅。非活动布局 On=false 对照实印，禁只按该字段删除范围。图元包围只筛候选。
3. 分幅索引页 coverage 给同图序列 codes、覆盖框 layer、已据纸面精度选用的 tolerance_mm 和 ordinal_labels。用子视口实际四角反投总图。正文比例、实体图框与原生索引分别比。断面查剖切端符号、剖切号、断面图名、真实断面构件和原生标注。双圈索引需读第二圈或对照实印。standards 给独立 dwg、sha256、scan、scan_sha256、layout。detail_numbers 从标准图真实小号读，不由现有索引反填。
4. planting 给同版块与表的原生读回 path、sha、tree_layers、由项目确认的 species 块名表、land_layers 图层下的纹样映射、groups 非重叠节点归属和 tables 的列序。此适配器的苗表第七列起为节点量或单区总量，其他表头先适配。按插入点和真实名称统计，表题、图例、树种和地被图案各自核。图案重名按图层和已验角色消歧。matched_hatches 仅列同用途、已要求同节距的 reference 和 members，读取实际线定义 offset 与线向法向点积。换比例字段后复测，仍未刷新时按母样重置图案定义，保护原闭环、岛孔和关联。
5. 现有铺装关系放到 boundary_bindings，按[路缘与铺装](<approved-plan-tracing.md#先道路三条线与广场实边再填充>)给 links 与 max_change_m。旧、新两侧范围都查，汇总直接变动、同址显示和关联图位。表里没绑定的对象不能当作未受影响。改动后原生重开，按正式图位验相切、闭环、实际图纹和印迹。对象关系给候选，改动留给原执行。
6. 原图号和实印通过才允许复用旧页。只替换受影响页。未核和未覆盖的字段单列，最后在原任务取独立回执。

## 同图种与改版

同一图种各分幅共用模型标注，视口只裁图面。按图种设一次图层显隐，禁止按单幅冻结、隐藏、复制或另建专层控制尺寸、半径、坐标、标高、索引、种植等模型注记。搭接区允许自然截断，至少一幅完整。需要调整时改共用标注或分幅位置。保留纸空间图签、导航和不同图种的职责。

先从启用的模型母集投各窗，再对实际冻结与实印。project-audit --relations 自动核同卷同名（序号/总数）分幅，其他系列用 model_series 映射图号到同用途组，专用图元层可列 annotation_layers。应显层用 required_annotation_layers 按图种指明，连整组全冻一起查。检查 model_series.divergent_layers，空窗差异也要统一。对已确认的局部改版，在受理时把供体版本、选定实物的 xy、bulge、层、闭合和控制要求固定在 approved_changes，验收时禁止从待验稿反建基准。核 approved_changes.issues、annotations.approved_elevations 和图面。

## 同版对象回查

- 从实际工作树的 .project-reasoning/cad-approved-scope.json 取 project_id、task、sheets、bindings。正式项目重用当前规划与登记的角色，shared_owner 只接技术缺陷反馈。实物范围、后改决定由工程维护。新旧基准冲突先核版本；未接入时不要把普通联查当已核改稿。
- 原生有限段清单按本版顶点和凸度重建。road_binding 写明 redlines 句柄、edge_layers 名称、widths_m 逐轴实宽或未定 null。核有向弧域和实际端点；近直线以弓高和线性误差判断，不按无限圆交点推广。station_check 标记缺边、急转，接入口和既建段单列。
- 在原库用 cad_object_relations.object_change 查询。指定 db、project_id、drawing_sha256、change、selectors。对象用 handle，局部用 handle 加零起始 segment 或 vertex。geometry 查下游，annotation_text、table_value 反查实物。先比改前改后两个范围，确认的量测引用与候选空间关系分开；法向邻边、近邻填充、引注所在面只提示复核，不自动改写。当前量测、图层、样式或承接图位发生变化，就在受影响幅重新验证。
- 同类故障沿项目原号带版本、图位/对象、最短复现、预期与实际回开发。项目改图与独审继续；开发修实际入口，回放原失败和保护样本，交原项目复验。

## 重排和送审前的同窗复验

在原 `project-audit --relations` 输入附 `annotation_check`。给 drawing_sha256、anchors（真实标注夹点和显示部件）、children（尺寸展开子件及文字）和 source_segments（本版实体直弧段、角色及范围）。核对每份文件及对应 _sha256。按实际命名出图回执给 proof、proof_sha256 和各图号 page_hashes，或传装订 pdf、assembly 和各自 _sha256。按核实过的物理边和设计职责从源正查。旧表的段数、候选可见和已创建量分别不能替代现行控制与实印。

1. **先查应有。** 测端、测点、角度、圆心和有限弧箭点回到同版源段。共边去重，共圆合用要求真的同一圆及连续控制。一个相关正式视口能完整显示即核销完整性，残字旁的邻注仍查实际干扰。
2. **复验排版。** 同批核角字、半径正文、宽尺、坐标和引线，查当前显示的道路边线、中线及邻注印迹。联合选位同时放入移动前后两处邻域；先处理连续尺寸与路宽，再核半径并末排坐标。高亮线段或文字的真实压叠交原执行，按图号和句柄回看同窗。角字只沿所属尺寸弧移动。允许本路横断尺跨本路普通线，允许半径杆穿连续尺寸数字，不能据此免检另一对象的线穿入 R 正文或坐标自己的引线压字。
3. **局部返修接回。** 初筛框相碰而笔画分离时保留。调整后再扫本件、移出移入位置、同显邻注、所有搭接幅与后续关联项。字高按母样和实际视口比；断面下排另核[文字与横线](<terrain-sections.md#断面符号与尺带选样>)。本地留完整记录。只传同版问题片段、已复验项和证据不足项。不要把无文件、未展开、无匹配、无印件、宿主异常或未判候选说成全批通过。

## 全量重新生成核对

用户要求按重画标准核对时，执行 `cad.py task "全量重新生成核对"`，沿原清单 `--assemble-project` 展开。程序也可明确传 `regenerate_compare: true`。

1. 以最新认可的原图、实测、设计指令、手调决定和本批目录为输入。需要用旧 CAD 的，先分离认可实物、参照与旧出图表达。原图和已确认手调留档，不以旧稿已有对象筛选本次生成范围。
2. 在隔离工作稿按新画工序重建全部应有实物和标注。核线位、红线、接点、双缘与填充，按图种生成分幅、标高、索引、尺寸、坐标、种植、断面、图签、图例和数量表等。明确不标的不生成，待定单列，外部引用核原版。新稿保存并原生读回。
3. 印前用 `cad.py project-audit --compare-model 新稿输入.json --against 旧稿输入.json --out 原生差量.json`。两份输入沿用原联查字段，含各自 DWG、布局、原生实物、锚点和子件。新稿独有与旧稿独有按物理用途配对，位置或样式变化可能在两侧各出现一次。旧稿独有先核合法手调、另图承接与多余项。相同项只作候选，再核相依实物、视口、字体和打印。
4. 只把必要差异写入交付副本。按改前、改后关联并集复印。用 `cad.py project-audit --relations 当前稿输入.json --against 旧稿输入.json --out 比对.json` 联查同版成图。沿原模型终审回执附 regeneration_comparison，含相对项目根的 path 和 sha256。核全范围、实印和前序实物生成证据，单独一份差量报告不能签整册。
5. 已进入此次重生流程的正常接续沿用本轮有效成果。局部返修、普通全量标注不据此触发整套重画。

## 全量核对与增量选窗

1. 先比上一版与新稿的原生投影。运行 `cad.py project-audit --print-scope 上版联查输入.json --readback 新稿四项读回目录 --out 新补印清单.json`。add_to_print 并入已有清单，不能替换原计划。style_review 是仍同显但换层的对象，另核打印属性。图签、视口和模型实边仍沿原差量检查。
2. 在本批输入给 previous_register 的 path、sha256，指向该次真实旧印版的联查输入。归层之后，改前和改后任一侧的标注出现、消失、位移都要追到图页。联查发现旧印仍被用在实际变化的窗口时查 must_reprint。
3. 植物实物表再核标注。工程在 planting_controls 用已核的图例定义、块基点、冠圆或局部树心、串线层和图种代号。实测从同版 DWG 或校准文件 planting_reference 读。无依据记未核。树心随插入变换算，不能用插入点或块总框中心代替。草坪代号逐净环查图种、空位与可见字框，品名面积引注不能核销代号。狭小、边界、遮挡及文字样式仍核实际落图。
4. `scope_review` 按当前原生源段与印件列差异。核 scope_blocks、unmatched_by_purpose、unprojected_to_classify、findings_by_type。先处理漏版、漏图位与明确缺项，再按实际用途核疑点。已明确省标、保留或暂缓的列回原决定。独审按同版同范围核销，程序不替代整册签结。

## 分稿句柄与测站

- 原审批含道路绑定时，不直接采信作业自带的测站。分稿改号且已有项目管理回核，用 `cad.py project-audit --relations 分稿原输入.json --branch-bindings 同版证据索引.json --out 新目录/联查.json`。整册不传此参数。
- 索引记录 `task`、`scope_sha256`、`drawing_sha256`、`job_sha256`。以下各项使用原件的 path、sha256。管理原号对应表用 `manager_binding`，测端与凸度原始回执用 `source_receipt`，实边与横断尺用 `edge_receipt`，列出其引用的实边源文件 `edge_sources`。待测接口清单用 `north`，用途说明用 `role_receipt`。原输入保留同版 cross_sections。无据或稿件改变时先核本版，不猜句柄。
- 查看 station_check 的轴段、实边、单侧与双缺数量、pending_connections 和各轴用途。BRANCH_EVIDENCE_ONLY 仅可登记实测候选。缺侧不补造，旧宽度不移植；合册按审批范围重新验。
