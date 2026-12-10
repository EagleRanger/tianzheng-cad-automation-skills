# 接手 CAD 任务

先读用户给的图、圈注和要求，确认是看图、修改已有对象，还是新建标注。只在选择会改变实际操作时提问，例如“要改现有的标高数字，还是给这段弧新建圆心角？”。

| 用户任务 | 从这里开始 | 怎么判结果 |
|---|---|---|
| 看截图中拥挤的拐角 | 加载 `cad-drawing-visual-review`。按圈注中的文字、箭头、相邻线段定位，涉及角度再读 `cad-dimension-annotation` | 打开原始画面，报告实见位置。要修改时用对应 DWG 核原生对象，再对照同版局部图 |
| 取地形、叠正射、定位新底稿 | 加载 `cad-terrain-reference` | 用实际坐标、图层、工作平面和可辨同名点验证配准 |
| 描园路、补广场、补绿地、算节点工程量 | 加载 `cad-check-review`，按“描图”“填充”“工程量表”分别查询方法 | 依次核实路缘、交口和相邻场地，在已确认范围内反查未填区域，用同一 DWG 的原生量填表 |
| 改已有天正标高、文字 | 沿本机已绑定的会话，用 `cad_session_client.py describe native_annotation_update` 获取参数说明 | 读取实际句柄、布局、旧值。实改后核对象和保存结果，需审图时看同版图 |
| 给多段线新建尺寸 | 加载 `tianzheng-batch-polyline-dimension`，先用单图入口 Check。在包内查该专项的 `runtime/docs/portable-test.md` | ARC 核圆心角、LINE 核长度。Run 布置一次性加载后等待，按该配方在指定测试副本触发一次。成功依据看生成明细和原生对象 |
| 用户前台操作，同时要求 AI 在另一份图后台标注 | 先查目标机已验证的后台操作和已绑定的独立实例 | 2018 接收机报告已走通修改已有标注。后台新建角度仍待验证。双来源 V11 的已测业务为固定 LINE |

**找入口的命令。** 在项目根使用项目级 DSH 安装时，运行：

```powershell
$skills = Join-Path (Get-Location) '.dsh/skills'
python -X utf8 "$skills/cad-check-review/scripts/resolve_cad_method.py" --query "工程量表"
python -X utf8 "$skills/cad-check-review/runtime/cad_session_client.py" describe native_annotation_update
& "$skills/tianzheng-batch-polyline-dimension/runtime/scripts/Invoke-PortableCadTest.ps1" -Stage Check
```

这三行是可单独选择的只读入口。自定义安装目录时，以 Harness 实际加载的资源目录定位相邻 Skill。运行 portable 脚本使用 PowerShell 7.5+。

**读回执。** `offline_package_and_import` 表示包检查完成。`SESSION_UNBOUND` 表示需要绑定当前宿主。`ALREADY_SUBMITTED` 沿原 ID 查询。`EXPECTED_PROPERTY_CHANGED` 先重读对象。命令已开始而结果未知时，查原请求和已有产物。截图用于定位和图面校核，写入与尺寸数值以当前 DWG 的原生读回为准。

需要执行没有本机 release 的 CAD 命令，先按[2018 迁移测试与自动登记](<../runtime/MIGRATION_2018.md>)取实际入口，已有副本与登记按项复用。

**选择 CAD 版本。** 在总 Skill 目录运行以下命令。单一安装可省略年份，多安装时按项目指定年份或 acad.exe 完整路径。安装及方法索引可以先行。

```powershell
python scripts/cad.py host hosts
python scripts/cad.py host discover --backend 2018 --output machine.local.json
python scripts/cad.py host doctor --environment machine.local.json
```

自定义目录可用 `--acad-exe` 和 `--tianzheng-sys`。按报告补齐所选版本的 SDK、对应天正 ARX 和真实注册项后，再按项目运行。2015～2024 是此 .NET Framework 编译路线的候选范围，识别到宿主不等于验证过某个原生命令。2018 已有接收机旧派生的标高修改实证；该事实与本包当前实测分开。2025 起的新版 .NET 宿主可以列出，需对应的构建适配器。保留已验证的本机环境和模块，按同一 CAD、进程、文档及各命令实际结果结算。
