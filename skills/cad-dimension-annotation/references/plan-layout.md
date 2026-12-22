# 同版平面局部联排

在正式分幅、园建实线与标注原生读回可用后运行。指北针沿用项目已核位置。

`cad.py plan-layout --job 作业.json --out 新目录` 先算候选。加 `--apply` 在隔离副本写入、重开、出印，原图只读。对已有结果加 `--check` 比对同版计划后独立复读，不启动 CAD。先看 verification.json 中 paper，再看 sheet-audit.json。同页待核和当前对象分列。纸面复查任一相关文字或斜划新增冲突即回选位置。原同页其他问题不能随局部通过销项。

- 作业绑定 drawing、version（SHA256）、references（grid 引用表）、survey（该版 native.json）、area、peers（首个为参考图号）、proof_files（按图号给 path、digest）。paper 位置均按参考图 PDF 毫米左上原点，模型为米。north 用同版纸空间原生握点。相邻窗口均从同一模型投影，指北针只参与避让。
- physical_layers 指真实边线图层。boundary_style 指需恢复的实体层与同项目园建打印色，未登记的层不操作。填充和辅助线不得混入。重新生成时使用原铺装入口 hardscape_layers，另可传 plaza_edge_layers。
- angle_runs 按连续有序 run 传句柄和同用途 reference，minimum_mm、maximum_mm 限定距带。outward 或 inward 指文字在背路或靠路一侧。above 核背路侧是否确实为纸面上方。先试局部换字侧，已顺的邻尺不参与。opposite_body 仅给一个冲突尺寸整体换侧，优先既有正常间距。个别端头冒出压邻字时可为该尺传 extension_limit_mm，只收超出端划的界线，复核端划中心与圆弧相接。
- radius_station 逐项给 h、arc、step_mm，沿同一有限弧转动，核圆心、原半径和实际落点。coordinate_layout 逐项给 h、near、side（左 -1，右 1）。pinned_side 限定给定方向。换侧时折点、横托和两行文字一起排，清单外印件引线一并避让。遇到锐角先改引出位置，正文不挤排，优先避半径杆。核真实墨线及占位。
- banks 为同址两条有据的岸线点列，bank_source 追踪源，river_entries 取原生河名记录。river_controls 给 key、flow、seed、span_m，沿上下游找空位，联合双岸法向中点和拟合切向。确认双岸的分幅新标将 confirmed_banks 置 true，防旧测绘箭头位置覆盖岸线依据。河名和箭头在纸空间跟图号、窗口绑定。
- 本机 layout_native/GridNative.dll 由 GridNative.cs、river_notes/native/River.cs、LayoutEdits.cs 在同一程序集生成。携带源码包到别机要按当地 CAD 重新编译，复用本机 grid_runtime 的 PlotHost.dll 和 host.json 并更新 build.json 指纹。不得复制别机程序绑定。

## 原图旧直尺与模型轴长

涉及旧中线复算时，先用 `cad.py plan-layout --job 作业.json --out 新扫描目录 --scan`。最小作业给 drawing、version、references、area。读 paper-straights.json 与 links.json，按实测两端和真实旋转视口确认图纸空间孤尺。若未能唯一映射、含手填量值、已有模型同位尺或两侧未核实，不自动转写。不得套用历史试算中只移动第一测端的写法。

作业的 survey 指向新扫描目录 native.json。peers 首项是原图号，列齐同址同向同尺图号和对应 proof_files。用 paper_linear 数组给 axis、axis_layer、segment、dimension_layer、同尺度 donor、路宽 width，可选 side 为 left 或 right。轴长由有限直段两端测出。用实际横断面、当前字高走原 band_options，按法向左右试排，保字中对准测段中点。仅短直段普通宽度会被路口实边压字时，保字高和动态量值，按当前净空选局部原生字宽，不能把值写死或硬挤字符。重开后比对模型唯一根、源段、两测端、同层视口和纸空间退旧，实印筛读数字、邻尺、实边与引线。只对已核实的单件执行，详图独立尺寸仍按原图种保留。

## 广场借用局部路缘

先读取同版原生尺寸、实物次序和当前图幅。用 `cad.py dimension-repair 作业.json --joint-bands` 或 `cad.py plan-layout --job 作业.json --out 新目录` 复核同一份候选。核实后在隔离副本用 --apply。旧图手动分配的角尺数量不得替代重读后的共边核定。

作业以 display_inventory 指向同版的实物、视口和绘制次序清单。plaza_returns 逐项带 sheet、axis、edge、plaza 及各自 _layer、dimension_layer、width 和 width_m。returns_only 仅在确认贴路返回边无独立定位用途时启用，用 independent 列出需保留的独立段号。将广场段投到真实路缘弧自身的有向角域，允许反向和局部占用，必须整段落在路缘内。仅同圆、相邻、近似平行或数值相同均不够。原生图可见的中线角度、半径、路宽、同址路缘及图层顺序须共同证明。重开核原实物不变和退去的角尺/半径均有对应承接。

align_terminal 取 start 或 end 时仅处理顺接的真实端弧，随邻尺同距换侧。outer_reference、band_range_mm、center_radius 供广场外轮廓单独连续排版。radius_ink 按项目实印给 sheet、minimum_mm 和目标 pairs。先核正文与杆端，排不下才在本有限弧取近位。交付前读 radius-spacing.json，核纸面真实字迹及同页未决项。

### 实印碰字只处理目标角尺

用同版 `cad.py dimension-repair 重开/native.json --paper-lines 重开/proof.json --handle 目标句柄 … --dwg-sha 保存版指纹` 检查已有印件。指定的角字与实边、邻尺或实印笔画发生冲突时，`isolated_angle_repair` 可提供局部建议。原检查结论保留。网格生成在对应保存稿的 checks.json 写入同一建议，同版依赖齐全且有可行项时同时提供 isolated-angle-job.json。

1. 锁住其他图元和测端，保留原读向与弧中位。先把这一件尺寸本体等距换侧，文字随本体。再在原侧和对侧比较单件外拉。只有两侧外拉都没可用位置，才允许该件在原侧小幅收近，最多半个已有纸面字高，保留端划间隔。每个位置都只允许同一弧中位的两个母样法向字位。不能沿弧滑字、自由平移文字、挪动邻尺或把整排一起抬高。
2. 对照同版图窗和实印，按实际笔画、端划、尺寸弧、两端界线和已占用文字核对两种方向的冲突。半径杆过角字允许，R 正文和邻尺不放宽。相邻图幅与同批其他候选一起检查。无可用位置或证据缺失时单列，不用强制位。
3. `cad.py plan-layout --job isolated-angle-job.json --out 新目录` 只算候选，默认不画图。作业仅绑定 drawing、version、references、area、survey、survey_sha256、proof、peers、proof_files 和 isolated_angles，不能混入其他改动。用原生副本实际应用时仍须按任务授权，已选项不全不写入。实际验收以同版保存、独立重开和实印为准。预判净距与邻幅靠边的窄位需重点复查，不能把候选直接标成通过。
