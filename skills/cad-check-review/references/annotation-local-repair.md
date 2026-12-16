# 已有标注的局部返修

从该版保存回执或原生读回取句柄，按真实源段、母样和实际视口复用已验信息。缺哪件就查哪件。不同版本先核原保存链或重新读取受影响对象。

**尺寸共带与避让**

1. 在总入口运行 `cad.py dimension-repair 保存回执.json --handle 句柄1 句柄2`。取回本段的测端、圆心、原侧别、弧段、尺寸带及控制点（按已有回执字段）。一份回执有写前/写后对时取写后状态。新项目保存后的尺寸审美读回用原 `local_dimension_layout.solve_scene(...,readback=True)`，把含 `drawing_sha256` 的输出留在原回执：`bindings` 按图号、源段、角色、原生根和测量控制供以后复用。
2. 连续尺先排。用同一连贯控制线、同侧、同类型的已认可尺寸带作基准，尺寸偏距从实际路边算一次。字在带外复用紧凑 1H 首选，字在带和实边间按原字厚与净空公式。道路横向宽尺留在实际横断；用户手调位置保留。直段或同径向弧需试目标位置时用 `--bands 实边量测.json`。文件含同版 `drawing_sha256,view,measurements`；各句柄给 `height,edge,outward,glyph_points,edge_basis`，同一测点、同一模型单位。可给 `common_band_h,common_band_basis`。工具沿原法向搬带和字，保测端/圆心，最多列三档近带供原生适配器试排。原字跨线、法向不符或读不到真边时补该处。
3. 用原纸面 scene 做候选联排。连续尺的同幅成员可给 `band_text_side=outside|between` 与本图 `band_tolerance_h`，候选的 `paper_band={edge,line,outward}` 取同点纸面实边、尺寸带和向外法向。总请求采用 road_layout 已选的本段 H；已有手调邻尺可直接给 `repair_band={basis,text_side,edge_gap_h,tolerance_h}`。满足可读和近带的候选先比共带偏差，再比交线、距离、线长。共带无空间时记录本处例外。
4. 局部修一处时用 `cad.py dimension-repair 本幅scene.json --phase continuous --handle 目标 --dwg-sha 当前指纹`，半径用 `--phase radius`。也可在原 `local_dimension_scenes` 中给 `repair_scope={phase,handles,drawing_sha256}`。现状候选标 `original:true`，其余同显尺寸只给保存后的当前形状作障碍。只对列出的句柄试排；已有原生写路且确需改变的在 `write_handles`。半径沿本弧按既定中点/字边模式和原侧调杆，已定连续尺优先保护，最后再核受影响坐标。
5. 保存后只复核受影响的图位和同显邻件。对实际文字用 `cad.py dimension-repair 纸面字形.json --ink --handle 目标 --dwg-sha 当前指纹`。同版 `view,owners` 沿实印原输出；沿本幅独立原生盘点给 `visible_text_handles,inventory_basis` 才能确认范围已核齐；每串 `handle,kind,paths_mm,stroke_width_mm,ink_source=plotted_strokes`。R 与连续尺文字沿本幅 `calibration` 取基准净距加两个实测数字字宽；R 与 R 按本幅文字净距，不把两字符强加给所有对象。半径杆或箭与连续尺字按已定许可，不为它翻侧或让角字外引。排版/校审共用同一规则。矩形先筛；完整矢量笔画可给 scene 的文字部件 `view,handle,ink_complete:true,paths_mm,ink_source,stroke_width_mm`，再量真实笔画。只有字框时保守核近邻，不能声称已量实字。

<a id="dimension-line-support"></a>
**字下尺寸线**

先用当次重开清单按真实源轴建分母，再进原生落图。道路全标且使用米制模型、毫米标注时，沿总入口执行

```text
cad.py dimension-repair native.json --dwg-sha 保存指纹 --road-joins 原接头记录.json --axis-length-factor 1000 --paper-lines proof.json --spacing-reference 实印校准.json
```

- 只查轴线两头用前三个参数（原生清单、指纹、接头记录）。接头记录沿用 `joins` 的真起止、长度和来源，可给 `axis_handles` 与已有 `offset_checks`。保留明确指示的切线、反弯和真控制。仅相交、长度短均非删尺依据。重拟候选需复算提前穿越、双边宽度、圆角、闭区、填充和尺寸归属。
- 全标先沿实体逐段核 `road_dimensions`，每个有效连续段对应实测尺，有限圆弧另配真圆心和弧上箭点。核 `unresolved/ambiguous/other_scope_or_stale`。广场、宽尺与项目明确豁免按实物用途另判。中间版未做半径只留缺项，终版必须回填。同模型根在多幅出现一次计数，每一幅仍留图号。实印校准沿用原 `baseline_gap_mm,digit_advances_mm,baseline_ref,digit_ref`，按本幅同样式给定，不套固定毫米。
- 每次候选连同文字、尺寸带、端划、实心箭头、邻尺和坐标杆一起核。旧位有错时不用“离旧位最近”优先。筛本弧切向、本段附近同侧和两种正常字位。若换侧，先试整排；仅在真实压线时按相邻组分侧，保留实印反例。文字不可隔着整条路和本尺分居两侧。无合格候选时扩大到最小相邻组，不能把 `qualified=false` 的低分试位写成通过。
- 逐幅读 `ink_review`、`text_across_source`、`unique_review_joints`。切换图层、字高、样式或出图比例后重新绑定实际边界和纸面参数。端划与实心箭头分别核。短弧在文字附近分成极短的打印曲线时，量实际整段，避免固定等分后把每个小段都当噪点滤掉。异名路缘可在普查声明 `boundary_handles`。单色矢量出图缺实字、缺实边、复合路宽或旋转图窗，补同版本局部印迹。主杆连续不能豁免端划或箭头压字，尺寸杆与半径杆按对象区分。


- 沿现有母样的字侧、字宽、弧度和纸面净距，锁定合格邻尺和整排原间距。只将问题尺寸本体先等距换侧，再试单独拉远。字随本体居中，核字底、度圈和相邻端划。保共带、测点和量值。不得用假线、文字覆盖或调整全局样式。成对半径一并核杆穿邻字、互交、穿圆心及与坐标线的关系。
- 同版正投影普查有 `view/plots/annotations` 及原生 `angle/linear` 时，复用既出单页黑线矢量 PDF，运行 `cad.py dimension-repair 普查.json --paper-lines 出图回执.json --dwg-sha 保存指纹`。可加 `--handle 目标句柄`。按有限尺寸线比对实印，`OPEN_UNDER_TEXT` 按图号和句柄局部修。邻幅裁切须有完整幅，不拼接多幅凑完整。母样明确采用断线的另按原样判。
- 同一出图窗有原生开曲线和实测端点时，原命令兼查 `guide_joints`。按源段方向核相切接点处两个端划，纸面错位或孤立换侧会报 `CHECK_GUIDE_ALIGNMENT`。若原带可用，仅以 `trial.guide_xy` 试恢复本件。若原带拥挤，保留合规单件换侧。无同源匹配、不同视口、真实转角和有意分层另判，不能用这个建议改实物。
- `LINE_SCREEN_CLEAR` 只指已读角度与直距线通过筛查。旋转窗、非原比例打印、天正复合宽尺、缺读或字线贴碰另看本处同版实印。设置为字在上、字框不重叠、恢复默认位置均不能替代看字下线。

**常见原生属性修改**

`cad.py annotation-repair 原生读回.json 返修.json --out 本批参数目录`。原生清单按版与句柄索引，一次处理多件；无差异跳过。返修给 `drawing_sha256,edits`。例如同图模型内单上行 PA 可用 `{"handle":"A1","set":{"up_text":"兰引三号 80㎡"},"expected":{"down":""}}`；原读回缺空间时仅在已核导出空间后给 `layout`。真值按实际来源，不能从别件复制。已核同角色、同尺度母样可用 `sample_handle,same_role_basis,copy:["scale"]`。标高、索引、箭头沿已登记原生字段，旧五／八夹点接口仅能顺线平移，已从返修候选停用。直线与弧线尺寸只准取自身线上或线下居中位，按[尺寸本体规则](<../../cad-dimension-annotation/references/grid-native.md#原生尺寸与字位>)复核。缺属性或不适配只返回目标句柄与原因。

参数文件沿现有会话 `submit 对应kind --id 原稳定号 --params 文件`。提交前核宿主当前底稿版本，工程样式仍由原生命令写入并读回。仅对已验四夹点单上行 PA 改字，可加 `--after 新原生读回.json --save-receipt 保存回执.json`，保真实锚、折点和承托；第四文字夹点可随字宽变化。多次另存可按原顺序传一组保存回执。字宽变化仍看受影响邻字及苗表。需要整体重建时须有角色相同的母样、真实源控制与完整组边界；先列局部候选，再由相应原生专项在副本验证新组，保留原组到验成。不同原生类或图种不得单凭名称相似替换。
