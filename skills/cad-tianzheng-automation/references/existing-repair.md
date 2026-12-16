# 旧标注原位返修

### 乔木以树心邻近关系分组

同节点、同种同规格的近邻直接串注。树心和当地株距决定近邻，计数线保持简单并避开别组树心、串线。道路、广场、草地分区、视口和底图显隐都不参与成员划分，无需路网资料。文字、横托与引线的图面避让在合组以后做。保留真实种植点和总株数，原标注组数可以改变。用 `cad.py planting groups` 读树表试分，用 `cad.py planting-layout` 写入副本并复验。


同一套已编译的 CAD 组件用于旧角尺与乔木引线。先用 `cad.py doctor` 查 existing_repair，再按请求范围准备作业。无需为单个项目编译代码，旧标注返修不应走从净底板生成全套尺寸的命令。底稿只读，执行会在新目录保留参照、原版实印、保存副本、另一宿主的实印与核验。

```text
python scripts/cad.py repair-existing --job 本次返修.json --out 新目录
python scripts/cad.py project-audit --execution 新目录/result/原图名_repaired.dwg
python scripts/cad.py repair-existing --replay 新目录/result.json
```

- 输入路径相对作业文件解析。用 角尺模板（工程侧资料） 或 乔木模板（工程侧资料）。`sha256` 是保存底稿的完整指纹。引用清单的 source_sha256 与之相同，relative_dependencies 按源目录相对路径逐项给出全部外参及图像 SHA。已有原生读取器可省略引用清单，让程序实查。sheets 取图内命名打印窗口的完整图号并排序，不填展示简称。
- 角尺可指定 ticks 句柄列表，或指定 tick_layers 同类图层。不要同时传。protect 排除明确不调整项。只处理实测两头对称退让、复制改名身份和规范实形都吻合的斜杠，已贴合保留，实心箭头等异型另核，疑似自定义块不得强改。不调整显示值与字位，不重绘轴线、路缘或地形。
- 乔木 labels 填获准调整的 TDbText 文字句柄，tree_scene 绑定现有 planting turns 的全组原生导出及其 SHA。按同版树心反查唯一串线、引线、锚点和真实文字，不能按最近文本猜测。barrier_layers 取需避让的可见园建、挡墙、压边等多段线图层，自动叠加本机道路策略中的中线、边和平台。程序按文字坐标轴小范围搜索三点、平面直段引线，保留原首点，折点、托端和文字等量移动。始终保持组端和各折角不小于 90°。无法确认成员、不同拓扑或需换组端时先按同类母样人工校核；不投机拼线。
- 结果是预编译批处理的证据，route 为 prebuilt_repair。地被五夹点双行仍按原正式会话命令。根据 result.json、recheck.json 和独立实印核验目标，区分原有未解问题与新增碰撞。REOPENED_FOR_REVIEW 仅表示可交审。CHECK_HOST_EXIT 保留内容证据并核宿主异常。NO_CHANGE 不发新稿。回放不启动 CAD，检查计划一致性与旧保护项。regression.json 是候选，独审或用户确认前不得当作标准模板。

本机已编译组件与编译时的 CAD SDK 绑定，其他机器应按目标 ABI 在安装阶段构建和验证，业务轮不得临时编译。

## 乔木就近合注、左右换侧

优先按整批 `cad.py planting-layout` 自动合注。原 `repair-existing` 局部合组仍可用已核实的文字、串线、规格与间距。左右换侧只改引出和文字位置。重开后核对所有树心、总株数、组端和文字压线。底图不控制乔木成员关系。


## 乔木串线与地被引线交叉

有绑定整图实物的植标返修作业，先在 `cad.py project-audit --execution 保存稿.dwg` 后接 `--planting-context 同版全树心输入.json`。以原底稿版本、全量图块的真实树心、重开后串线和引线核双端。看 `planting_review.groups`。原有串线与地被引线相交时优先复核地被；仅靠挪树名、改树组文字侧别不能消除。文字落在实测草地，且仅引线合规跨一条有据园路时可提示保留；候选仍需核空地、铺装、真实边和实印。

计算交叉时用原填充扣掉孔洞和树冠，在残余空地里找可向外出线的局部中心。靠近原位置不构成复用理由。未给方向时自动比较近处候选。单个对象可以用 fixed 保护，visible_auto 自动，visible_right、visible_left 约束托向，visible_right_down、visible_left_down 约束向下出线及托向。旧 same_area 和 exit_left、exit_right 只用作方向兼容，不授权从原树冠内硬拉。

草坪按 [草地单行与可见落点](<../../tianzheng-groundcover-annotation/SKILL.md#草地单行与可见落点>) 办。已有同版作业时，给 `--planting-options` 提供形如 `{"grass":["本版原双行文字句柄"],"directions":{}}` 的参数。先按实物核草地清单，避免仅凭品名批改其他物种。已处理的单行不可重复转换。共用校审入口只读，不自动写图。未证明空地用途、仅有极窄树冠夹缝或需穿冠的候选保留人工复看。
