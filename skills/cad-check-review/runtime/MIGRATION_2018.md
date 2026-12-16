# 2018 接收机业务迁移

在总入口运行 `project-check` 核共用目录，`session capabilities` 查当前安装能识别的命令。已登记名称只表示客户端识别，原生模块可用性按本机回执核定。

从干净发布包生成隔离样本。先用 `cad.py host hosts` 看目标安装；已有合格机器配置直接复用。自定义路径用 `host discover --acad-exe <完整路径> --tianzheng-sys <匹配的天正sys目录>`。按本机实际 AutoCAD 的 SDK 和平台重编所需模块。2018 与其他版本分别登记本机验证范围。

- 使用 `host migration-sample` 时在原样本 job 的 `references` 给同目录 DWG。相对路径的地形外参、影像由 `relative_dependencies` 指明文件与 SHA-256，例如 `{"底图/地形.dwg":"该文件指纹"}`。相对根为 job 所在目录，保持原图引用层级。缺源文件先补参照，避免带缺件样本启动。未声明的依赖需按原图的实际外部参照清单核对。
- `inspect` 查 WCS 范围用 `space=Model`、`bounds=[xmin,ymin,xmax,ymax]`；加 `polyline_widths=true` 时先看 `width_info.poly_type` 与 `width_type_supported`。旧式二维多段线在此写入接口只支持 SimplePoly，拟合及样条只读。起宽、终宽及每个顶点值均取原生前值。新字段需要用本版源重新构建 view 和 entity_display 后再验证。
- `entity_display` 只为这批目标声明尚未创建的层，已有层直接用。多批先按目的层组织。
- `COM_HOST_MISMATCH` 先核绑定进程、窗口、实际文档与参照。按原请求 ID 查已有结果，已登记或超时均有可能触发原生命令。确认已失败、修正原因且新的操作有依据后才换 ID。

## 先选这次确实需要的业务

在总 Skill 目录执行：

```powershell
python scripts/cad.py host release-plan --kind coord_create
python scripts/cad.py host release-plan --output D:/CADTest/templates
```

第一条从本版真实路由返回构建模块、生产入口、该包中能定位的专项 TEST 及其构建模块、原生终态和要查的对象。第二条一次导出 53 个 DRAFT 模板。模板留在输出目录；登记按具体 kind 和版本生效。71 个协议 kind 中默认有 67 个 bound、4 个会话命令。erase 遇块内对象转 bound；viewport_layers 带透明度时另取 alpha 入口。已有标高继续沿本机真实登记。建议先跑只读 page_map、text_read，沿用原标高作对照，再跑 coord_update、coord_create、text_format；随后按项目需要做视口、纸空间复制和填充。

**先查本次字段。** 对单个命令运行 `host release-plan --kind coord_create`，可见必填、可选字段、示例及已知空间限制。新建坐标母样在 Model，items[] 只填 template_handle、expected_template_rotation、grips、layer。更新 Model 中已有坐标时只能固定测点调显示；真实值调整限当前原生实现支持的纸空间对象。字段有疑问可用 `python scripts/cad.py host check-params --kind coord_create --params 任务.json` 离线验证。常规 prepare、trial、submit 也会先验同份参数，单独预检按需使用。

## 缺 release 时，直接在迁移副本跑生产命令

1. 在总 Skill 目录运行 `python scripts/cad.py host migration-sample --job <原READY作业.json> --output D:/CADTest/sample01`。新目录内生成独立的园建、种植、地形及已登记参照副本、base_job.json 和 project-state.json。该步不启 CAD。已有目录保留，接续同批时沿用。
2. 复用已验 2018 私有宿主启动方法，以这个 sample 的 base_job.json、job_sha256 和 project-state.json 开本批专用会话。查询选定 kind 的 module；同一模块只需编译一次。示例：`python scripts/cad.py host build --environment <2018环境.json> --module coord --output D:/CADTest/build/coord.dll`（输出目录需存在）。启动会话模块仍使用 session 自己的构建回执。
3. 在 cad-check-review/runtime 目录查 `python cad_session_client.py describe coord_update`。需要预检参数时用 prepare，没有业务 release 也能生成预演结果。正式做这次隔离测试：
```powershell
python cad_session_client.py --state D:/CADTest/sample01/project-state.json trial coord_update --id point01 --params D:/CADTest/point01.json --build D:/CADTest/build/coord.build.json
python cad_session_client.py --state D:/CADTest/sample01/project-state.json status --id point01
```
trial 走对应 DLL 的实际生产入口；只对 migration-sample 的副本生效。已提交的同号只查原结果。普通 submit 仍沿现有正式登记；本次新稿的实验不改工作项目或原图。
4. 写操作另存后独立重开，核真实对象和应保留项；读操作对同版对象作独立对照。对需要视口、活动文档、字体显示或版面的项目，另核实际编辑器或同版图面。例如坐标核十字、轴序和数值；page_map 核图框数及实际窗口。允许 side Database 驱动生产 Apply/Snapshot 验数据库行为；涉及编辑器或图面时补对应证据。清单列出的 TEST 只覆盖自身断言；未列专用 TEST 的直接用上述隔离生产入口。
5. 原终态与独立读回通过后，可在总 Skill 目录登记本机该项，免手填 release：
```powershell
python scripts/cad.py host qualify --state D:/CADTest/sample01/project-state.json --id point01 --build D:/CADTest/build/coord.build.json --readback D:/CADTest/point01-independent.json
```
已有 trial 原生终态时，可先运行 `python scripts/cad.py host readback-form --state <副本项目状态.json> --id <原请求号> --raw <同版独立原始读回.json> --output <新核对表.json>`。从原单自动填写请求号、图纸和证据指纹。只补真实观测值、指针和适用的复核结论。trial 完成并不会自动登记；qualify 校核通过才登记。

独立读回 JSON 记录 `kind, request_id, drawing_sha256, native_receipt_sha256, passed, checked_values`。readback 用 {path,sha256} 指向独立读回的原始 JSON；其 drawing_sha256 可由 drawing_hash_pointer 指定实际字段。checked_values 用 `[{field,expected,pointer}]` 从原始读数取值，例如 {"field":"frameCount","expected":2,"pointer":"/plots/0/frames"}；写图另有 independently_reopened=true；视口/切图等编辑器任务另有 editor_verified=true。用独立核得的实际值填写，保存真实读回材料。qualify 核同单、源文件、编译物、派发、原生终态和同版 SHA，只登记本后端、本 kind；旧登记保留。软件验收与工程图面签结分开。

## 已有实证时沿用原复用通道

**有合适的既有原生方法证据和接收机匹配构建时，可在本机还没实跑这个 kind 前，按目录的 reusable 标记登记 COMPILED_NATIVE_READBACK_REQUIRED。只有编译结果时，先走 trial，不能当作正式验过。** 首次真实任务用工作副本，按上面的同版条件结算；待核状态不等于实机通过。代码的无条件复用名单含 33 个 kind（含块内 erase），另有 viewport_layers 的 alpha 入口；目录按实际入口逐条给出 reusable。其余不需先在 53 份文件中手填占位才能试运行。

reuse_evidence 是“实际证据文件路径 → 该文件字节的 SHA-256”。选能证明同 kind、同原生方法和相应操作的历史验收及读回；源码清单、编译成功、文件存在本身不证明 CAD 行为。build_receipt 取接收机 `cad_components.py build` 对该 DLL 生成的 .build.json，sha256 必须与实际 DLL 一致。旧版 reuse 校验只做非空及字节指纹核对，证据是否覆盖这项操作仍需判断。模板中的 kinds 需收窄到实际证据覆盖的操作；保留真实 entry、backend、适配器合同和实际 DLL，别复制示例哈希、别给同 DLL 的其他操作一起盖章。source_register、native_details、reference_read 另支持已有 NATIVE_METADATA_VERIFIED。要直接核选用路线，读 release-plan 输出与运行时 bound_edits.verified_release。

## 花山溪范围清单之后（R8）

沿用 inspect，在原 space/bounds 或 handles 参数上加 polyline_widths=true；可选 width_layers（实际层名列表）。范围坐标系为模型 WCS。width_info.vertex_widths 按顶点顺序记录原生起终宽，含开放线最后一个顶点的储存值；segment_count 才是实际段数。uniform_segment_width 是实段共同宽度；旧式二维多段线同时列 default_start、default_end。lineweight 与 layer_lineweight 是 CAD 枚举（非负值以 0.01 mm 计）。ByBlock、默认值、视口覆盖及 CTB 不能从此读数推算成最终出纸宽度。

entity_display 可直接对模型根的文字、旋转尺寸、圆、点、影像、样条及块实例改层。沿原 target（句柄、原生类、原层、包围框），保 before_color=color。只动块实例的层可省略 definition；改共享定义的子件仍须列定义及全部实例。明确确应改细后，只对确认的实物指定 polyline_width={before:[[每个顶点原起宽,原终宽],...],after:目标统一宽度}，原层原色不变。旧式简单二维多段线还须在 polyline_width 内给出原生 default_start 与 default_end。须有来源明确的目标值；按图层筛出候选不构成对其整层改写的依据。

仅需重建 view 和 entity_display 的本机 DLL，先在副本 trial 复验，其他已验项继续复用。xref_attach 路径用 .\\文件名.dwg，目标层先存在；trial 选本 kind 的 build.json。失败后先读派发与原生回执、保存点和实际活动文档；有写入可能或文档已变时，回已核保存点处理失败子集，切勿直接重发。每批 2,000 个是本图 erase 的实测取值，可按单批时间调整，不作为所有 DWG 的统一阈值。
