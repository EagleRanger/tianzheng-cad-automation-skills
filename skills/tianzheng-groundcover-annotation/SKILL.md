---
name: tianzheng-groundcover-annotation
description: 创建、调整和核对灌木、草本、地被、水生及草坪的名称面积引出标注，使用整体可编辑的天正原生对象并检查有效种植区、夹点联动、避让和跨幅。排除乔木组串线与普通尺寸。
---

实际CAD执行及施工图绘制/校审共用[执行优化 V3](<../cad-check-review/references/construction-drawing-workflow.md#lean-cad-execution-v3>)；首次接入或版本变化读该节，未变直接复用，项目只留差异。

实际新增或改绘CAD对象时，先调用[共用标准画法](<../cad-check-review/references/drafting-standard.md>)，复用用户既有施工图的道路、铺装、图层及专业样式；本项目已选且条件未变的样本直接沿用。只读检查、纯代码开发不因此启动绘图。

# 天正灌草地被与面积标注

混合种植或正式种植平面批量落图，从[写前与同版复核](../tianzheng-planting-annotation/references/planting-batch.md)进入；本专项继续提供原生算法。

### 按实物反查标注与表行

地被面积先核独立分区。按保存版原生 HATCH 的有效净面积和项目显示精度，检查各职责视口的真实文字分段、品种及平方米单位；缺标、同分区同幅不同标签重复、错量分别返回。跨幅补注沿同一实物身份，表行按源分区净量汇总一次。树名和面积注同显时继续沿已有联排检查道路、铺装和邻注。

沿现有 `preflight_tree_groups.py 输入.json --audit-groundcover` 核查。输入 `drawing_sha256、planting_views` 和同版 `groundcover_scope`。后者含 `drawing_sha256、regions`；每区给 `id、name、basis、net_m2、decimals、required_views`。图位的实际 groundcover 标签给 `region_id`，原生显示段给 `roles、display_text`。需要核表时填 `table_rows`（每行含 `id、region_ids、name、value、unit、decimals`），只核部分区域可填 `table_region_ids`。表行 value 保留原显示精度。面积应取实物，有洞先扣岛；允许的显示舍入不改实际计量。保存后审查用当前保存版重新导出的 `groundcover_scope`。[对象变更与视口处理](<../cad-check-review/references/cad-object-relations.md>)。


原生引出按[标高和引出的内部文字](<../cad-text-style/references/standard-drawing-text.md#native-rendered-text>)分别取中文、数字和单位的实显样式与字宽。修改名称或面积时沿用同角色母样，新增混排段后看纸面实际占宽。

先读项目唯一清单及[六类标注共同判据](<../cad-check-review/references/annotation-control.md#annotation-common>)。品种、范围和面积取当前已核底板/种植分区及最新明确来源；旧文字、旧统计表和同名最大面都不能代替分区身份。


绿化标注选位、写前和保存后逐幅核查均用[文字优先草坪或空地，引线与承托可跨园路和铺装](<../cad-check-review/references/joint-annotation-layout.md#绿化引出文字优先落草坪和空地>)。

## 已验证方法及边界

定向读`由接收工程提供的路径`的“原生引出标注：2026-10-20 样例园区乙 green41 实测入口”，以及同根`CAD_ANNOTATION_AESTHETIC_USER_REQUIREMENTS.md`的N07/N16—N19和§7.15。样例园区乙60条单引出、T20 V10/AutoCAD2021有原生保存重开及图面证据；不是所有5夹点/多锚点模板的证明。

实现参考为`runs/20261020_native_plant_leader41/runtime/NativePlant41.cs`中的数组job及`src/annotation_layout_policy.py`的`interior_anchor/planting_standard_leaders`。只复用方法，不能重放历史job、句柄、35°、比例或字号。

## 执行

1. 建立“当前源分区→名称→全部对应分片→原生有效面积→新注/旧注”关系。合计面积只对正确成员求和；若多片共用总注，清楚指向，不能每片重复总面积。整数显示习惯与底层精确面积分开。
2. 读取RXCLASS和模板属性/夹点语义；优先修改现有`TDbSymbMultiLeader`。必须替换普通散件时，从当前合格原生模板克隆，文字、承托、引线和指向保持整体联动，不用MText+Polyline+Circle冒充。
3. 落点进入当前有效填充的宽大内部核心，不能落铺装、农田或旧范围。附近有完整空间先外引；确实拥挤才在对应分区内合理内标。单源外引按[水平承托引线的共同判据](<../cad-check-review/references/annotation-control.md#bearing-leader>)选择近处引出方式。多锚点保完整原生分支；已验且本轮未受影响的合格斜引不重排。用户明确要求该批90度引出或给出交叉反例时，重开该批受影响标注，不能以历史角度通过跳过。不要为避低优先级GRASS/普通等高线远抛。
4. 属性先设。已证样例园区乙单引出模板按g0折点→g1承托端→g2锚点，每次移动先重新读夹点；其他结构先辨认，不凭5夹点套模板。`LayoutRotation`在该接口为度；UpText/DownText分开，面积上标沿本图格式。一般让文字随承托，不独立拖散。
5. 用原生显示子件在内存测上下行真实文字范围，不把整条引线的Extents当字框；不把子件写回替代原生对象。实际落图后重取，不能仅平移旧字框证明新图无交叉。

同幅同时有乔木时，沿[物理组团与联排入口](<../cad-tree-group-annotation/SKILL.md#物理组团与同幅种植联排的实际入口>)将本幅可见草坪名称、面积、承托与引出线作为同一原生标签送联查，保留面积实际实物及原生指向。移动后按新纸面位置复核树名、株数、串线和引出。纯草纹仍按背景处理。

## 自检与纠正

**草坪与乔木同幅排注。** 把草坪名称、面积和单位、树名和株数的实显字框，与两类外引、承托及组内串线投到同一实际视口。检查文字重叠、线穿邻字和两组引线交叉。落点与组员已定时，先在附近换端、换侧或错开承托；改后连同邻注和搭接幅复看。排版沿用[同幅跨类型联合避碰](<../cad-check-review/references/joint-annotation-layout.md>)。
校核实际原生外引模式，保持锚点、分区、面积及多锚拓扑。

查源区身份、有效面积/单位、原生类型、全部夹点、真实锚点、角度、文字/引线与当前主要工程及其他标注。检查实际相关视口的完整表达；图层不可见先查Visible/冻结/外参，未证缺失不能重复补画。

跨幅补注密度与阈值取当前项目；样例园区乙1:200的1/4规则不能套乔木或样例水工地区1:500。旧手工删除为当前保护条件，不为数量表补回已取消内容。统计表必须与当前分区另行对账。

同类连续批量，局部未知只挂该区；整项保存后用当前文档的实际图面统一核本次范围，不例行重开或逐区重复建宿主。新意见涉及范围/面积则回项目清单，涉及原生类型/夹点/排布原则则更新本Skill对应条款及反例，不能只增加末尾注记而保留冲突旧规则。

前轮反例与证据边界按既有审美经验文件的“2026-11-06 样例水工地区前轮复核回溯”节调用；本轮待验证修法不当成用户已验收案例。


**PA 草地标注按本版有效闭区收口。** 从每个有效草地闭区的真实身份、净面积、单位及同类原生母样生成应有 PA；与职责图位上实际可见的原生标注核差，再从表行反查源闭区。同一物理区多幅显示时量只计一次。园建页的多余草地小图例应撤，种植页应有的 PA 不能因此删掉。
