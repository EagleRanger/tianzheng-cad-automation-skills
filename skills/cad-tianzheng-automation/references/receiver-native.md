# 配置接收机的原生 CAD 环境

这些步骤供需要在 AutoCAD 或天正中处理原生对象的使用者。先完成包根的安装与离线检查，在干净的安装树上操作。配置和编译产物只保留在目标机器。

## 1. 准备软件及资源

本次编译验证使用 Windows、AutoCAD 2021 的 .NET Framework 接口和本地 C# 编译器。其他主版本先核对 API 和受支持的运行时，不能直接沿用这套 DLL。需要天正原生对象时，安装与 AutoCAD 对应的天正产品，并核对启动配置、ARX 目录和加载次序。

- Autodesk 的 `AcCoreMgd.dll`、`AcDbMgd.dll`、`AcMgd.dll` 从本机 AutoCAD 安装目录读取。
- 按项目准备真实图框、文字样式、字体与大字体、图例、打印机配置、CTB 和 DWG 的全部参照。自动读取 DWG 相对依赖的入口需要本机 ACadSharp 及相应依赖，可通过 `CAD_ACADSHARP_DLL` 指定实际 DLL。也可提供已核对的源图 SHA-256 和 `relative_dependencies` 清单。
- 保持接收端 CAD 的安全策略。只在本机批准的位置按现有加载策略使用本地编译组件。不得把他人的编译回执当成本机实测。

## 2. 准备配置

以下命令沿用根目录说明中的 `$dest` 和 `$cadSkill`。在安装树外复制模板。

```powershell
$tpl = Join-Path $dest "cad-dimension-annotation\scripts\grid_runtime\host.example.json"
$cfg = Join-Path $HOME "cad-skill-host.json"
Copy-Item -LiteralPath $tpl -Destination $cfg -Confirm
```

用实际的 `acad` 可执行文件、`arx` 目录、`profile` 名称和所需的 `modules` 列表替换示例。模板内 ARX 名称仅供核对。保留随包出印适配器的命令名 `CADSKILLPLOT`。

原生出印从当前副本读取与图号同名的窗口页面设置。页面设置须选用实际 PDF 设备，启用图纸打印样式，并配置本机可用的样式表。已有窗口记录能给出布局名称时沿用该名称。其他作业须在配置的 `plot_layouts` 中逐项填写图号与布局名称，例为 `{"P-01":"园建图","P-02":"园建图"}`。发现重名、缺布局、样式缺失或窗口冲突时先核原图。图号须适合作为本机文件名。

## 3. 仅编译，再本地安装

```powershell
$build = Join-Path $cadSkill "scripts\build_native.py"
python -B -X utf8 $build --host $cfg
# 核对编译结果后再写入干净的目标 Skill 目录
python -B -X utf8 $build --host $cfg --apply
python -B -X utf8 "$cadSkill\scripts\cad.py" doctor
```

默认仅在临时目录编译，两个命令都不启动 CAD。加 `--apply` 时写入本机的网格与返修、平面联排、种植、河名、字高、铺装、指北针及断面模块，并为各模块配套本地出印适配器、主机配置和校验记录。任一目标已存在时要求换用干净目录，避免覆盖已验证组件。原生模块要求的源文件及版本都来自同一个安装树。

## 4. 用受保护副本验证

先在本机测试图上核图层映射、命名窗口、实体、文字、尺寸样式和参照，再试保存、重开、同图窗出印及同版比对。网格标注按 `cad-dimension-annotation/scripts/grid_runtime/policy.json` 核对本项目图层约定。分幅与图种选择见[网格尺寸](<../../cad-dimension-annotation/references/grid-native.md>)。需要额外的会话端组件、图库或专业转换时，按[接收端指引](<../../cad-check-review/references/receiver-quickstart.md>)独立验证。

开发机已做本版源码编译与隔离安装检查。新接收机出印适配器还需在目标布局和设备上实测，旧项目的原生印件只说明原工程当时的配置。

### 断面与详图索引

`section-generate` 使用独立的断面组件。设计参数、实测点和母样须由项目提供。`section-index` 生成参数文件，实际改图需在已绑定的 V736 独立会话内加载编译得到的 `cad-check-review/scripts/section_native/SectionIndex.dll`。按作业分别使用 HLCADSECTIONINDEX、HLCADSECTIONRINGS、HLCADSECTIONORDER 或 HLCADINDEXPAPER。不要混用不同模式的参数。首次测试在独立副本完成，检查同版 DWG、独立重开与 PDF 印件。编译成功只证明源码可构建。
