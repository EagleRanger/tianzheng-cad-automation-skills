# 局部改图后的工序与图面验收

| 已到步骤 | 沿原批次执行 | 本步的保存证据 |
|---|---|---|
| 连续尺寸、半径 | 先核实际源段、共同尺寸带与连续尺寸字，再固定它们核半径。新问题属于坐标外引时只动该坐标。 | 原测端、圆心、数值、固定邻尺的同版图位。留已验结果到对应图号。 |
| 坐标及联合复核 | 保真锚和未舍入坐标，核实际数字与邻注。明确要求避开某尺寸弧或半径杆时，原生选位与保存回读都按同一对有限线计算。 | 纸面中心线最短距减两线半笔宽；交叉和实墨接触均退该坐标。所需额外净距由本图确定。半径杆穿连续尺字的既有通则保持适用。 |
| 种植图 | 对物理树组、草坪真锚、面积、同幅字与引线按原专项合核。有设计范围硬边界时，单列 PA 的承托及正文与实显范围线；路上普通底纹仍按原母样处理。 | 保存版视口的范围线、承托、正文；固定有效外界及同版苗表。 |
| 图例与图签 | 先定本图种母样与版面位置。要求原生北针时按槽位查实际顶层根对象，核本幅扭转、彩显部件色与 CTB 后图面；圆、多段线、文字散件仍为待改。 | 每幅根句柄、原生类型、图层和显示组件；一根原生对象的多个显示部件允许保留。共用总索引按自身图种确认。 |
| 交付 | 跟原单交同版实际编辑画布和实印。已有合格的另存页沿差量证据复用。单项补证、整册出图、设计问题三个结论各记范围。 | 画布要能辨认应保对象；黑帧或只见窗口边框时补当前画布。关联目录未读、其它图幅仍退修时，按原负责角色留待办理。 |

**坐标避线接口。** 在原 `plan_native_leaders` 的职责窗给 `leader_clearance_pairs=[{"leader":"坐标根","fixed":"已定尺寸根","min_gap_mm":0}]`。坐标是可移动显示对象，已定尺寸线列入同幅固定实显清单。用原 `visible_scope → probe → audit_joint / prepare_joint_apply`。原图不要求该对避线时，沿用普通选位。

独审沿项目图幅给 `coordinate_leader_pairs`，每对增加原真锚 `anchor` 和原生轴序值 `xy`。在现有回执 `coordinate_ink_by_page[图号]` 中引用 {path,sha256}。同版文件给 `code,drawing_sha256,artifact:{path,sha256},objects`；坐标对象有 `native_type,anchor,xy,parts`，固定对象有 `parts`。parts 的 kind 分别为 leader 和 dimension_line，points 是可见有限折线，stroke 是实际全笔宽，统一用纸毫米。同一函数可单独运行 `cad.py coordinate-clearance 范围.json 读回.json`。发布前验保存状态；有问题可直接交独审，不增加送审审批。

**有范围线的 PA。** 复用 `planting_views.fixed_annotation_parts`，范围线给 `role=design_limit,kind=stroke,id,points,stroke`。label.parts 标出真实承托段 `kind=leader,line_role=bearing`。原计划范围线在 saved 导出缺失时补读该幅。只改文字或位置时，保闭区身份与源锚。

**北针与显示。** 图框 `approved_symbol_slots` 沿已确定的 role、native_type、layer、presentation 和母样指针；保存读回时原生北针槽给 `north_elements`，逐根列 `h,rx,layer`。根对象按所属图位查全。颜色与方向用母样的实际部件、当前视口测值，不预定统一颜色或角度。需核显隐的图幅，读回 `visibility_observations.screen/plot`；screen 的证据为独立编辑画布时给 `capture_kind=canvas`，整窗截图给 `canvas_box_px=[左,上,右,下]`。区域有内容只是图像可检，仍须核应显与禁显角色。

**绿化按整件试排。** 用源锚、整条自由引线、折点、水平承托和全部文字共同构造每个候选。写前和读回同用 own_leader_findings 与 audit_views：排除自由引线穿本件文字、串线穿字、外引折回穿串线及与邻注交叉。只豁免真实组端连接和母样允许的承托贴本字。自由引线与承托分段导出时，分别给 line_role=free、bearing；按原生顺序组成完整路径。移动天正对象后重新读整件与同显邻件，不能拿旧引线配新字框。本幅另有范围线约束时按上节核承托。
