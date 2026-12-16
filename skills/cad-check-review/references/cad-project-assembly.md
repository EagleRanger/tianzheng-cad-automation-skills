# CAD Skill 总框架

## 从接单到交付

| 工序 | 实际入口和输入 | 本步交付及改动范围 |
|---|---|---|
| 1　定任务 | 项目原清单给阶段、采用稿、目录、保护项和负责人。按 `--assemble-project` 组装自绘、引用、待供和依赖 | 保存版和当前工序随原交接传递；插项在原请求结算后启用 |
| 2　做设计母稿 | 草图／彩图配准，同侧路缘、真实直弧、共边闭面、HATCH；已定 CAD 直接取母稿 | 道路、广场、树和地被的实物与有效净量留在模型；已发施工图的设代从明确变更范围接入 |
| 3　查实物关系 | `object_relations` 按工程、保存版、工程对象及局部顶点／有限段／岛孔查关系。复用[变更分流](<cad-object-relations.md>) | 几何向下找关联对象，标注或表行数值向上核依据，视口变动只查该幅纸空间。准确绑定缺失时只补该处 |
| 4　画各图种 | 按[操作总目录](<../library/knowledge/project_guides/CAD制图实务手册_从既有草图到成册交付.md>)选择 14 类职责；图框、视口和比例先定，原生字样按同角色实显。尺寸按生成与审美六步走 | 每个图位以同版实物、测端、索引和工程量为依据。模型注与各幅纸面注按用途分别布置和验收 |
| 5　执行与监测 | 单一写入者在指定副本合批落图保存。常规复用原宿主；异常时按同一命令 ID 查原生开始、结束、取消、对象替换与实际读回 | 新旧句柄先核对应，受影响标注和表行沿原责任方更新。试验通知只在已验证入口内使用 |
| 6　独审与出纸 | 执行自检实改对象，独审从实物和应标项反查图面。地被按分区×视口查漏标、错量、重复，表按实物去重。出纸走实际图号和版号 | 未变图位沿既有证据，最终同版独审核齐约定范围。自绘和引用页按目录合订，随原回传记录实际耗时和漏项 |

**选择软件。** 天正原生对象及项目已验证的写入器沿原路调用。易达 V8 作为可选工具，按本机测试适配与逐项结果（工程侧资料）选已验命令。该测试已盘点 17 类 258 个菜单／工具入口；面积标注和表格单位修复有重开证据，换树后更新数量表是独立动作。部分导出、默认层切换、未验证命令以及后续 MCP 封装分别保留各自状态。模板、软件和原生接口的选择随当前工程。

从认可图描建新道路，在项目规格列 `trace_subjects: ["road_edges"]`。清晰的道路描图目标也会自动选择该步骤。执行取完原图可见两侧后，将 `road_edge_contract` 中的认可图 SHA、取样 SHA、两侧区间和本案误差预算写回同一计划，换底图时用当前认可版本更新相应工序，正式签结按原定范围重算。[双侧描图步骤](<approved-plan-tracing.md#bilateral-visible-road-edges>)。

## 查看或修改哪一层

- 改本项目图号、比例、母样、目标文件或阶段范围，更新原项目清单。改图种的公共动作和依赖，在 [14 类图种组装配置](<cad-project-assembly.json>) 调整，执行和独审经总读取器取同一版本。
- 改几何、填充、标注、表格或实际图面的公式，从 [方法索引](<cad-method-index.json>) 找对应模块的 Skill、来源和实现。已登记 25 个方法模块。全量尺寸六步、原生样式层次及插单队列沿既有实现。
- 查“改什么会动哪里”，用对象关联；查“应采用哪种画法”，用方法索引。前者须有本项目同版实物或视口绑定；候选库按文件和版本选择，不能作为新项目的实物清单。
- 新增软件后端先取该后端实际的命令、版本、输入和产物；登记、调起、原生完成、保存重开、图面通过分别记录。一个实例的成功验证保留其适用范围。

共用施工画法优先引用样例园区甲、样例园区乙等已有正式施工图。初设测试发现的错误进入回归，只有对应做法经过独立验证再纳入该场景。

新方案的配准、保存描图和正式尺寸分别用本步 `method_audit={path,sha256}` 引用对应方法的输出。从彩图建立的模型终审沿用同版描图回执；接路、裁端、填充或保存版本变化后，`final_outline_audit` 对回原源边范围与本次实际轮廓。已有 CAD 返修仅在本次要复核描边的模型列 `trace_review_models`。全量尺寸及连续尺寸图终审引用 `dimension_coverage.py --issued all` 的结果，每枚尺寸在本组任一正式视口完整可读即满足跨幅覆盖；按实际见证图号关联最终打印批，邻窗切到的部分交分幅排版。

## 单幅提前交审与整册终审

自绘页默认逐幅另存。同模型、图种、深度与分区内合批的页共用 `review_batch`。 新计划可设 `group_companion_sheets=true`。连续完整的同名 2 至 4 幅组从分幅序号推导共批。已指定批次、不同作者、比例有别、缺幅或乱序仍分开。旧计划不自动改写。沿用已登记计划；新任务明确只做整组终审时设 `early_sheet_review=false`。

| 当前情况 | 按原入口执行 |
|---|---|
| 一幅或小批画完 | 执行另存、自检，发 `execution_result`。在 `review_unit` 填 `sheet_codes、dwg、self_check、open_in_scope=[]`，附同版 `plot_receipts` 或覆盖已登记 `layout、paper_window` 的截图。执行继续自己的下一幅。 |
| 校审通过或退回 | 校审按 `verdict_binding` 看该版，交 `SHEET_REVIEWED`。给 `sha256、drawing_step.for_step、pages、verdict、findings`。通过填 `pass、[]`；退回填 `revise` 和每项的 `code、issue、expected`，沿用已有 `check_id`。原送审包的正式 `review_defect` 可复用同一回执。 |
| 同一主稿退回 | 停发后续命令，用原 ID 核在途结果。执行在最近保存稿上按退回图位的原方法修正；复审通过后只接未执行部分。结果未知时保留断点。用 `resume-review --node 节点 --case 编号` 对账，明确可恢复时加 `--run --receipt 新回执路径`。 |
| 中途人工更改 | 在原计划提交 `expected_revision` 与 `user_change`，给 `task_id、request_id、instruction、sheet_codes`。按实际入列顺序处理，重复原请求只记一次。`replaces` 明确替代整项并覆盖原图号；同一 `check_id` 按最新人工要求复核。普通建议仍进原反馈队列。 |
| 跨稿插项 | `parts` 逐项给图号、要求和先后关系。后项用 `source_dependency_sha256` 绑定上项复审稿。两稿合并后才用的共同下游填 `after_merge_node`。若现版已经满足，`VERIFIED_ON_EXISTING_SAVE` 附同版原生证据和对象，交独审销项。 |

执行与校审结算用 `read_current.py --role 角色 --node 节点 --plan-record 输入.json --commit-plan --steps-only`，返回本角色当前步骤。多阶段返修先沿原 `check_id` 或工序定位公式，再核受影响图位。

终审先核各模型最终版的完整图幅，再核合订 PDF 的页序、互引与未决项。模型回执含 `sha256、pages、open_in_scope=[]` 和通过结论。整册回执 `BOOK_REVIEW_PASS` 含 `book_pdf、sha256、drawing_step.for_step、open_in_scope=[]、pages`；自绘页填最终 `source_sha256`，引用页填源文件和原页。交付字节相同的 PDF 可只交发布状态、`delivery_pdf` 实际路径及 `sha256`，沿用该版已核目录。其他交付形态沿原清单核对。

### 公共整改清单

沿原项目计划登记和复审。独审退修、执行自查、用户批注可按同一图号、核查点、根对象和发现版检索。正文、旧版标记和技术反馈供定位，不算已完成。

1. 执行、独审取当前步时读 correction_index。用 `cad.py corrections --record 原清单.md --node N01` 展开。按需加 --sheet、--family、--handle、--query、--check、--version、--stream、--actor 或 --status。索引随原任务、清单与证据更新。旧项目按原生当前段或审核节点读取，沿原入口登记。
2. 一般图位退回仍用原审核流程。原计划在批量校审阶段才发现问题时，独审可直接用 `cad.py corrections --record 原清单.md --node N01 --from-review 退回.json --commit`。原回执含 task_id、sha256、verdict=revise、findings。每项给 code、check_id、issue、expected、handles 和 timing。重复搭接幅按相同实际对象收齐相关图号。只在核明范围后登记。
3. 已登记项目角色也可用 `--input 单项.json`。给 task_id、request_id、check_id、version、sheets、handles、issue、expected、evidence、timing。证据用本项目原件。新项目沿原协作绑定。无 --commit 只预演。仅同范围、同要求、同版可合并，保留每个来源，冲突项沿原人工替代入口处理。
4. local 交本分稿，在安全点修复。merge 交统稿者，待两路完成合并并重算公共依赖后只改一次。单稿挂在本模型工序完成与出图之间。涉及底板、测绘基准或会扩散的公式错误，先处理上游，不能等到统稿。跨稿直接冲突由原计划排序。
5. 在原工序保存，待原独审用同版回执核问题及所有相关图位。已保存、技术验证通过、分稿复核、整册结论分开。不得自行把待审项改成通过。回执失效重新核。
6. 原生双来源回执用 `cad.py corrections --merge-receipt 双来源追加核验.json --handle 原对象`。旧迁入记录用 `--merge-receipt apply.json --reopen scan.json`。按原存版本、改前改后句柄、分稿、操作及重开证据定位。登记作者、实际写入和首次偏差分别核，缺证留空。禁止用当前责任人倒推历史错误。

### 两个作者的同图分稿

1. 为两个登记作者指定不同 `workstream、model` 和会话目录。`model_sources` 绑定两个实存副本和同一祖先 SHA。`parallel_branch` 填 `donor_model、main_model、relations`，其中 a 为供稿、b 为主稿。
2. 用[矢量关系与合稿入口](<cad-object-relations.md#parallel-edits>)判分工。共写同一原生对象，或一方需读另一方的新值时排队。只共用下游时可各改源，A 退回只停 A 和合稿。生产分稿按项目登记分工，试验身份限当次使用。
3. 主稿作者在最新 B 的新副本合入 A 的实际差量，再用 `reconcile.branches` 核所有受影响项。样例园建工程已验原生回执 `VERIFIED_DUAL_SOURCE_SHARED_FACE` 的合稿字段为 `b.sha256 → merge.sha / merge.output`，下游字段为 `merge.sha → reconciled.sha / reconciled.output`。按物理句柄、段、来源对话和重开结果核证，最终出纸绑定复核后的版本。

## 保存与局部返修

每个完成的写图操作或小批次另存新稿。接原回执的父版、当前版和实改对象。按[另存留档与接续](<cad-review-scope-inputs.md#另存留档与接续>)只复查变化、直接依赖和受影响图位；最终独审仍按约定范围。当前角色读一次当步操作和输入版本，完整计划沿原项目记录保留。

## 逐页取图框、标注和备注

从[14类图的标准模板与成熟施工图样本](<../../cad-layout-sheet/references/sheet-frame-templates.md>)选用。目录组装时为每张自绘页生成读取键，同图种同参数共用一份定义；执行和校审在当前工序按键取本页。新增分图按系列联动，改号沿原引用反查。

## 调用命令

在 `cad-check-review` 文件夹用 PowerShell 运行。将参数文件替换为本批清单。

```powershell
python -B -X utf8 ./scripts/resolve_cad_method.py --assemble-project ./本批目录.json | Set-Content -Encoding utf8 ./本批计划.json
```

输入取项目已有的 `task_id、nodes、goal、scope、source_ref、base_artifact、base_version`。最后两项为起稿文件及其已核 SHA-256。选 `design_stage`（草图、可研、初设、施工图、设代）和 `start`（草图、已定彩图、已定CAD、已发施工图）。每张图列在 `sheets`，按交付页序排列。

- 自绘页填 `code、title、family、mode="绘制"、model`。family 用本图种名称或登记 ID。相同目标 DWG 顺序保存，不同目标 DWG 可独立接续。单独从指定专业底图起稿时在 `model_sources` 给该 model 的 `path、sha256`。只交草图并要省去彩图时，取 `include_color=false`。
- 尺寸页按本项目要求取 `dimension_mode` 为轻量、全量或连续及坐标，允许逐页覆盖。全量从尺寸 Skill 读取定范围后的六个工序 ID，三次审美各占一步。
- 引用页填 `code、title、mode="引用"、source、source_page`。未收到的页先列 `mode="待供"`。真实互引写在 `references` 数组；同号外部页用含 code、source、source_page 的对象定位。该页有明确来源后按原目录更新。
- `receipts` 可按工序 ID、尺寸阶段 ID 或模块操作名绑定原回执的 `receipt_match、input_field、version_field、saved_path_field、pages_field`。已有回执尚未映射的步骤，在结算 `complete` 时随 `receipt_fields` 一次给实际字段，不重发原业务。指定既有横向 A3 打印器时填 `print_backend="HLCADYTXDIMENSIONSHEETPLOTV2"`，按实际 `completed` 页清单读回。
- 输出是原登记入口可接的 `plan`。首次可先预览，下一授权批由原作者用原 `--plan-record` 与 `--commit-plan` 提交，已有计划的修改带当前 `expected_revision`。重组同任务继承已有回执、在途请求和队列，输入变动只重新核受影响工序。接手先读当前角色工序、保存版及方法变化。局部专项仍可直接调用。

[编辑各分块配置](<cad-project-assembly.json>) · 按实物核过的 139 页输入示例（工程侧资料）
