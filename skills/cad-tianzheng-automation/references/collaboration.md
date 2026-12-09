# CAD 项目协作

项目原 Markdown 清单保存最新要求、当前 CAD 工序、版本和验收结果。管理维护范围与用户纠正，执行另存和自检，独审用同一保存版的实物与图面判断。退修直接回原执行；局部通过写回原计划；整批独审结束后再把结论回管理。多工序共享这份清单。

外部工具的固定版本、源码、发布包与安装说明由[配套 Skill 索引](<companion-skills.json>)维护。

## 首次接入

CAD 本体是「天正 CAD 制图自动化工作流套件」，总入口目录为 `skills/cad-tianzheng-automation`。接收机用交付方提供的整包，在解压根目录打开 `README.md`，按实际客户端用同目录的 `install.ps1` 安装总入口和各专项。若只收到本页或单个 Skill 目录，向交付方取整包。既有公开说明和旧版见 [CAD 本体仓库](https://github.com/EagleRanger/tianzheng-cad-automation-skills)及其 [v1.3.1 发布页](https://github.com/EagleRanger/tianzheng-cad-automation-skills/releases/tag/v1.3.1)。本轮版本以收到的本地交付包为准。配套索引里的两个仓库入口用于安装对话交接和项目治理。

1. 在实际原生客户端确认管理、执行、独审的对话身份。复制 `examples/collaboration-bindings.json` 到本地项目，由本项目填写三方有效 ID。已有 `CODEX_THREAD_ID` 时脚本使用当前原生对话身份。没有时，从官方客户端复制实际 ID 作为 `--actor`。
2. 把真实底图、图幅目录和起稿说明放入原项目。使用 `cad.py start-project --record` 指向已有原清单，或在缺少清单时初始化。
3. `cad.py collaboration plan --record <原清单.md> --node <节点> --plan-file <项目规格或计划.json> --commit` 将原计划写回同一清单。直接接受已有的出图规划规格、已组装计划或包含 `plan` 字段的 JSON。底图用项目内的路径和实际 SHA-256。用 `collaboration status --record <原清单.md> --node <节点>` 查当前工序、按角色待办、依赖未齐项、活动返修和已核证据。

同项目有多个执行分稿时，在原计划上用 `workstream` 标明分稿，把主线执行 ID 填在 `execution`，其余在 `execution_workstreams` 用同名键登记，如 `{"dimensions":"原尺寸分稿执行对话ID"}`。独审仍用同一 `review`。送审和退修跟随产出当前保存版的步骤，已有 `writer_thread_id` 时须与登记一致。使用已部署共享队列登记分稿时，同时传项目的 `--bindings`。

### 用一张底图演练到待发送

以下在总 Skill 目录的独立 PowerShell 中运行。角色 ID 和目录核定回执均为随包样例，使用临时清单。运行环境应没有 `CODEX_THREAD_ID`，本例也不会调用发送工具。实际项目使用本人的角色绑定、已核原底图和实际目录核定记录。

```powershell
if ($env:CODEX_THREAD_ID) { throw '隔离演练请在独立 PowerShell 运行。真实项目使用当前对话身份。' }
$cad = (Resolve-Path 'scripts/cad.py').Path
$cadTrial = Join-Path ([IO.Path]::GetTempPath()) ("cad-onboarding-" + [guid]::NewGuid())
$evidence = Join-Path $cadTrial 'evidence'
New-Item -ItemType Directory -Path $evidence | Out-Null
$record = Join-Path $cadTrial '工作清单.md'
$bindings = Join-Path $cadTrial 'bindings.json'
Copy-Item examples/sample-base.dxf $cadTrial
Copy-Item examples/brief-receipt.json $evidence
$roles = @{
    management = '00000000-0000-4000-a000-000000000001'
    execution  = '00000000-0000-4000-a000-000000000002'
    review     = '00000000-0000-4000-a000-000000000003'
}
$roles | ConvertTo-Json | Set-Content -Encoding UTF8 $bindings
python -B -X utf8 $cad start-project --record $record
$projectArgs = @('--record', $record, '--node', '园路示例')
$plan = python -B -X utf8 $cad collaboration plan @projectArgs --plan-file examples/project.json --commit | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or -not $plan.committed) { throw '计划未写入。' }
$state = python -B -X utf8 $cad collaboration status @projectArgs | ConvertFrom-Json
$state.current | Select-Object id, owner, state

# 首步 brief 是管理核定范围和图纸目录。提交该步的原回执再派执行。
$completion = Join-Path $evidence 'brief-completion.json'
@{
    step = $state.current.id
    for_step = $state.current.for_step
    path = 'evidence/brief-receipt.json'
    receipt_fields = @{
        receipt_match = @{ status = 'CATALOG_READY' }
        input_field = 'input'
        version_field = 'sha256'
    }
} | ConvertTo-Json -Depth 6 | Set-Content -Encoding UTF8 $completion
$settled = python -B -X utf8 $cad collaboration plan @projectArgs --completion $completion --commit --bindings $bindings --actor $roles.management | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or -not $settled.committed) { throw '目录核定回执未写入。' }

$state = python -B -X utf8 $cad collaboration status @projectArgs | ConvertFrom-Json
$draw = $state.by_role.execution | Where-Object { $_.state -in 'ready', 'bind_receipt' } | Select-Object -First 1
$eventFile = Join-Path $evidence 'first-event.json'
@{
    event = 'business_request'
    step = $draw.id
    body = '按样例目录与底图核定原生基础图，本次只预演交接。'
} | ConvertTo-Json | Set-Content -Encoding UTF8 $eventFile
$prepared = python -B -X utf8 $cad collaboration prepare @projectArgs --bindings $bindings --actor $roles.management --event $eventFile --output $evidence | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $prepared.state -ne 'prepared_unsent') { throw '交接原包未生成。' }
$prepared | Select-Object state, id, target
python -B -X utf8 $cad collaboration inspect @projectArgs --bindings $bindings --actor $roles.execution --packet $prepared.packet
```

预期依次读到 `brief / management / bind_receipt`、`prepared_unsent`、`verified_current_input`。最后的 `delivery_confirmed` 为 `false`。实际项目结算 `brief` 时，先在原清单核定图号、来源和角色，再指向本项目实际回执。结算使用当前 `status.current.for_step`、项目内原回执路径及该回执的真实状态和版本字段。

## 从原清单派单

在原项目的交接证据目录保存本次要求的 JSON。普通派单含 `event`、`step`、`body`，例如 `{"event":"business_request","step":"本次待执行的工序ID","body":"原要求及允许范围"}`。工序 ID 从 `status` 的实际当前任务读取。同版纠正可附 `version`、`changes`、`requires` 或 `replyTo`，保留原对象 ID 和依赖。

运行 `cad.py collaboration prepare --record <原清单.md> --node <节点> --bindings <项目绑定.json> --event <本次要求.json> --output <现有证据目录>`。检查 `prepared_unsent`、实际目标 ID、版本和稳定原包号。同内容再次准备会得到 `reconcile_original`。先查原消息或原回执，未知发送结果时沿原号核实。

已部署共享队列的项目，可以在原发件对话调用 `cad.py collaboration queue --entry <现有handoff_queue.cjs> --packet <原包.json> --record <原清单.md> --node <节点>`，然后按原队列返回的 `native_send_args` 在官方客户端发送。查看或办理其他原队列动作时，显式传该实现及其原命令，例如 `collaboration queue --entry <现有handoff_queue.cjs> -- agenda`。原队列决定顺序和回执。

单独安装 [codex-chat-handoff v1.0.0](https://github.com/EagleRanger/codex-project-reasoning-loop/releases/tag/handoff-v1.0.0) 的项目，可以使用它的私有本地账本，账本路径由接收方配置。使用 Node 24。运行 `cad.py collaboration handoff --entry <已安装的scripts/handoff.cjs> --ledger <本项目独立SQLite文件绝对路径> --bindings <项目绑定.json> --packet <原包.json> --record <原清单.md> --node <节点>`。三方沿同一新账本，逻辑角色为 `management`、`execution`、`review`。CAD 稳定原号作为外部 `add.key`，登记命令核实绑定、当前工序和保存版。首次登记返回 `registered_unsent`。沿该回执的 `native_send_args` 发送一次，正文包含外部原号和指纹。重复登记返回 `reconcile_original`，依据外部原号查询原单及已有原生消息。

外部账本的收件和开工由目标对话办理。收到原生消息后，先用 `collaboration inspect --packet <原包.json> --record <原清单.md> --node <节点> --bindings <项目绑定.json>` 核当前 CAD 工序。再沿发布版 `node <scripts/handoff.cjs> receive <账本> <本人角色> <输入.json>` 提交该外部 `id`、`digest` 和真实原生收件位置 `evidence`。原工作安全收口后按外部接口 `take`，首次实操后 `started`，依 CAD 同版实物和原清单证据 `done`。若结论为 `rework`，执行修后重新向同一独审送件，按新保存版准备新原包，用 `collaboration handoff --previous <已退修的外部原号>` 登记新件。原独审结算复审后，从原清单恢复其余工序。

没有配置交接账本时，可使用 `prepare` 返回的 `native_send_args` 由获准的原发件角色调用官方原生发件入口，或通过已授权的交接渠道把同一原包交给准确目标对话。发送后从官方记录核原号、版本、发送者和目标消息。收件方核自己确实打开同一件并确认实际状态。发、收和开工各有自己的依据。项目保留原生消息位置或外部实收回执，CLI 可核对其绑定字段。

## 反馈、退修与恢复

- 执行保存和自检后，用本工序已有的 JSON 回执写回原计划。先从 `status` 取当前 `for_step`，结算描述包含 `step`、`for_step` 和项目内原回执 `path`。已有在途命令保留其 `request_id`。原组装计划若仍待绑定回执字段，则同步提供原状态判据和版本、输入、产物字段的 `receipt_fields`。
- 由该工序的原角色运行 `cad.py collaboration plan --record <原清单.md> --node <节点> --bindings <项目绑定.json> --completion <结算描述.json> --commit`。已有当前原生 `CODEX_THREAD_ID` 时直接使用该身份。普通终端没有该变量时，加 `--actor <本人实际对话ID>`。命令读取实际回执及受约束的实物文件，验证同版后，在同一 Markdown 清单原子写入。再次运行 `status` 得到新的待办和版本。
- 执行送审事件为 `execution_result`，绑定当前独审工序、实际候选 `saved: {"path":"…","sha256":"…"}`、同版图证 `views`（同形数组）及 `unit` 的 `self_check`、`open_in_scope`。原独审按可独立验收的图位结算。存在需先完成的本图位工作时，执行先完成关联改动。
- 独审按原回执提交 `pass` 或 `revise`。原计划会对图位退修生成修订和复审步骤，保留返回点，经同版复审后重接被影响的原步骤。`review_defect` 带原检查 ID、应有状态和实际偏差，交还原执行；局部通过在原清单结算。整批完成后才准备 `review_complete`，并提供 `result_scope: "batch"`。
- 管理收到用户同版图位纠正时，运行 `cad.py collaboration plan --record <原清单.md> --node <节点> --bindings <项目绑定.json> --change <纠正.json> --commit`。没有当前原生 `CODEX_THREAD_ID` 时，加 `--actor <管理的实际对话ID>`。纠正文件至少包含 `task_id`、稳定 `request_id`、`sheet_codes` 和原 `instruction`。如果新意见替代仍开放的整项修订，加 `replaces` 指向 `status.open_repairs` 中的原修订 ID，图号应覆盖该原修订。原任务当前在途时先结算该批执行证据。
- 原队列用户按 `collaboration checkpoint --record <原清单.md> --node <节点> --step <原步骤> --resume <恢复位置>` 输出当前原步骤、版本和依赖，再随原逻辑 `take-insert`、`done` 和 `returned`。便携环境可同样保留断点，从 `status` 读取复审后的真实返回步骤及新版产物。

`collaboration observe` 用于校验既有回证和原号关联。记录包含 `id`、`version`、`source`、`target`、实际操作方 `actor`、`native_item`、`excerpt` 和阶段 `stage`。可按 `sent`、`received`、`started`、`submitted`、`reviewed`、`returned` 保留既有受理凭据，每次用 `--previous` 引用前一阶段的输出。后续业务状态还需 `step`、`artifacts` 和原清单的已结算回执。手动录入的原生回读由实际操作者对照官方客户端，工具输出明确标出其验证边界。普通离线演练、文件变动时间和聊天中的自述都不证明已投递或开工。
