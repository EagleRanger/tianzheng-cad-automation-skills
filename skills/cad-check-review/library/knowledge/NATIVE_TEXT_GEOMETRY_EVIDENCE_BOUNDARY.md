# 天正正文与渲染几何的证据边界

更新：2026-10-05。范围：`CAD-NATIVE-TEXT-READBACK-V1`；供尺寸、半径及后续命令复用，不是新的读取器或运行授权。

## 2026-10-05继承增量（优先于下方9月5日历史判断）

尺寸非炸开读链已经有V11工厂生命周期、V12单对象文字度量、V13单段/index0批量正文与定位证据。共享入口0.1.2的`Describe/Build -NativeObjectType TDbDimension2 -NoExplode`直接复用已绑定的`build_dimension_text_metrics_probe_v2.ps1`与两份原始C#；不改ABI、不重写工厂、不调用CAD。`ReadEvidence`按明确TSV字段归一V13正文；原生源是TDbDimension2，报告RXCLASS=TDbText是离库临时文字，不能混淆。

模型名义字高`HEIGHT_MODEL`、字形实际占用高度`INTRINSIC_VERTICAL_SPAN`、纸面字高`HEIGHT_PAPER`分开保留；GetHeight(0)已包含PScale，不再重复乘。正文/行级度量PASS只覆盖报告对象与单段/index0，当前全对象覆盖、定位与grip一致性须额外绑定当前mapping/grips；WCS AABB recipe不是紧致字形OBB，箭头仍NOT_MEASURED，完整碰撞验收仍未验证。半径三参数GetText和尺寸四参数GetText不互套，未知类型不调用。

原始不可变回执：V11 `runs/20260907_dimension_text_factory_probe_v11/execution_return.json` SHA `64628B371CE6C25E559D537029FF17B4CDA215986D86416714633617714C7AEB`；V12 `runs/20260907_dimension_text_metrics_probe_v12/execution_return.json` SHA `9750A372648F33A143773A3CEB1767B57152EAADCB5572D52AC55F2E3E0D7F40`；V13 `runs/20260907_dimension_text_geometry_inventory_v13/execution_return.json` SHA `652B70E3E115C4C2C9147FE702A9C971EA7E8B9E6E29E2C01B0774EDD1B996DF`。原始源码/报告与冻结READY不改写，接入回归见`tests/test_shared_dimension_native_text_inheritance_v1.ps1`。

常用标注接口分类、静态名称与逐类未验证边界见标注接口能力表（工程侧资料）。通用属性读回`READ`但VALUE为空时按不可用处理，不能填0、推定字高或样式；V284独立视口字段不因此失效。

## 9月5日历史判断（被上方明确证据覆盖的条目不再作当前缺口）

公共入口 `scripts/get_cad_native_text_readback_v1.ps1` 只生产/归一化正文证据。GetText-v6 非爆炸正文实测有效；它没有输出文字高度、文字基线轴、旋转包络和箭头三角。不能由正文 PASS、原生夹点或整体 Extents 推定这些几何已实测。

当前未发现同时满足“非爆炸、已实机验证、逐对象完整文字/箭头几何”的生产者。`GetDimText/TDbText` 在 `src/CodexNativeRadiusKernelBridgeProbeV4.cs` 和 run343 中仅解析了符号，未调用、ABI/对象生命周期未验证。未知 ABI 不调用；禁止用估算值补空并标为 MEASURED_NATIVE。

最新静态增量直接复用 `reports/radius_native_geometry_static_20260905.md`（SHA `F9B337FE04A4622B868E1905DD297AD0BEE3D82A132D96E1C4792979B2EA44EF`），不重复检索：半径研究已定位构造→GetDimText→析构范例，完整导出表确有高度/旋转/extents getter；pefile 默认导出上限的阴性不构成“接口不存在”。GetHeight(0) 包含 GetPScale，三个 extents 输出是宽度、Ymax、Ymax-Ymin，旋转经过布局变换，都不能直接改名为 WCS 几何。2021 RXClass.Create/Dispose 的纯编译已过，但具体 TDbText 生命周期未实测、无新 ABI 调用。箭头生产者仍缺失。后续复用该报告与纯编译样本，由半径研究继续最窄生命周期核实，不另建并行调查。

`-NoExplode` 使当前受此约束的 Describe/Build 拒绝爆炸适配器；已有 TSV 的 ReadEvidence 仍为文件只读，不重复 CAD 操作。默认研究召回携带此约束。该选项不修改历史 READY，也不证明所有私有调用者已自动迁移。

原文追溯（2026-09-07核实）：半径研究任务`来源保留在原工程`，消息`来源保留在原工程`，2026-09-03T18:15:55.091Z：“你没必要去爆炸文字啊，你之前不是有研究过天正的原生代码吗，根据那个来读取研究对应数据就好”。因此文字观测的非爆炸路线确有用户原文，并非只由连通源线限制推导；该句不应再扩大解释成所有未来CAD任务一律禁用分解。当前文字读取没有获准的临时爆炸例外，沿用已有公共入口和静态证据，原生H/bbox生产者未实测的缺口仍须如实保留。

## 可复用的已有尺寸证据

- `runs/20260905_dimension_common_band_restore_v16/post_layout_text_bboxes/dimension_text_bboxes.tsv`：86 对象的 SOURCE_HANDLE、HEIGHT、ROTATION、MIN/MAX_X/Y。字高是逐对象原生属性，文字框来自子文字 GetBoundingBox，不是标注整体边界。SHA：`8E76DD15727E47096AF2EF9105C6272FEEA86C5C247F4420C9DC8D0304A54AC0`。
- 同 run `native_dimension_primitives.tsv`：86 MTEXT 的 DXF11 方向、文字 AABB；170 SOLID 的 WCS 三角顶点；另 2 INSERT 仅保守边界，没有内部真实三角。SHA：`EF8BB2B88CB43DE96E3AE3C6D4F533BE36832EEAD53C0402EF22A00BE8C1D54F`。
- 同 run `native_grips_after_bbox.tsv`、`native_grips_after_primitives.tsv` 与 V21 夹点 SHA 都为 `85F2CD1955509D8F0BA3FDFE8850D499913247D97CF6D9A478574B991C1B1E03`；源几何 SHA 为 `CB4D5DCBF93293C7786770B0780B6686CC27CD1CF16C19480DC8039D4B082A3C`。两份几何证据的父句柄集与 V21 的 86 原生对象匹配。
- primitives 由 V16 不可变回执及 native_clearance.json 绑定；bbox 的同状态依据是其完成回执、控制器前后盘点，不冒称它也直接列在该不可变回执哈希清单中。

以上只能证明历史状态及其关联锚点。转供当前半径场景时仍须按已有当前冻结清单、源映射、对象几何和状态证据核对适用性，不能仅凭旧句柄相同当作当前完整快照；半径新增对象更无对应历史文字几何。原始证据不改写，不重开已验收尺寸底板。

历史生产者为 `scripts/audit_tianzheng_dimension_text_bboxes.lsp` 和 V16 `current_native_qualification.lsp`，都含临时复制及爆炸。当前禁止爆炸，不能再次运行。`scripts/audit_native_primitive_clearance_v1.py#text_polygon` 可从可逆的文字 AABB/方向重建旋转矩形，但不是原生直接输出角点；45度退化、非正尺寸及 INSERT 边界只能保持待细化，不假称精确碰撞结算。不要把锯齿截图或 AABB 候选交叉当真实碰撞。

## 估算与消费者

`src/CodexNativeRadiusMixedStateV1.cs` 用全局 DIMTXT、字数×0.78H、6H 及夹点方向估算文字包络；其 PASS 是当前报告行/正文调用状态，不是渲染几何质量。仅供粗筛或规划先验，不可转写为 `RADIUS_NATIVE_BODIES_V1` 的完整 MEASURED_NATIVE。

既有 `scripts/radius_aesthetic_geometry_v1.py` 接受同状态、哈希绑定、完整对象集、逐对象 H 及实际文本/箭头多边形。缺真实生产者时精确碰撞仍为 UNVERIFIED；首遍半径生成和冻结尺寸事实保留。本次来源回执：`runs/20260905_221433_radius_firstpass_review_v1/execution_return.json`，SHA `2EAA226EB7FC662777ADC6103E719ACDA50FDDB2C62432BE0112AB1D5C6829F0`。

最小后续接口增量仍留在本公共入口内部：有证据的原生生产者需逐字段提供正文、模型字高、文字方向/定位、真实包络角点、箭头顶点，以及对象/状态/单位/来源与缺失原因。半径研究继续当前 GetDimText/TDbText 静态核实和私有规划器；总控只接共享实现差异。不存在的生产者不靠空封装“补齐”，未验证能力不得晋升。新增实机验证按原研究已有 READY 流程，不在此任务操作 CAD 或派发重复读取。
