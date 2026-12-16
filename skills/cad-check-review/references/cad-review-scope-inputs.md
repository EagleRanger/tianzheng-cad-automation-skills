# 复拍范围和对象入口的调用

这是既有交审之后的取景计划。保留各工程原有派单、收件人、独审和最终交付。普通短命令仍沿原入口。以下均为只读计划，不会操作CAD。

## 另存留档与接续

每完成一项可保存的修改或同一个短批次，立即由原生命令另存到新 DWG。父稿、输出路径、双方保存版本和本批变化沿原回执接续；下个写入接这个保存点。读数、看图、传消息沿原保存稿。保存超时或中断先查原请求和最后已落盘稿。

中间稿复核只取改动本身、直接依赖、旧位和新位涉及的图幅及相邻同显对象。按原批次回执的实改句柄查已绑关系；缺具体句柄或旧新覆盖的部分，在相应图位补核。已审的同一保存版、同相机与同显示状态直接沿用已核图面。跨版本复用须有该图位的完整显示或经核的变化投影。

交接中的 `batch` 表示批量。当前取景为 `intermediate` 时做局部复审；明确交终审用 `final`，按用户约定范围做独立同版核验。旧批次缺阶段且原合同要求整批时保留原终审。原生另存已经验证的本机文件，以完整路径、文件身份、大小和创建/修改时间复用哈希。首次无凭据、指纹变化或约定终审时读文件内容。临时校验缓存缺失时自动按文件实核。

长会话按原 ID 查结果，会复用已核归档文件的身份和时间。新进程只读取匹配项、新增或已变文件；首次无索引时读取原封包。完整发单检查仍读取原队列，未决请求沿原 ID 对账。

## 取景清单

中间稿按影响图位复审：先查批注所在实际窗口与同显对象，复拍变化、相邻或证据未知处。前一版已审且显示未变可复用；终版保留同版完整范围。

矢量变更先查已绑关系。对当前前后保存版读取原生差异，取得变动对象、两版依赖和旧位新位对应图幅。先核实际发生变化的对象与受影响图位。确认未受影响且证据仍完整的中间稿复用，证据不足的图位只补相应范围。

用 `qtx_client.py review-plan --context context.json`，或向共用 `cad_dispatch_contract.py` 的标准输入提交 `{"operation":"review_views","context": …}`。上下文包括：

- `stage` 为 `intermediate` 或 `final`。current 是该批约定图位的完整清单。单幅独立成果也可作终版。
- current/previous 各含 drawing_sha256、display_sha256 和 views。display_sha256 对应影响全套渲染的共用样式、字体、外参、层和打印配置；局部变化已分解时可计入各窗内容。views 的 id 为图号/视口/取景用途的稳定身份，camera_sha256 覆盖相机、裁剪、视口冻结/覆盖及实际视向。visible 是 handle/组件 → 几何与显示状态指纹，visible_complete 表示本次原生快照确有**完整同显集合**。用新旧窗内所有成员比较，移入、移出和邻注变化均触发复拍。视图表中缺项不自动代表获准删幅；retired_windows 交回范围对账。
- 已有批次回执可沿 `revision_input.batch_receipts` 自动取另存链，或在共用取景调用中给 `save_batches` 原回执路径。在 current/previous 传入 `drawing_path` 时连同前后 DWG 路径核对。新增、修改和删除的句柄只是查找起点，完整性由原生图位证据判定。
- 矢量库已有版本化源关系时，previous / current 的 source_bindings 直接沿用源对象到标注、断面或图面对象的绑定。可见矢量或绑定变化时，取前后关系追到实际同显图幅。输出 vector_review 会列改动对象、已绑依赖、前后关系变化及受影响图位。
- 已有前后原生清单时，在现行 view_context 的 vector_delta 引用 before_inventory / after_inventory 的绝对路径和文件 SHA，关联 before_sha256、after_sha256 与证据来源。程序直接读保存版向量，列出对象入退、变动字段与可见范围差异。只读清单未覆盖的部分保留原核验。已有完整的变化投影时，才用 view_objects、complete 表示已核旧位、新位及跨幅关系的图位。未变化且证据齐全的中间稿复用原独审；正式终审按约定范围核当前版本。
- 仅对已审旧图位附 review_evidence：drawing_sha256、source（原图完整路径）、image_sha256、review_ref（包含该幅结论的既有独审原件）、review_sha256。缺任一可靠证明时直接选入本次复拍，不能为了跳过截图另做昂贵全库导出。
- 局部返修用 `required_views` 写本次约定图位，`issues` 补必须共核的邻窗，`capture_views` 只把两者排入队列。全线或全套终审按本批全部约定图位。已送审的窗口只是图位清单，不能从正文或拍过的图片反推未变化。
- issues 每条用 id、view、handles 绑定用户图片指到的实际图位和该处应同显对象。被移除/隐藏对象改按事项的现行有效对象确定同显；未确认的仍列 issues_needing_location，不拿模型近景暂代。capture_views 直接供原窗口队列；reusable_intermediate 带旧来源。final 确保本版全部约定图位有有效图面并独立重开。样例园建工程 receive_handoff 按已有 review_unit.required_windows 核实际取景覆盖和同版原图，窗口已用图号或视口 id 绑定且原文件指纹有效时列入 existing_current_views，对应项从 capture_views 消去。校审直接独立看图判定。证据不足、图面不可读或未绑定图位时只补对应图。样例园建工程原 `cad_session_client.py batch` 接受同一 `view_context`，依图号 `view_id` 只提交选中的原生 `inspect` 取景。本批少拍用同范围计划图位对比实际新增图位；在原终审记录确认漏项与实际核对范围。
- 样例改造工程原 execution_result 等交审上下文、样例园建工程原执行交审及样例水工地区原图面送审均可带 view_context。跨对话优先传既有本地证据的短引用 {"path":"完整文件路径","sha256":"文件指纹"}，可见对象清单留在文件内；同版已送达的身份比较不重读清单。未取得完整可见数据时可先沿原批拍图；样例改造工程已有实图可用 `review-images --previous 旧目录 --current 本目录 --stage intermediate --reviewed 已审图位名 ... --issues 本次需复看的图位名 ...`。只认相同相机与完整文件字节/指纹，旧图只代表旧版，最终保持本版源证据。

## 私有桌面模块派发与错误复用

私有桌面已绑定 CAD 时，注册模块的派发沿该宿主已验证的桌面和运行时。样例园建工程实例要用 Windows PowerShell 在绑定的私有桌面运行模块派发脚本：既有 run_private_cad_script.ps1 用绑定信息定位 Desktop，子脚本调用 invoke_bound_cad_module.ps1；常规注册操作仍走该会话客户端。首次恢复按会话绑定取入口。bind_com 报 Marshal 缺 GetActiveObject 或普通桌面 MK_E_UNAVAILABLE 且 send_attempted=false 时，核本请求发送边界、取正确的私有入口。已发送或效果未知时先对账。以同作业 native.json 的业务结果验真，dispatch 成功仅表示发送。

复发记录保留触发条件、最后完成的阶段、失败/成功两条回执和真实调用点。在派单或恢复入口先返回已验证路线，再按同类型普通业务观察是否重现。模型对照分列宿主启动/绑定、命令发送、CAD业务、保存出图、返工和同版校审；不同工作量不推节时比例。

## 同步、等待与批量读数

普通共用方法更新（shared_method_update）随原 Loop 下次作业读取。仅新要求确实改变在途操作、真实阻碍、授权变化或用户点名即时派单时，沿原事件一次发给实际责任人。空闲项目无需收到只要求“知悉”的消息。
已有明确执行人、独审与可靠回传（owner_callback_pending）时由原责任人继续；总控不再并行启动观察函数。缺回传通道或用户明确要主动监测时保留一个等待方。超过既定期限且无新进展（owner_callback_overdue），同一请求和期限只诊断一次原回执，按新状态继续；异常或用户追问及时处理。
同版原生读数以既有保存版本和成功回执为输入，同一读取阶段将所有已知句柄与所需字段合并。样例改造工程用 `qtx_client.py receipt-fields --receipt 文件 --version 当前已核保存SHA --handles 句柄… --fields grips native_dimension.texts`。其它消费者可直接调用共用 receipt_fields。缺失只代表本份回执证据不足，另核对应子集；重新保存、源变化或未存编辑使读数失效时取新读回。派单只传必要差异和证据定位。 已登记地被新建与修改用 `cad.py session --state 状态.json status --id 原号 --compact` 查看 execution。送审副本用 `cad.py project-audit --execution 保存稿.dwg --dispatch 原派发.dispatch.json`。registered 指同一保存稿的一次正式调用，source_match 另核当前源代码；trial 是试验，unproven 表示证据不足。宿主关闭、保存成功和图面通过分别判断，不凭缺回执重发。

## 对象命令准备

同版对象先选读取器与空间：实存句柄和类型沿现有原生盘点复用；已退或版本不符据实定位。普通几何取 inspect，天正专属数据取 native_details，实际 Model 写入按当前绑定空间核定。

已有同版盘点可用 `qtx_client.py route-input --context facts.json`，输入包括 kind、job、current_version、facts。facts 含 drawing_sha256、objects（当前句柄 → 实读 RXCLASS）和可选 retired。仅当确实覆盖全图全部对象才设 complete_drawing_inventory=true。空间采用绑定会话的当前状态；独立离线评估可显式提供 actual_layout。native_details 只收支持的天正原生对象；普通几何沿 inspect，未识别对象按原宿主能力核实。正式提交自动利用当前会话的已解码回执，样例改造工程亦可在 prepare/submit 时用 --route-snapshot 指定其他已核的同版 facts 文件。已失效的旧句柄不可凭同层或最近位置换成新句柄。

## 三项目首次自然返修的实测

样例改造工程、样例园建工程、样例水工地区样例水工工程各取接入后第一笔自然发生且送独审的 CAD 返修。在现有回执或独审报告附一条结果，引用保存版、范围及证据路径。已在途批次只计接入后的实际步骤。没有调用新入口也照实记录。无需补拍、重演或单建台账。

- 实际使用看本批派单或接收回执的 view_plan、图位计划或实图比对结果，再与实际截图记录对照。文档已读或程序已安装不能证明用过。
- 少复拍按同一中间稿、同一轮、相同约定范围统计。给出原流程应复拍的图位数、实际复拍图位数、确因新流程获准复用且未拍的图位数。缺原口径就只报实数；已拍后逐字节比对相同只计减少复看；补拍和重复拍摄另列，终审截图另计。
- 校审实耗取本版送审至独审结论两端时间，含等待；可辨识的等待或返工分列。有同范围、同起止口径且工作量可比的既往自然批次，才报两批耗时和差值，注明影响因素。缺对照只报实耗与“节时未证”。
- 终审列约定图位和同版独审已核图位的差集，另列终审新发现的缺陷、是否落在中间稿复用图位。用户在终审后发现的同范围问题才记为确认漏项。证据不足写“未知”；全幅覆盖且暂无后续反馈写“截至本次未发现”。各项目在下一笔正常返修签结的原结论中附一次共用计量摘要：真实启动次数及必要重开、确证重复与原因未知，实际重印张次和不同图号数，沿用幅数，真实接单至同版独审通过的总耗时，以及按模型的用量。样例改造工程取 `revision-metrics`、样例水工地区取 `revision-usage`、样例园建工程取原批 `--revision-usage`。证据不全时注明下界或未知，同口径基线齐备再判减半；按原成果路由回传。

<a id="named-a3-job"></a>

## 正式 A3 按图号补印

样例园建工程用原 `read_current.py --role execution --node <节点> --review-plan <上下文.json>`，其他客户端沿 `cad_dispatch_contract.review_views`。在当前取景上下文中提供 `named_a3`，含 `input`（准确工作副本完整路径）、`sha256`（本次保存版）、`receipt`（本次结果路径）和 `sheets`（每项为真实 `code、layout`，图位 ID 与图号不同再填 `view_id`）。

已组装的样例园建工程计划在同一上下文传当步 `batch_binding` 为 `drawing_step`，执行入口复核节点、任务、版本、命名图号和已登记布局。取返回的 `named_a3.job` 原样写入命名打印任务，仅在 action=plot 时经项目已有后台绑定调用 `HLCADYTXDIMENSIONSHEETPLOTV2`。适用已确认为 PDF 的 420×297 毫米横向命名设置。完成结果从 `completed[].code/layout/output` 读取，`sha256` 绑定保存稿。已有结果走原回执对账。

工程改版沿原册换页。用前后保存版本的要素绑定，沿实物、派生标注或表格、可见视口查到正式图号。进出视口的要素取新旧绑定并集。当前项目有关系数据库时，`relation_changes` 使用已注册的工程 ID、DWG 指纹及对象或有限段选择器，快照的 `relation_project_id` 与库一致。未定位的要素先补图号。

命名打印的每幅 `setup_sha256` 绑定纸窗、设备、CTB 等实际设置。原 `pdf_proof` 含 `setup_sha256、source_sha256、pdf、pdf_sha256、receipt`。中间稿和终审稿均可沿用已证未变的原页。终审核新册约定的完整范围，出图只打印变更图或缺有效原页的图位。

已有图册调用项目 `cad_session_client.py deliver --plan 作业.json`。原执行交审时给 `delivery_receipt`、本批范围、自检和未完项，样例园建工程交审入口从回执带入保存稿、版本、图号和 `plot_receipts`。其他客户端可调用 `attach_delivery`。执行、独审按原角色直连，管理收须裁决的问题与整批成果。[作业参数与换页方法](<../../cad-layout-sheet/SKILL.md#按图号换页>)
