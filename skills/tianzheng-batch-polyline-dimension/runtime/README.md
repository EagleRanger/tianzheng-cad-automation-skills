# Tianzheng native dimension runtime sources

总包版本为 `1.4.0-internal.1`，原生模块构建表版本为 `1.2.0`。`V12` 是单图测试 bundle 的实现版本，Exact-B `V4` 是原独立传输库的版本。完整批量命令成熟度为 `VALIDATION_CANDIDATE`。

[单图测试入口](docs/portable-test.md)包含监督启动、当前机器的图纸及进程绑定、真实串行锁和一次性领取。装载所需 .NET 函数后，`Run` 武装测试并等待人工触发。原项目 Exact-B / V8 编排另需接收方真实治理输入。

本目录补齐已有原生 ARC/LINE 标注、布局公式/规划、特殊文字恢复、原生读写、精确 owner 传输和构建源。不是任意 DWG 一键全自动成品，也不继承作者电脑的运行权限。

成熟度保持不变：完整命令包是 `VALIDATION_CANDIDATE`；特殊文字子链只有原底板 3/3 证据；精确 B 通道只有限定混合 ARC/LINE 功能验证。跨结构 DWG、新机加载、整图视觉、保存重开与完整连续三次均未由本包证明。

## 文件与真实执行入口

`public-runtime-manifest.json` 的 `files` 记录运行时文件相对路径及 SHA-256。`public-runtime-receipt.json` 记录本次离线检查。`config/public_module_builds.json` 记录 8 个自有模块的源码与构建依赖，区分 `CommandMethod` 与 `LispFunction`，并通过 `lisp_consumers.portable_single_drawing_v12` 绑定单图 V12 调用的 `CXNATIVEPLACEMENTAUDITV2` 和现有 `native_generation_target` 模块。

| 能力 | 已附公开路径 | 接入边界 |
| --- | --- | --- |
| 运行时 ledger→原生 ARC/LINE batch | `scripts/compile_selected_typed_segment_batch.py`、`scripts/tdimarc_native_full_batch.lsp` | 使用接收方当前几何、隔离副本和 scope，不固化作者目标。 |
| 普通布局规划 | `scripts/plan_typed_dimension_quantified_common_band.py`、`scripts/annotation_layout_formula.py`、`config/annotation_vector_layout_formula_v2.json` | 文字高 H、源宽、拓扑和原生夹点来自本次实测。 |
| 特殊文字 grip4 | `scripts/plan_special_text_peer_normal_restore_v2.py`、`scripts/invoke_special_text_peer_normal_restore_observed_v4.ps1` | 原 controller 保留单 acad 门和原生回读；不是双窗口通用控制器。planner 的 WCS DX/DY 不重算。 |
| 精确 B 传输 | `scripts/cad_exact_b_focus_independent_transport_v4.ps1` 及同目录 V1/V2/V3 helpers、`reports/cad_multi_window_interface_research/` 实际依赖源 | 函数库完整；不导入就自动执行。真实 READY/claim/lease、A/B owner、scope/manifest/hash 和受限 worker 必须接收方绑定。focus 仅观察，不夺焦点。 |
| 原登记完整工作流 | `reference/project-orchestration/scripts/invoke_selected_typed_dimension_workflow.ps1` → 同区 `invoke_selected_typed_dimension_batch.ps1`、`invoke_selected_typed_dimension_layout_stage.ps1`，共享脚本按实际映射定位 | 保留完整已开发控制链，项目根与跨文件路径已映射；其原项目治理输入须对接接收方自己的合同，不能跳过 guard。不是开箱即用默认入口。 |
| 原逐源部分收敛 controller | `reference/project-orchestration/scripts/invoke_selected_typed_dimension_polyline_controller.ps1` | 已通过子集冻结、仅失败子集处理；仍保留原 scope/owner/未保存与验收门。 |
| 候选完整语义/布局组合 | `reference/project-orchestration/scripts/invoke_clean_full_generation_semantic_probe_v30.ps1`、`invoke_composed_layout_continuation_v33.ps1`、`invoke_post_ordinary_rescue_audit_visual_v35.ps1` 及各 trusted wrapper | 仅候选源码，不因文件齐全升级成熟度。 |
| V25/V27/V40 及 full-scope 候选构建参考 | `scripts/build_targeted_confirm_arc_dimension_positive_v40.ps1`、`scripts/build_full_scope_runtime_ordinary_v1.ps1` 和同级 `assert_*_semantics.ps1` | 为历史算法复现与离线合成构建保留，属于非默认参考入口。V40 中 `CXNATIVEPLACEMENTMOVEGRIP0V1` 等 `LispFunction` 需由相应模块注册。实际 CAD 调用需有本次有效 scope、相应依赖和验收依据。 |

`reference/project-orchestration` 是原项目编排/治理源，不是删掉执行层。其脚本能定位已附源码；原 Loop/current 状态和作者任务登记不克隆。接收 AI 应复用业务与控制代码，将原治理接口接到本地等价的真实 scope/hash/owner/回执合同；不得删门或把静态模板填成假 READY/PASS。原 10/28 两目标恢复 harness 依赖旧 run 的已验候选/恢复数据，没有作为新图通用准备器收录。10/29 已失败 B-document bridge V4 也不是默认路径。

## 依赖与接收方配置

- Windows x64、PowerShell 7（脚本使用 `ConvertFrom-Json -DateKind String`，需对应版本支持）。`CAD_POWERSHELL` 指定实际完整路径；未设置时使用标准 `Program Files/PowerShell/7/pwsh.exe`。OwnHelperJob 保留实际 executable 的精确比较。
- Python 3：`CAD_PYTHON` 或当前 `python.exe` 应用路径。编译器/规划器多数只用标准库；截图/ROI/栅格审计另需 NumPy、Pillow。本包不携带这些库，不声称未验证的版本锁定。
- Windows 自带 .NET Framework 4.x 的 `csc/cvtres`、系统签名和 WPF 组件；受限编译保留原 kernel Job 资源/子进程/时间/输出及清理门。
- 已安装、合法匹配的 AutoCAD .NET SDK `acmgd/acdbmgd/accoremgd` 和本机天正运行环境（原验证为 AutoCAD 2021 / T20 V10）。商业 SDK/ARX、天正与 AutoCAD 本体均不分发；版本适配需接收方实测。

`config` 中 7 个公共策略/注册模板保留必要字段、阈值、动作和拒绝约束，作者历史证据/身份已移除。`templates/*.template` 只是输入结构：实际 receiver runtime/source admission、owner PID/start/image/HWND、当前 DWG hash、scope、manifest、READY/claim 和串行 lease 必须在接收方授权运行中重新建立。缺失时正确结果是 `NOT_CONFIGURED`/停止，不是绕过检查。

## 构建与信任

```powershell
python scripts/build_public_modules.py --sdk '<实际 AutoCAD SDK 目录>'
```

这是标准编译，不是安全沙箱；不加载 DLL、不启动 CAD、不登记身份、不创建 READY。结果只证明本机编译；将返回的本机 `config/receiver_build_manifest.json` SHA-256 从可信构建过程保存到 `CAD_BUILD_MANIFEST_SHA256`。精确 B 不再写死作者旧 DLL hash，但仍核验该 pin、模块 hash 与绑定源码 hash。manifest 或源码改变即拒绝。已有输出或清单不覆盖，失败保留已构建子集供核对，不自动清理或重试。

原 `scripts/build_public_modules.ps1` 和资源边界研究封装继续保留为可选路线，其解释器进程身份及辅助进程观察可能在不同环境下拒绝；不绕过其失败门，不把标准编译的成功宣称为资源隔离验证。只有明确选择原路线且成功回执、源/引用/产物 hash 与已清空 Job 均匹配时，其 `-ReuseExistingVerifiedModules` 才能复用成功子集。

新机编译产物不得冒用原 DLL 哈希；`CommandMethod`/`LispFunction` 源码存在和编译通过都不证明 CAD 已加载/注册。源图 admission 另需 `CAD_SOURCE_ADMISSION_SHA256`，与构建信任分开。

## 离线检查

```text
python -B tests/run_offline_tests.py
pwsh -NoProfile -File ./tests/test_packaged_dimension_builders.ps1
```

Python 套件执行原有 20 个断言案例，包括 ledger 10、公共带几何 6、语义 4。PowerShell 套件验证单图 V12 的声明函数与实际 bundle 一致，并用合成任务走 V25/V27/V40、full-scope 及打包入口。两套测试仅处理源码和离线样例，原生回读及相应验收留给接收方实机。

## 构建表 1.2.0 收录的补充源码

[数组式原生对象模块与布局策略](docs/native-annotation-job.md)作为已有源码的公开迁移整理附入；批量命令成熟度和各模块实机验证范围不因家族扩充而提升。
