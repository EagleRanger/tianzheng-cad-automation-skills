# 先测试：一张隔离 DWG，少量 ARC/LINE

本包保留 15 个 Skill 和已有业务实现，附真实启动/监督模块与接收机测试入口。不含商业 CAD/天正、SDK、作者私有图纸、旧 READY 或凭据；本测试入口不自动安装、不自动保存图纸、不上传。建议解压到短且只含 ASCII 字符的路径，尤其是 AutoCAD 2018。

在本目录的上一级 `runtime` 用 PowerShell 7.5 或更新版运行：

```powershell
./scripts/Invoke-PortableCadTest.ps1
```

`PASS / offline_package_and_import` 表示包完整性与 PowerShell 模块可导入。结果中的 `native_dependency` 给出单图 V12 bundle 实际调用的 `LispFunction` 及对应模块路径。CAD 加载和原生运行另验。

1. 选择一张自有测试 DWG（建议简单、无缺失外部参照），用 CAD 的 LIST 获取 1–5 个模型空间轻量多段线句柄，至少有一段弧和一段直线。关闭查看原图的 CAD 后再启动隔离测试。偏移量按图纸单位和真实外侧选择，不照搬示例值。

   ```powershell
   $test = ./scripts/Invoke-PortableCadTest.ps1 -Stage Prepare -SourceDrawing 'C:\your-test.dwg' -SourceHandles '2A,2B' -Group ROAD -Offset 2
   ```

   Prepare 拷贝图纸、核对原件和副本 SHA-256、生成一次性测试输入和原生执行脚本。执行 [运行时构建](../README.md#构建与信任) 时使用该 CAD 版本匹配的 SDK。

2. 自己结束其他 CAD/天正任务，使用本机真实的天正启动快捷方式。Open 会启动可见窗口；如有平台选择，手动选已安装的版本。启动失败保留现场，不自动强杀或重跑。

   ```powershell
   ./scripts/Invoke-PortableCadTest.ps1 -Stage Open -RunDirectory $test.run -TianzhengShortcutPath 'C:\path\your-tianzheng.lnk' -ConfirmIsolatedDesktop
   ```

3. 在打开新 `cadtest-*.dwg` 的同一测试宿主验证 `(CXNATIVEPLACEMENTAUDITV2)` 返回带 `ARGUMENT_COUNT` 的列表。此探针不传业务参数，原生函数在访问图纸数据库前返回。已注册时直接使用。函数未注册时，在这一宿主中从可信位置 `NETLOAD` 本机构建的 `native_dependency.module_relative_path` 对应 DLL，再验证一次。保留全局安全检查。开始前确认该测试图未编辑。

4. 执行 `Run`。看到 `ARMED_AWAITING_TRIGGER` 后，在显示的 UTC 截止时间前，把控制台给出的**一条** `(load ...)` 粘贴到测试图所在 CAD 的命令行。然后查看 `Run` 结果及 `Review`。

   ```powershell
   ./scripts/Invoke-PortableCadTest.ps1 -Stage Run -RunDirectory $test.run -ConfirmWriteToTestCopy -WaitSeconds 300
   ./scripts/Invoke-PortableCadTest.ps1 -Stage Review -RunDirectory $test.run
   ```

   控制器核对本机 PID、启动时间、程序路径、窗口、图纸和脚本摘要，持互斥锁建立本次一次性标记。`Run` 输出待触发状态、截止时间及手动命令。在等候期间，可用另一个 PowerShell 调用 `Review` 读触发状态。CAD 确认图纸完整路径、`DBMOD=0`、范围句柄和原生函数注册后才领取标记并执行 V12。

   - `NATIVE_DEPENDENCY_MISSING_BEFORE_START` 表示原生依赖探针未通过，本次标记已废止。先在测试宿主排查加载与注册。依赖就绪后准备新的隔离测试。
   - `NOT_STARTED` 表示在等候期内未观察到有效领取。查看 `lifecycle.json`、`dialogs.jsonl`、`test-receipt.json` 和 CAD 的错误消息。
   - `STARTED_OUTCOME_UNVERIFIED_DO_NOT_RETRY` 表示 CAD 已领取，结果未明。先结算现有操作，保留回执。
   - `NATIVE_REPORT_AVAILABLE_REVIEW_REQUIRED` 表示报告可读。查看 `summary.tsv` 和 `details.tsv`，对照源段及新增对象句柄。

5. 用 LIST/属性核直线为原生线性标注、弧段为原生圆心角，并查看同一测试图的图面。V12 测试入口只处理所选多段线，无自动存盘。若需验证持久性，**另存为新的测试文件**再独立重开核对。

## 2018 接收侧已验收范围

2026-11-18 的 WorkBuddy 接收机报告记录了已适配 AutoCAD 2018 的 [V736 会话](../../../cad-check-review/runtime/README.md) 实机验证。`native_annotation_update` 走生产派发，已有标注的五个修改用例成功，两个前态不符用例写前拒绝。51 个操作验过 release 门，其余 50 个缺本机 release。该报告还记录了只读分幅与保护关闭。实际图面核验、后台新建圆心角及本候选包的 2018 单图 V12 重验仍待完成。

原项目 Exact-B 与项目 V8 派单保留源码，需要接收方对接本机工作流。[V11 双来源固定 LINE 通道](../../../cad-check-review/parallel-channel/README.md)属于另一个实验入口，要求外部 READY 签发和唯一领取链。上述三条路线各自使用实际宿主与验收证据。
