# TraceRAG 答辩演示手册

本手册使用本机 **Demo**。后端 `127.0.0.1:8001`，私有 Fabric 网关 `127.0.0.1:8181`，数据目录 `runtime/demo`，前端 `127.0.0.1:5174`。F 的 Eval 使用另一套账本和数据目录。首次克隆先按[部署说明](local-integration-deployment.md#启动检查与停止)准备依赖和本地百炼配置。

## 演示前启动与检查

从仓库根目录打开后端窗口，确认 Docker 正在运行并使用 Linux 容器。模型配置使用自己获授权的百炼工作空间 HTTPS 兼容地址和团队模型，密钥通过遮蔽输入。

```powershell
docker info --format '{{.OSType}}'
docker compose version
if (!(Test-Path -LiteralPath 'runtime/hipporag.bailian.json')) {
    throw '先按部署说明填写本地百炼配置'
}
if (!$env:OPENAI_API_KEY) {
    $key = Read-Host '输入获授权的百炼 API Key' -AsSecureString
    $env:OPENAI_API_KEY = ([PSCredential]::new('bailian', $key)).GetNetworkCredential().Password
    Remove-Variable key
}
Remove-Item Env:OPENAI_LOG -ErrorAction SilentlyContinue
```

首次启动可在同一窗口运行：

```powershell
& '.\infrastructure\local-integration.ps1' -Profile Demo -Action Start -Mode Full -BackendPort 8001
```

如需先启动 Fabric，再在有密钥的窗口启动后端，执行下列两条。Fabric 已运行时执行第二条即可。

```powershell
& '.\infrastructure\local-integration.ps1' -Profile Demo -Action Fabric
& '.\infrastructure\local-integration.ps1' -Profile Demo -Action Backend -Mode Full -BackendPort 8001
```

在另一个根目录窗口确认 Uvicorn 已就绪，检查账本和有效文档。端口异常时先确认占用者，不停止其他项目的进程。

```powershell
& '.\infrastructure\local-integration.ps1' -Profile Demo -Action Check -BackendPort 8001
$base = 'http://127.0.0.1:8001/api/v1'
$health = Invoke-WebRequest -UseBasicParsing "$base/health"
$docs = Invoke-RestMethod "$base/documents"
if (($health.Content | ConvertFrom-Json).mode -ne 'fabric' -or
    $health.Headers['X-TraceRAG-Retrieval-Mode'] -ne 'hipporag' -or
    $health.Headers['X-TraceRAG-Generation-Mode'] -ne 'bailian' -or $docs.mode -ne 'fabric') {
    throw '演示后端不是全真实模式'
}
if (@($docs.items).Count -gt 0) { throw 'Demo 存在活跃资料，先确认归属和冲突，不自动清理' }
"演示前实际账本修订号：$($docs.ledger_revision)"
"建议演示文档 ID：demo-$([Guid]::NewGuid().ToString('N').Substring(0,12))"
```

启动前端。这里的进程级变量优先于既有 `.env.local`，无需覆盖成员的本地文件。

```powershell
Set-Location apps/frontend
$env:VITE_TRACERAG_API_BASE_URL = 'http://127.0.0.1:8001'
$env:VITE_TRACERAG_MODE = 'real'
npm ci
npm run dev -- --port 5174 --strictPort
```

打开 [工作台](http://127.0.0.1:5174)，确认左侧「后端 API」和模式标记 `fabric / hipporag / bailian`。若浏览器此前保留过模拟模式，手动选择「后端 API」。

## 台上操作顺序与讲解

使用预检生成的唯一文档 ID。标题为「课程实验通知」，V1 正文为「课程实验提交窗口为周五。」，V2 为「课程实验提交窗口为周日。」，与[已验收样例](../datasets/samples/documents.json)一致。统一问题为「课程实验在哪一天提交？」，可设检索条数为 1。以下 `rV1` 和 `rV2` 是两笔真实发布事件返回的修订号，手工记录实际值。

| 步骤 | 页面操作与预期 | 建议讲解 |
| --- | --- | --- |
| 1 | 知识库发布 V1，记录 `rV1` | 「写入产生正式的版本和账本事件。」 |
| 2 | 查看历史中的 V1、全文 SHA-256 和交易 ID，确认有一个有效版本 | 「原文留在链下，账本保留可核对的哈希和发布事件。」 |
| 3 | 进入知识图谱，按文档 ID 查询，打开关系查看来源 | 「此关系来自当前快照的原文片段。」 |
| 4 | 在最新快照提问，预期回答周五，展示 V1 引用及原文 | 「合格的证据才进入生成，答案可以回到原文。」 |
| 5 | 回知识库，从时间线更新 V2，记录 `rV2` | 「同一文档发生了显式、可审计的更新。」 |
| 6 | 最新快照再次提问，预期周日和 V2 引用 | 「最新检索视图已切换成 V2。」 |
| 7 | 顶部输入 `rV1` 并应用，重问，预期周五和 V1 引用 | 「历史问题按历史快照计算。」 |
| 8 | 在时间线对照两版哈希和交易 ID，再回到 `rV1` 的问答 | 「原文字节变化与版本记录可以交叉核对。」 |
| 9 | 点击 V1 引用的「原快照复验」，预期通过 | 「复验检查该修订下的文档版本和字节完整性。」 |
| 10 | 点击同一历史引用的「最新快照复验」，预期拒绝 | 「引用仍能追溯，但 V1 已退出最新有效视图。」 |
| 11 | 切换「最新」，回到知识库撤销 V2，填写原因 | 「撤销是新的状态事件，旧的存证记录仍保留。」 |
| 12 | 最新列表与图谱移除该资料，问答证据不足；输入 `rV1` 再回查 | 「没有当期证据时弃答，历史快照仍可验证。」 |

## 应对故障与收尾

- **冷索引**：如果提示索引尚未就绪或构建中，等待后端日志显示该快照完成，重试同一查询。演示时间有限时，可切换到已经验收并有缓存的历史快照，并说明它的实际修订号。
- **模型不可用或限流**：查看后端启动窗口的错误类型，核对密钥、兼容端点与配额。可改用既有验收截图讲解，明确这是此前的运行记录。
- **连接或提交异常**：检查后端地址、前端代理和 Docker。出现 `COMMIT_UNKNOWN` 时选择「重试原请求」，保留原操作 ID 和内容。版本冲突先刷新历史，再确认当前版本。
- **结束**：只撤销本轮测试文档。前端和后端各自按 Ctrl+C 停止，再从根目录执行下面的命令。保留历史、账本卷和链下数据。

```powershell
& '.\infrastructure\local-integration.ps1' -Profile Demo -Action Stop
```
