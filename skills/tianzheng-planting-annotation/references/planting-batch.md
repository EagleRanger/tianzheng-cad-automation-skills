# 种植标注批量落图

1. 按本批实际图号从底图取树心与物理成员、地被有效闭区、已认可的同品种母样和同幅邻注。首次或图种改变时，分别读本入口列出的乔木、灌草专项。用原作业记录这些输入。
2. 从实际要发送的载荷组装作业，运行 `cad.py planting write 作业.json`。成功退出后发送同一载荷。见[可运行的单支 PA 样例](../../cad-tree-group-annotation/examples/planting-batch.json)。样例数值仅用于隔离验证。
3. 另存后沿原读回器取当前原生对象及对应图幅实显，同批运行 `cad.py planting saved 作业.json --dwg 保存稿.dwg --readback 读回.json`。退出码 0 表示该范围的程序检查通过。用已有天正图面复核有争议的部位，按原流程独审。

**写入作业。** 保留 `planting_scope: planting_batch`、底稿 `input_sha256` 与原 `guard_input`。乔木继续采用原树组专项的 `plans`，成员、单株例外、串线、自由引出、正文及相邻组串线在同幅核。单株以自身树心作串线端点。纯地被填写已核范围内的空树表。需写单支 PA 时，把实际的 `groundcover_create/update` 原生参数放入 `native_pa.params`；`native_pa.ids` 与 items 同序，更新用原句柄。原会话 submit 可直接读取这个完整作业；写入前核当前底稿版本和夹点，向 CAD 传递已核 items。其它宿主从其实际待写参数导出同一检查输入，依本母样辨认夹点角色。

**PA 与图面。** 每幅给同版可见标注的字形、串线、自由引线和邻注；同一标签跨幅沿用身份。对注明的单支母样，`world_leader` 依次给真锚、折点、承托末端，`native_text` 给上下文字；原生写入顺序按该母样接口。每个显示文字段的 `paper_baseline` 从首字指向字尾，使用纸面坐标（Y 向上）。`pa_direction` 来自本幅合格母样，含纸面目标读向、允许角差和本视口原生字向到纸面的角差。多锚及不同拓扑沿专用原生方法，留真实分支与锚点同域证据。

**闭区与表。** `anchor_boundary.rings` 取当前有效面模型 XY，外环及扣孔均保留；曲边按有界误差离散，`error` 取模型单位的实际误差，落边或无法确认归属的点留待核。新做或换填充时列 `changed_hatches`，从同种母样取 `sample_hatch.fields`（至少图案与图层），与 `actual_hatch`、每幅 `visible_hatch_ids` 对账。原有效外界固定、内部划分变化时置 `repartition: true`，用 `area_partitions` 的未舍入原净量、成员及本图数值误差核加总；有增减用地先更新批准外界。面积相等还须查真实边界、扣孔、漏填和叠压。苗表变更按原 `table_rows` 核当前有效净量。

**保存读回。** 沿实际原生导出给 `basis: saved_native_export`、DWG 指纹、`tree_groups`、`tree_inventory` 及依据、`planting_views` 和涉项的 `groundcover_scope`。新对象用原作业的逻辑 ID 对应保存后的真实句柄；曲线、夹点、字形、显隐、填充属性与净量取保存稿。自动项目计划中的自绘种植平面图按图号核验；索引、引用页沿原图种流程。非标准图名可在图幅设 `planting_annotations: true`，明确只交底图时设 false。同一批回执的 `planting_batches` 每项给原 `job` 与同版 `readback` 的 {path,sha256} 及 `dwg`。图幅可用 `planting_job` 预绑原作业。缺证项可正常交审，取得同版证据后才能按该项通过。
