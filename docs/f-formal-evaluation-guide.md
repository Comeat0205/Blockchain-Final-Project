# TraceRAG 正式对照实验交接

F 在自己的电脑部署独立 Eval，已完成两种正式对照协议。A 负责后端与系统集成排错，已对交付包离线复算及核对回执。已验收配置、结果与待归档补件见[正式对照实验](final-acceptance.md#正式对照实验)。此前三题真实冒烟单独保留。

以下步骤供独立复现，PowerShell 以仓库根目录为工作目录。新运行前确认修复版本、回归、数据及人工签核、模型和预算，使用独立运行编号与输出目录。核对已交付结果时，可直接用交付包逐题预测离线复算。

## 1. 同步并冻结代码和数据

```powershell
# 首次获取仓库时执行。已有仓库从 git status 开始。
git clone https://github.com/Comeat0205/Blockchain-Final-Project.git TraceRAG
Set-Location -LiteralPath 'TraceRAG'
git status --short --branch
git remote get-url origin
git fetch origin
git switch main
git merge --ff-only origin/main
git rev-parse HEAD
```

已有克隆先保留本地改动和 `runtime/`。若 `origin` 指向个人 Fork，使用团队远端核对主线；无法快进时保留已有工作，使用干净克隆或找 A 核对。在[团队 Pull Requests](https://github.com/Comeat0205/Blockchain-Final-Project/pulls) 找到 C 和 F 的**后续修复 PR**，确认已合入团队 `main`。F 最初的 PR #12 已合并，但不代表后续修复就绪。对每个修复使用实际落入 main 的 SHA，squash 合并时使用 squash 后的提交。

```powershell
$fix = Read-Host '输入修复 PR 合入团队 main 的提交 SHA'
git merge-base --is-ancestor $fix origin/main
if ($LASTEXITCODE -ne 0) { throw '未确认该修复进入团队 main' }
```

确认 C 对办公室房间号和两跳证据有回归覆盖，包括两条东楼301室、三条西楼202室及断链弃答案例。确认 F 的复验校验、等价答案评分、重复用例处理、证据指标和故障分类已通过回归。冻结 Git 提交、数据集指纹、人工签核、41 个 case_id 的顺序、模型与端点、K 值和预算。签核若改变了数据规模，确认新范围后再更新命令和预算。

## 2. 从零安装依赖

安装 Git、Python 3.10 和 Docker Desktop。使用 Linux 容器及支持 `!override` 的 Compose 2.24.4 或更新版本。部署使用 Fabric 2.5.12，Go 在固定的构建容器中运行。正式评测无需安装前端或本机 Go。

```powershell
docker info --format '{{.OSType}}'
docker compose version
py -3.10 --version
if (!(Test-Path 'runtime/.hipporag-venv/Scripts/python.exe')) {
    py -3.10 -m venv runtime/.hipporag-venv
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.10 虚拟环境创建失败' }
}
if (!(Test-Path 'runtime/.hipporag-upstream/.git')) {
    git clone https://github.com/OSU-NLP-Group/HippoRAG.git runtime/.hipporag-upstream
    if ($LASTEXITCODE -ne 0) { throw 'HippoRAG 克隆失败' }
}
git -C runtime/.hipporag-upstream checkout --detach d5c8329422e0a0b834a15874545cb6a74b4f9b26
if ($LASTEXITCODE -ne 0) { throw 'HippoRAG 固定版本检出失败' }

Remove-Item Env:PYTHONUTF8 -ErrorAction SilentlyContinue
$env:PYTHONIOENCODING = 'utf-8'
$py = '.\runtime\.hipporag-venv\Scripts\python.exe'
$deps = @(
    '-r', 'apps/backend/requirements.txt',
    '-r', 'services/knowledge_service/indexing/requirements.txt',
    '-r', 'services/knowledge_service/retrieval/requirements.txt',
    '-r', 'experiments/requirements.txt',
    '-r', 'tests/requirements.txt'
)
& $py -m pip install -e runtime/.hipporag-upstream @deps
if ($LASTEXITCODE -ne 0) { throw '依赖安装失败' }
& $py -m pip check
if ($LASTEXITCODE -ne 0) { throw '检查依赖冲突' }
& $py -B -c "import importlib.metadata as m; print({p:m.version(p) for p in ('hipporag','openai')})"
```

已验收的环境是 Python 3.10、上述提交的 HippoRAG 2.0.0a5 和 OpenAI SDK 3.76.1。没有 `py` 启动器时，用本机对应的 Python 3.10 命令创建同位置 venv。带中文的路径下，`PYTHONUTF8=1` 曾造成 Python 3.10 无法读取 editable 安装的路径文件；用 `PYTHONIOENCODING` 设置输出编码。

F 的基线会检查上游提交及工作区。若 `git status` **仅**显示 editable 安装生成的 `src/hipporag.egg-info/`，可精确地在这个本地克隆排除它。遇到任何源码改动或其他文件，先核对来源。

```powershell
git -C runtime/.hipporag-upstream status --porcelain
$exclude = 'runtime/.hipporag-upstream/.git/info/exclude'
$entry = '/src/hipporag.egg-info/'
if (!(Select-String -LiteralPath $exclude -SimpleMatch -Pattern $entry -Quiet)) {
    Add-Content -LiteralPath $exclude -Value $entry -Encoding ascii
}
git -C runtime/.hipporag-upstream status --porcelain

& $py -B -m unittest discover -s experiments/tests -v
if ($LASTEXITCODE -ne 0) { throw 'F 离线测试失败' }
& $py -B -m unittest discover -s tests -p test_contracts.py -v
if ($LASTEXITCODE -ne 0) { throw '共享契约测试失败' }
& $py -B -m experiments.evaluation.run replay --help
& $py -B -m experiments.evaluation.run run --help
& $py -B -m experiments.evaluation.compare --help
```

## 3. 申请及配置百炼密钥

用自己或团队授权的阿里云账号开通百炼。在有权限的地域和业务空间创建 F 专用 API Key；无权限时请业务空间管理员授权。确认计费方案允许应用后端和自动化脚本请求，且密钥有权调用聊天与向量模型。使用控制台给出的同一地域、业务空间和计费方案下的 OpenAI 兼容端点。[百炼 API Key 申请与配置](https://help.aliyun.com/zh/model-studio/get-api-key) · [兼容端点与计费方案](https://help.aliyun.com/zh/model-studio/base-url)

```powershell
$cfg = 'runtime/hipporag.bailian.json'
if (!(Test-Path -LiteralPath $cfg)) {
    Copy-Item 'apps/backend/hipporag.bailian.example.json' $cfg
}
```

在本地 JSON 中，将 `llm_base_url` 和 `embedding_base_url` 的占位地址改为授权的 HTTPS Base URL，路径到 `/compatible-mode/v1`。此前演示和三题冒烟使用 `qwen-flash`，F 的正式运行使用 `qwen3.8-flash`，两者均配合 `qwen3.7-text-embedding`。早期联调验证向量为 1024 维。保留模板的固定上游提交、`utf8-v1` 和原有字段，三种方法使用同一组实验模型。更换模型或端点后需重新校验小样本、预算和缓存身份。

**后端窗口和评测窗口各执行一次**。两种基线直接访问模型，TraceRAG 经后端访问。

```powershell
if (!$env:OPENAI_API_KEY) {
    $key = Read-Host '输入 F 获授权的百炼 API Key' -AsSecureString
    $env:OPENAI_API_KEY = ([PSCredential]::new('bailian', $key)).GetNetworkCredential().Password
    Remove-Variable key
}
Remove-Item Env:OPENAI_LOG -ErrorAction SilentlyContinue
```

密钥留在授权本地进程中。共享日志和配置前遮盖工作空间标识及凭据，勿在聊天中发送或回显环境变量。

## 4. 启动独立 Eval 并预检

在配好密钥的后端窗口首次运行：

```powershell
& '.\infrastructure\local-integration.ps1' -Profile Eval -Action Start -Mode Full -ModelConfig 'runtime/hipporag.bailian.json'
```

脚本启动 `tracerag-eval` 独立 Fabric 和真实 `create_full_app`。默认后端 `127.0.0.1:8002`、私有网关 `127.0.0.1:8281`、运行目录 `runtime/eval`。脚本生成并读取本地网关令牌。Fabric 已运行时将 `Start` 换为 `Backend`。若后端端口冲突，在启动和检查命令都传入同一个 `-BackendPort`，并更新客户端基址。Eval 专用于 F 的实验。

另开评测窗口，按上节配置密钥，执行下列命令。后续命令沿用该窗口的变量和函数。

```powershell
Remove-Item Env:PYTHONUTF8 -ErrorAction SilentlyContinue
$env:PYTHONIOENCODING = 'utf-8'
$env:TRACERAG_BACKEND_URL = 'http://127.0.0.1:8002'
$py = '.\runtime\.hipporag-venv\Scripts\python.exe'
$cfg = 'runtime/hipporag.bailian.json'
$runId = [Guid]::NewGuid().ToString('N').Substring(0, 12)

function Invoke-FModule {
    & $script:py -B -m @args
    if ($LASTEXITCODE -ne 0) { throw "命令失败，退出码 $LASTEXITCODE。先检查产物和日志。" }
}

function Get-EmptyEvalRevision {
    $json = Invoke-FModule experiments.evaluation.run preflight --base-url $env:TRACERAG_BACKEND_URL
    $state = $json | Out-String | ConvertFrom-Json
    if ($state.health.body.mode -ne 'fabric' -or
        $state.health.headers.'x-tracerag-retrieval-mode' -ne 'hipporag' -or
        $state.health.headers.'x-tracerag-generation-mode' -ne 'bailian' -or
        $state.documents.mode -ne 'fabric' -or @($state.documents.items).Count -ne 0) {
        throw '真实模式不匹配或 Eval 有活跃文档，停止写入。'
    }
    return $state.documents.ledger_revision
}

& '.\infrastructure\local-integration.ps1' -Profile Eval -Action Check -Mode Full
$start = Get-EmptyEvalRevision
"Eval 实际修订号 $start，有效文档数 0"
```

`TRACERAG_BACKEND_URL` 只填 origin，客户端会拼接 `/api/v1`。预检核验模式与有效视图，小样本再验证真实模型请求。回放期间保证独占写入。命名空间解决 ID 冲突，语料隔离来自专用账本和运行目录。

## 5. 三题真实冒烟与正式事件回放

小样本预算确认后，用仓库的三条版本事件和三条 QA 验证整条链路。预期为 V1 周五、V2 周日、撤销后正常弃答。检查真实回执和引用复验，保留原始输出及评分。例如，原始 HippoRAG 如果答 `Friday.`，语义与「周五」等价，严格中文 EM 则可能不匹配。

```powershell
$smoke = "runtime/evaluation/smoke-$runId"
$sample = @('--dataset', 'datasets/samples', '--base-url', $env:TRACERAG_BACKEND_URL)
$smokeRun = $sample + @('--config', $cfg, '--top-k', '2', '--cache', "$smoke/baselines", '--view', 'active')
$sampleStart = Get-EmptyEvalRevision
Invoke-FModule experiments.evaluation.run replay @sample --isolated-environment tracerag-eval --namespace "fs$runId" --output "$smoke/replay"
Invoke-FModule experiments.evaluation.run run @smokeRun --method tracerag --revision-map "$smoke/replay/revision_map.json" --output "$smoke/tracerag"
Invoke-FModule experiments.evaluation.run run @smokeRun --method dense --output "$smoke/dense"
Invoke-FModule experiments.evaluation.run run @smokeRun --method hipporag --output "$smoke/hipporag"
Invoke-FModule experiments.evaluation.compare --protocol active --runs "$smoke/tracerag" "$smoke/dense" "$smoke/hipporag" --output "$smoke/compare-active"
Get-EmptyEvalRevision
```

检查 `$smoke/replay/revision_map.json` 中的三笔真实写入、两条有效版本问答，以及三种方法的预测与故障统计。样例最后一条事件撤销测试文档，历史保留。当前 CLI 的 `--limit` 只截取 QA 前缀，传入正式数据集的回放仍会执行全部事件。使用样例目录控制冒烟成本。

**正式回放前再次确认修复、标注和预算。** 固定 23 条事件和 41 条 QA，然后读取此刻实际账本起点。若已运行过同名实验，为下一轮选择新的输出目录与命名空间，并按恢复流程核对账本。

```powershell
$formal = "runtime/evaluation/formal-$runId"
$data = 'datasets/versioned'
$formalArgs = @('--dataset', $data, '--base-url', $env:TRACERAG_BACKEND_URL)
$runArgs = $formalArgs + @('--config', $cfg, '--top-k', '5', '--cache', "$formal/baselines")
Invoke-FModule experiments.evaluation.run validate --dataset $data
$formalStart = Get-EmptyEvalRevision
Invoke-FModule experiments.evaluation.run replay @formalArgs --isolated-environment tracerag-eval --namespace "ff$runId" --output "$formal/replay"

$revisionMap = "$formal/replay/revision_map.json"
$mapping = Get-Content -Raw -Encoding UTF8 -LiteralPath $revisionMap | ConvertFrom-Json
if (!$mapping.complete -or @($mapping.events).Count -ne 23 -or
    $mapping.logical_to_actual.'0' -ne $formalStart) {
    throw '事件数、回放完成状态或账本起点不一致'
}
for ($i = 1; $i -le 23; $i++) {
    $entry = $mapping.events[$i - 1]
    $actual = $mapping.logical_to_actual.PSObject.Properties[[string]$i].Value
    if ($entry.logical_revision -ne $i -or $entry.actual_revision -ne $actual -or
        $actual -ne ($formalStart + $i) -or $entry.receipt.mode -ne 'fabric' -or
        $entry.receipt.event.revision -ne $actual -or $entry.receipt.event.tx_id -notmatch '^[0-9a-f]{64}$') {
        throw "逻辑修订号 $i 对应的真实回执或映射不一致"
    }
}
```

逻辑 R0 是本轮回放前的账本快照，数值由实际预检与回执确定。之后按映射定位真实修订号。若不连续或检测到并发写入，保留记录并停止。

## 6. 完整 41 题的两种对照协议

F PR #14 后的 CLI 支持 `--evidence-labels <路径>`。若正式报告需要最小充分证据及多跳完整率，人工签核相关补充标注并冻结后，将这个参数及同一个文件路径加入下文 `$runArgs`，三个方法和两组协议统一使用。仓库中的 [提议版补充标注](../datasets/versioned/evidence_annotations.proposed.json) 不能视为已经签核。未确认或不适用的项按实际输出报告 N/A。报告保留原 EM、语言等价 EM 及任务等权指标，区分各自分母。

先跑**有效语料控制组**。三种方法都只看当时有效语料。再跑**动态版本冲突组**，两个基线用 `--view history`，可见截至该题时点已发布的所有版本，包括历史失效版本。TraceRAG 仍使用有效账本快照，两组共用同一次 TraceRAG 预测。比较表分别导出。

```powershell
function Assert-FullPredictions($directory) {
    $expected = @(Get-Content -Encoding UTF8 'datasets/versioned/qa.jsonl' |
        Where-Object { $_.Trim() } | ForEach-Object { (ConvertFrom-Json -InputObject $_).case_id })
    $rows = @(Get-Content -Encoding UTF8 -LiteralPath "$directory/predictions.jsonl" |
        Where-Object { $_.Trim() } | ForEach-Object { ConvertFrom-Json -InputObject $_ })
    if ($expected.Count -ne 41 -or $rows.Count -ne 41 -or
        @($expected | Sort-Object -Unique).Count -ne 41) { throw '应覆盖 41 个唯一案例' }
    for ($i = 0; $i -lt 41; $i++) {
        if ($rows[$i].case.case_id -cne $expected[$i] -or $rows[$i].prediction.status -eq 'ERROR') {
            throw "检查 $directory 第 $($i + 1) 条预测，保留原始记录"
        }
    }
}

Invoke-FModule experiments.evaluation.run run @runArgs --method tracerag --view active --revision-map $revisionMap --output "$formal/tracerag"
Invoke-FModule experiments.evaluation.run run @runArgs --method dense --view active --output "$formal/dense-active"
Invoke-FModule experiments.evaluation.run run @runArgs --method hipporag --view active --output "$formal/hipporag-active"
foreach ($name in 'tracerag', 'dense-active', 'hipporag-active') { Assert-FullPredictions "$formal/$name" }
Invoke-FModule experiments.evaluation.compare --protocol active --runs "$formal/tracerag" "$formal/dense-active" "$formal/hipporag-active" --output "$formal/compare-active"

Invoke-FModule experiments.evaluation.run run @runArgs --method dense --view history --output "$formal/dense-history"
Invoke-FModule experiments.evaluation.run run @runArgs --method hipporag --view history --output "$formal/hipporag-history"
foreach ($name in 'tracerag', 'dense-history', 'hipporag-history') { Assert-FullPredictions "$formal/$name" }
Invoke-FModule experiments.evaluation.compare --protocol dynamic --runs "$formal/tracerag" "$formal/dense-history" "$formal/hipporag-history" --output "$formal/compare-dynamic"
```

正式对照使用统一的题集、模型配置、500 字符分块、50 字符重叠和 `top_k=5`。Dense、C 的生成请求和原始 HippoRAG 生成配置采用温度 0，B 的构图参数沿用上游配置。基线的 K 是给生成的检索证据预算，TraceRAG 的 K 是最终证据预算；报告保留这项差异及提示、重排、复核差异。检查 TraceRAG 输出的原始 ref、实际修订号和真实复验结果。运行有故障时保留失败行与分母，核查并按恢复流程处理后再发布。

## 7. 缓存、预算和中断恢复

| 方法 | 当前 41 题的冷缓存规模 | 复用条件 |
| --- | --- | --- |
| Dense RAG | 两组 38 个去重向量缓存键，67 次语料 embedding 批次 | 有序片段、文档版本、切分和模型配置相同。查询 embedding 单独计算 |
| 原始 HippoRAG 2 | 控制组 20、动态组 16、共用 2 个，合计 34 套 | 有序去重文本、固定上游、配置与 K 相同。按每题语料重建来源映射，使用独立基线索引 |
| TraceRAG | 22 个非空有效版本视图，两组公用一次预测 | 同一真实账本与有效版本、哈希集合、代码、配置、复验规则、题集和 K |

Dense 两组估计 147 次 embedding（67 批语料加约 80 次查询）、约 80 次生成。原始 HippoRAG 加 TraceRAG 的冷视图约有 492 个片段实例，每个实例按 NER 和三元组抽取各一次估算约 984 个 OpenIE 逻辑任务，另计检索、生成和复核。缓存、批处理、并行、失败重试和限流会改变实际调用数。既有三题观察到 Dense 的 4 次 embedding 共 90 tokens，2 次 chat 为 237 输入、23 输出 tokens。用小样本 OpenIE 均值外推约 32.5 万输入、1.4 万输出 tokens，只是 OpenIE 的量级参考。以授权工作空间的实际输入、输出、embedding 单价和额度确认预算，先用获批的代表视图校准成本，不承诺具体金额或耗时。

- **回放中断、超时或 `COMMIT_UNKNOWN`**：停止后续写入，保存已有回执、原操作 ID、原载荷和命名空间。先由 F 与 A/D 按真实历史对账；需要确认同一操作时，按幂等规则沿用原 ID 和载荷。当前 CLI 不提供中断续跑，会拒绝非空账本或既有命名空间。不要直接重跑整段回放、改操作 ID、删除卷或重置账本。
- **某一方法失败**：保留其他方法和失败运行的原始记录。回放完整且映射不变时，仍用原映射，在新输出目录重试失败的方法，并复用兼容缓存。当前 `--limit` 只能选前缀。按 case_id 补跑需由 F 核对原数据身份及顺序后处理，避免错误合并结果。
- **重复对照**：只要变动了真实账本、实际快照、代码、题集、端点、模型或评分规则，就复核能否复用旧结果。从相同的逻辑修订号不能推出实际快照相同。比较失败时核对模式、视图、数据指纹、K、模型和 case_id 顺序。

## 8. 实验产物、人工复核和最终报告

| 位置 | 内容 |
| --- | --- |
| `$formal/replay/` | `run_config.json`、`revision_map.json`（含真实交易回执及修订号映射）、`write_timings.json`；失败时保存错误记录 |
| `$formal/tracerag/` 与各基线方法目录 | `run_config.json`、`predictions.jsonl`、`summary.json`、`summary.csv`、`report.html` 和 `case_reports/`。TraceRAG 另保存映射，原始预测包含引用及复验结果 |
| `$formal/compare-active/` 和 `$formal/compare-dynamic/` | 各自的 `comparison.json`、`comparison.csv` 和 `comparison.html` |
| `$formal/baselines/` 和 `runtime/eval/` | 本地基线缓存、链下原文和 TraceRAG 索引，用于复现 |

按需以比较 CSV 绘制指标图表，也可用 F 的报告工具对实际导出的 HTML 截图。截图需要可用的 Chrome、Edge 或 Chromium，不能代替原始预测和分母。

```powershell
Invoke-FModule experiments.evaluation.report --capture "$formal/compare-active/comparison.html" --png "$formal/compare-active/comparison.png" --height 1600
Invoke-FModule experiments.evaluation.report --capture "$formal/compare-dynamic/comparison.html" --png "$formal/compare-dynamic/comparison.png" --height 1600
```

1. **人工签核。** 使用[逐题审阅表](../datasets/versioned/REVIEW.md)和[数据规范](../datasets/versioned/README.md)，由独立人工审阅者对照时点、答案、有效版本、支持证据和弃答理由，记录审阅人、日期、数据指纹与修订内容。重点检查办公室多跳、重发和撤销后的断链、金额冲突、同文不同版本，以及同题同视图的 `amount-latest` 与 `amount-agreeing-sources`。签核应在正式运行前完成，自动检查记录可作为辅助。
2. **报告指标。** 分开记录严格 EM、预先冻结规则后的标准化评分、真实检索候选召回、最终引用版本召回、最小充分证据、复验与系统故障。原始 HippoRAG 没有正式答案引用时，对应指标记 N/A；空分母也记 N/A。超时、503、COMMIT_UNKNOWN 按故障记录。复验通过只证明该引用符合快照下的版本和完整性校验条件。
3. **分析与结论。** 两种协议各自汇报可见语料、配置、失败明细、分母、冷热耗时、索引复用及账本开销，并用具体案例解释差异。动态组结果反映版本有效性机制的影响。讨论区块链贡献时结合实际交易回执、历史追溯和完整性；小样本不能替代完整正式统计。
4. **归档。** 保留真实运行命令、Git 提交、数据冻结版本、模型和配置、逻辑到实际映射、可见版本、原始预测、错误及可观测用量。对外共享从本地记录提取的脱敏摘要，遮盖工作空间标识。密钥、令牌、账本卷与大型产物留在本机。

## 9. 排查和责任边界

| 现象 | 先做什么 | 需要反馈给谁 |
| --- | --- | --- |
| 后端无法连接、模式头不正确或有效视图非空 | 核对 Eval 配置、真实模式、本地端口及独占写入。未知活跃文档出现时停止回放 | 向 A 反馈模式、快照、后端配置或隔离问题 |
| Docker 或私有网关无法启动 | 确认 Linux 容器、镜像下载、Compose 版本、8281 和子网占用。新网络和已有网络冲突时，按[部署说明](local-integration-deployment.md)选择未占用的 `-Subnet` | Fabric、通道、网关及写入回执问题找 A/D |
| 百炼 401、403、429 或模型不存在 | 核对两扇 PowerShell 的变量是否已设置、空间与 Base URL 是否匹配、模型授权、额度及限流 | 工作空间权限找管理员；只有后端失败时找 A |
| editable 路径、上游提交或依赖不兼容 | 核对 Python 3.10、固定上游、`pip check` 和生成元数据。避免用强制安装掩盖冲突 | 基线入口找 F；后端启动与适配找 A |
| 索引持续不可用、复验不一致、COMMIT_UNKNOWN | 区分索引构建中与依赖故障，保留原操作请求并核对回执、实际修订号和来源 | 公共契约、编排、回执或核验找 A；构图找 B，链上故障找 D |
| 不正确的多跳答案、引用或分数 | 保留原始回答和来源，对照数据、生成与评分各环节 | 生成及多跳规则找 C；数据、基线、指标和报告找 F |

反馈 A 时提供 Git 提交、方法、case_id、脱敏的端点及模式、实际修订号、错误码、复现命令和必要回执或请求 ID，凭据留在本地。结束后先在 Eval 后端窗口按 Ctrl+C，再运行停止命令，保留账本卷、原文、索引和结果。

```powershell
& '.\infrastructure\local-integration.ps1' -Profile Eval -Action Stop
```

[Eval 部署说明](local-integration-deployment.md) · [F 评测模块说明](../experiments/README.md) · [公共 OpenAPI](../contracts/public.openapi.json)
