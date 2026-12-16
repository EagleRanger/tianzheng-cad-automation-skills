---
name: tianzheng-planting-annotation
description: 在AutoCAD或天正中批改和核对绿化种植标注，按乔木组串线与灌草地被面积引出分别调用专项Skill，保持当前实测内容、正式样式、原生编辑及整项核验。排除普通园建尺寸。
---


实际CAD执行及施工图绘制/校审共用[执行优化 V3](<../cad-check-review/references/construction-drawing-workflow.md#lean-cad-execution-v3>)；首次接入或版本变化读该节，未变直接复用，项目只留差异。

实际新增或改绘CAD对象时，先调用[共用标准画法](<../cad-check-review/references/drafting-standard.md>)，复用用户既有施工图的道路、铺装、图层及专业样式；本项目已选且条件未变的样本直接沿用。只读检查、纯代码开发不因此启动绘图。

# 天正绿化种植标注入口

<!-- VIEWPORT-TEXT-20261216 -->
**视口所有标注**按纸面 4.0 mm 布置，紧凑时最低 3.5 mm。普通正文低于下限时重排。天正原生索引以 Height 3.5 为基准，圈内文字由天正自动适配，保留整圈和比例，不按小字放大。生成和返修均按真实视口和出图倍率换算，含底图及叠在图窗的纸空间引出。保存重开后用 [cad.py viewport-text](<../cad-tianzheng-automation/references/river-viewport.md>) 逐窗查显示子件，偏小或未核不通过全图字高。


### 乔木以树心邻近关系分组

同节点、同种同规格的近邻直接串注。树心和当地株距决定近邻，计数线保持简单并避开别组树心、串线。道路、广场、草地分区、视口和底图显隐都不参与成员划分，无需路网资料。文字、横托与引线的图面避让在合组以后做。保留真实种植点和总株数，原标注组数可以改变。用 `cad.py planting groups` 读树表试分，用 `cad.py planting-layout` 写入副本并复验。


## 既有种植图整批重标

同版已有乔木树组、计数线和单支双行地被，需联动重排时优先走 `cad.py planting-layout 实物关联.json --out 新目录`。本机用已构建的原生模块，输出独立副本与重开实印。不得手填候选点或为个别对象指定避让方向。先读[全组输入及印后检查](<../cad-tianzheng-automation/references/planting-layout.md>)。仅改既有标注，新增分组、合组与缺失标注另走对应专项。


绿化标注选位、写前和保存后逐幅核查均用[文字优先草坪或空地，引线与承托可跨园路和铺装](<../cad-check-review/references/joint-annotation-layout.md#绿化引出文字优先落草坪和空地>)。

按本次对象读下表的专项。批量落图先用 CAD 总入口 `cad.py planting write 作业.json` 校实际载荷；另存后用 `cad.py planting saved 作业.json --readback 原生读回.json --dwg 保存稿.dwg` 核受影响图幅。乔木查组端与同幅邻注，PA 查真锚、扭转后的实际字向和母样，地被重划核原范围内未舍入净量。[作业格式与原生提交](<references/planting-batch.md>)。

| 当前对象 | 必读入口 |
|---|---|
| 乔木名称/数量、成员串线、头尾自由引出、树图例中心 | [乔木组标注](<../cad-tree-group-annotation/SKILL.md>) |
| 灌木、草本、地被、水生、草坪的名称/面积及整体原生引出 | [灌草地被标注](<../tianzheng-groundcover-annotation/SKILL.md>) |
| 需联动坐标显示或苗木网格定位密度 | [坐标标注](<../tianzheng-coordinate-annotation/SKILL.md>) |
| 需联动标高符号/文字 | [标高标注](<../tianzheng-elevation-annotation/SKILL.md>) |

新种植与既有苗木标注共用植物对象身份。沿路新种乔木时，先确认种植控制线、起点、间距和两端是否各有一株，落块后以实际株位确定组员，再生成组内串线和自由外引，最后按实种对象和有效种植区编苗木表。已有种植图则从实际图块与净面积起步，按[苗木表实物计量](<../cad-quantity-table-review/SKILL.md#提概表的名称与标注>)核对标注与表。

共用控制链及意见沉淀见[标注控制](<../cad-check-review/references/annotation-control.md>)，源图/隔离副本与后台权限沿[cad-check-review](<../cad-check-review/SKILL.md>)。首次进入、类型变化或收到对应反例时读完整相关条款；同类型连续工作不逐组重读全历史。

在原机器计划/执行状态记录当前实际读取、规划/生成/自检入口及反例，不另建要求台账。方法来源存在、实际调用、后态合格和整项图面通过是不同证据；记录不得沿用已变化文件的旧指纹冒称当前回执。实际生成和读回均执行同类检查，不能只修一个离线测试函数。

品种、数量、面积、位置和分幅以本项目最后有效来源为准；正式原图提供样式，不能继承不符新稿的旧方案或旧统计。旧注成套替换，保护用户手改与已验底板/地被。乔木和灌草原生表达不同；样例园区乙1:200阈值、字号、35°及模板夹点不能自动套样例水工地区1:500。

当前没有合理位置或来源未知时只挂对应对象；其余授权独立工作继续。同类合批执行、自检和保存，完整大项回项目端统一验收，不逐对象等待放行。新增意见的原话留项目唯一清单，可复用规则回写上述对应类型Skill，旧相冲条款显式替代。
