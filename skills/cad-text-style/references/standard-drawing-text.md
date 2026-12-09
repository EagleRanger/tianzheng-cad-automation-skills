# 标准图母样的天正文字审美核验

按同角色母样校准天正文字。取当前用户指定的同图种、同角色已审样本。读原生文字来源、实际字体及大字体、宽度因子、倾角、镜像与有效显示字高。用实际视口和最终打印倍率折到纸面，在同一读向比较相同中文、数字、度数或单位的实印墨迹宽高、笔画及基线。项目已手调的正确样本优先；普通天正文字默认取图内 `_TCH_LABEL`，尺寸、标题、表格及索引内外文字分别取专项母样。

<a id="native-rendered-text"></a>

### 标高和引出的内部文字

原生标高和引出先按文字段核实际样式。选同角色已审的 `TDbSymbElevation`、`TDbSymbMultiLeader`。记录根对象的 `FontStyle`，在内存展开 `TDbMText` 或 `TDbText`，逐段读末级 `AcDbText.TextStyleId`。在同一数据库读该句柄的 Name、FileName、BigFontFileName、XScale，再读此段 AcDbText 的 WidthFactor、高度、倾斜与镜像。若内部选择或末级样式为 `Standard`，分别保留这一层及其真实字库。中间控件没有返回值时记录未知。比较纸面笔画时按字串对应；避免将样式表宽度与已读到的字串宽度再乘一次。

- 样例园区甲标准图引出 `258F` 的外层 FontStyle 与末级样式均为 `_TCH_DIM`，引用 SIMPLEX＋GBCBIG，样式表宽 1。同一条“120-150厚老条石，工字铺”中，数字段“120-150”实际 WidthFactor=0.7058823529、显示高 89.25，中文段实际 WidthFactor=1、显示高约 101.2766。原生标高 `3841` 的“±0.00”数值段同为 0.7058823529。数值为该 DWG 对象读数，不能把整条文字统一压至 0.7。
- 指定大样母图中的引出 `167` 同样对“55%”和中文分段。另有仿宋母样，实际样式为仿宋、字体 simfang.ttf，段宽 0.75。上述两份 DWG 共读 103 个标高、663 个引出，2449 个显示文字段；这批末级 TextStyleId 解析到 `_TCH_DIM` 或仿宋。编辑器可能出现的 `Standard` 中间选择不从末级字段反推。
- 标准图两类对象逐段原生回执（工程侧资料）。保留原始对象和实际应用的样式定义，复制母样后按相同链读回。此为标准图中已用对象的实际表达，软件在新模板中新建对象的初始设置按该模板另取。

读取实现为 `cad-text-style/scripts/NativeAnnotationTextStyleRead.cs` 的 `CXTZREADANNOTATIONTEXT`。沿可信项目宿主加载该读件，`CAD_TEXT_STYLE_READ_JOB` 指向本批 JSON，`active` 给精确工作副本 path/sha256，`references` 可列需对照的只读副本，`receipt` 取新回执路径。只在内存展开并释放子件。将回执的每个 root 传给 `annotation_recheck.native_text_profiles(root, role, evidence)`；保留内层实际样式句柄、`style_width_factor`（表值）和 `width_factor`（本段对象值）。已解析的字库和实印证据按本批补齐。各 DWG 的样式句柄在各自数据库内解引用。

<a id="native-paper-type-steps"></a>

## 天正原生文字核验顺序

1. 取同图种、同角色已审原生母样和本批对象。普通引出分上、下行，尺寸分数字、度号和 R，索引分圈内及线上，图名图签、表格、平面与断面标高各取其样。
2. 读根对象字体栏、中间文字及末段 TextStyleId。用本 DWG 的样式记录查字体与大字体。内层是 Standard 就查本图的 Standard，编辑器未实读的层保留未知。
3. 按实际组成文字段取 WidthFactor、有效高度、倾角、镜像、基线和行距。检查混排的中文、数字和单位，各段沿自己的母样；遇到字体替代先核实际解析结果。
4. 模型字用真实覆盖视口 C（布局毫米／模型单位）将显示子件有效字高 H 换成 H×C；纸空间毫米直接用 H。两者再乘实际出纸线性倍率 q。分别保留名义 Height、原生 Scale、有效子件字高和实印墨迹。
5. 按实际 CTB、纸张量同字串的局部读向墨迹宽高和笔画，排除框线及下划线。核实印清晰度、基线和邻注。表格字高合适而过松时收格网和内边距。只返受影响对象和实际图位。

## 原标准图的实测依据

| 样本及口径 | 已核事实 | 取用边界 |
|---|---|---|
| 指定《大样图整理.dwg》原 DWG 的样式表 | `_TCH_LABEL` 为 COMPLEX＋GBCBIG、宽 1；`_TCH_DIM` 为 SIMPLEX＋GBCBIG、宽 1；`_TCH_DIM_T3` 用相同字库、宽约 0.705882。三者样式固定高为 0、倾角为 0、无镜像 | 固定高 0 表示字号由实际对象提供。尺寸样式 `_TCH_ARCH&&15` 实际引用 `_TCH_DIM_T3`；检查真实引用和对象覆盖。该样式的斜划箭头仅属其尺寸用途，半径按箭头母样 |
| 同名 Standard 的实际定义 | 指定大样母图为 tssdeng.shx＋tssdchn.shx、宽 0.7；寿宁标准大样为 gbenor.shx＋gbcbig.shx、宽 1；样例改造工程工作样本的 Standard 为 txt.shx＋hztxt.shx、宽 0.8 | 仅在对象实际转引 Standard 时按所属 DWG 解引用。这里核到的是样式表，具体对象的引用另查 |
| 样例园区甲标准图的实际视口 | A3 一册的管护通道／铺装页包含 1:10、1:20、1:30，坐凳页含 1:10、1:15、1:20、1:50 | 按每个视口的真实浮动窗口取 C。毫米制原图的这些比例不能机械写进米制工程 |
| 样例园区甲 A3 标准图实印 | 标准图纸面第 72、75 页，用 508 dpi 的同一规则在本地读向量测，阶段栏“施工图”的墨迹约 7.95×3.95 mm，专业栏“两字＋双空格”约 8.20×4.10 mm。第 75 页图号实串约 39.95×3.00 mm | 这些是全串实印宽×高，仅指各自字段。格线和注释框不作字形。未读到同一对象的原生字库时，保留纸面证据并单独追原生来源 |
| 用户已校准的尺寸与引出 | 两个米制尺寸视口 1:300 和 1:500 的子件有效高度为 0.8925 m 和 1.4875 m，均折算 2.975 mm。另一次纸空间引出名义 Height=3.5，本件可见子件约 3.3759，11 处同串文字的外框高约 3.3138 mm | 有效字段折算值与字形外廓量分开，按当前角色接受的口径判定 |
| 用户以往的字号意见 | 样例改造工程植物文字与纸面备注在原 A2 约 5 mm，等比缩到 A3 约 3.54 mm。样例园区乙 1:200 的主标注曾明确要 5 mm。已有表格单查 Height=5 仍漏掉对象 Scale=10/7，字会偏大约 43% | 5 mm 只复用到它的工程及角色；缩印取最终纸幅。长索引、表格变化后，复核与图名和邻注的净距 |

标准图原生样式、视口、实印测量及复核脚本（工程侧资料） · [历次用户审美要求 A2 及字体纠正](<../../cad-check-review/library/knowledge/CAD_ANNOTATION_AESTHETIC_USER_REQUIREMENTS.md>) · [原有视口换算与专项边界](<../../cad-check-review/library/knowledge/CAD_ANNOTATION_VIEWPORT_SCALE_CONTRACT_V1.md>)

纸面测量来自 8 月正式 PDF，视口及对象属性来自已绑定版本的 09 标准 DWG。两种证据各自标明源版本，旧 PDF 的题签字形不能直接指定另一版标高的字体。

## 执行与独审

执行按本图母样取原生整体，先读目标视口、字库及对象覆盖，再计算纸面目标，按影响范围写回。独审在同版打印图调用既有 `annotation_recheck.py --text-style 输入.json`。输入为 `reference`、`actual`、`tolerance_mm`、`max_shape_difference`；后两项由本次已接受的量测条件给出。每个样本提供：

- `evidence、role、native_type、style、font、bigfont、fonts_resolved、width_factor、oblique_deg、mirrored`。没有大字体的已核 TTF 用空字符串；解析未知留空缺。标高和引出另给 `root_font_selector、display_path、style_handle、style_width_factor`。编辑器层能实读时用 `editor_style、editor_evidence` 独立保存，例如根为 DIM、编辑器为 Standard；末级显示样式仍沿自身 TextStyleId 读回。
- `space` 取 `model` 或 `paper`；`effective_height` 取已含对象缩放的显示子件高度，模型空间同时给 `viewport_scale`。`plot_factor` 用最终出纸对布局的实际线性比例。
- `glyphs_mm` 按相同实显字串给出 [局部读向宽度, 垂直墨迹高度]。`glyph_masks` 按相同键给同字串笔画掩模。按相同取样条件提取，黑底置 0、有效笔画置 255，经 `glyph_mask` 裁墨迹并标准化为 64×64 位图。对称差笔画像素／并集为差异率，原印尺寸另外核。按角色可加 `baseline_offset_mm、line_spacing_mm`。不同字符串先找相同的单字或子串，无法对应则列待核。
- 返回 `MATCH`、`MISMATCH` 或 `INCOMPLETE`，列出缺项与差异。同一图位的其他对象、色彩、遮挡及整体审美沿原独审。`recheck_plan` 的 `changed="text_style"` 通过原 `paper_annotation_style` 观察接收 `style_comparisons`，每项写对应 `source、view` 和上述比较输入。仅变字号的旧 `paper_sizes` 接口继续可用。
