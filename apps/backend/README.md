# A · 统一后端

接收 E、F 的 HTTP 请求，协调 B 的解析与索引、C 的检索与生成以及 D 的链上版本核验。向客户端输出统一的文档事件、历史记录、回答及可验证引用。

文档列表、知识图谱查询、E/F 接入及演示与实验环境隔离，见 [阶段 4A 联调说明](../../docs/phase-4a-integration.md)。

## 全真实运行 · Fabric、HippoRAG 与百炼问答

沿用阶段 3B 的 Python 3.10 环境和本地百炼配置。B 和 C 均使用 `openai==3.76.1`。C 通过同一份配置的 `llm_model` 与 `llm_base_url` 调用百炼 Chat Completions JSON 模式，Embedding 继续由 B 按原配置调用。

在已经配置百炼密钥和网关令牌的 PowerShell 会话中，从仓库根目录执行。请使用没有活跃文档的独立 Fabric 测试账本，验收期间避免并发写入。

```powershell
$env:TRACERAG_HIPPO_CONFIG = (Resolve-Path -LiteralPath 'runtime\hipporag.bailian.json').Path
$env:TRACERAG_GATEWAY_URL = 'http://127.0.0.1:8081'
Remove-Item Env:OPENAI_LOG -ErrorAction SilentlyContinue
$py = '.\runtime\.hipporag-venv\Scripts\python.exe'
& $py -B -m apps.backend.tests.full_integration_smoke
```

脚本先通过 C 的 SDK 客户端验证百炼 JSON 模式，再依次验证真实发布、更新、历史问答、引用复验、篡改检测、撤销和两文档多跳问答。异常场景在真实服务应用中注入模型与账本故障，检查脱敏的 `503 DEPENDENCY_UNAVAILABLE`。脚本写入合成文档，并撤销仍活跃的本次验收文档。

同一会话可启动全真实后端。沿用下文的问答请求及公开 API。

```powershell
& $py -m uvicorn apps.backend.hipporag_app:create_full_app --factory --host 127.0.0.1 --port 8000
```

健康检查和问答响应标记 `X-TraceRAG-Retrieval-Mode: hipporag` 与 `X-TraceRAG-Generation-Mode: bailian`。问答响应中的 `mode: fabric` 仍表示账本来源。A 将固定账本快照下已核验的片段交给 C，并继续检查生成引用的白名单和数量。

## 阶段 3B · 真实 Fabric、真实 HippoRAG 与模拟生成

在独立的 Python 3.10 环境中，按 [B 的环境说明](../../services/knowledge_service/indexing/README.md) 检出 HippoRAG 上游提交 `d5c8329422e0a0b834a15874545cb6a74b4f9b26` 并同时解析 A 与 B 的依赖。下面的 `<HippoRAG 本地检出目录>` 替换成实际路径。

```powershell
python -m pip install -e '<HippoRAG 本地检出目录>' -r services/knowledge_service/indexing/requirements.txt -r apps/backend/tests/requirements.txt
python -m pip check
```

阶段 3B 使用阿里云百炼的 OpenAI 兼容接口。B 已验证的模型为 `qwen-flash` 和 `qwen3.7-text-embedding`，默认向量维数为 1024。复制 [百炼配置模板](hipporag.bailian.example.json) 到忽略的 `runtime/`，将两个 Base URL 都填为自己百炼工作空间的同一个 OpenAI 兼容接入地址。模板对应北京地域，地址和密钥应来自同一地域及工作空间。SDK 使用的环境变量仍是 `OPENAI_API_KEY`，值为百炼颁发的 API Key。

```powershell
Copy-Item apps/backend/hipporag.bailian.example.json runtime/hipporag.bailian.json
# 按百炼控制台修改本地 JSON 的两个 Base URL，再执行下面的命令。
$env:TRACERAG_HIPPO_CONFIG = (Resolve-Path runtime/hipporag.bailian.json).Path
$key = Read-Host '输入百炼 API Key' -AsSecureString
$env:OPENAI_API_KEY = ([PSCredential]::new('bailian', $key)).GetNetworkCredential().Password
Remove-Variable key
Remove-Item Env:OPENAI_LOG -ErrorAction SilentlyContinue
```

若当前会话已安全设置 `DASHSCOPE_API_KEY`，可用 `$env:OPENAI_API_KEY = $env:DASHSCOPE_API_KEY`。配置文件只包含模型和地址，输入密钥时使用遮蔽提示，联调结束后可关闭终端清除会话变量。

先独立运行两个探测，确认模型、权限及返回格式后再进行 Fabric 联调。探测仅输出结果状态和向量维数。

```powershell
python -m apps.backend.tests.bailian_probe chat
if ($LASTEXITCODE -ne 0) { throw 'Chat Completions 探测未通过' }
python -m apps.backend.tests.bailian_probe embeddings
if ($LASTEXITCODE -ne 0) { throw 'Embeddings 探测未通过' }
```

两个探测均通过后，按 D 的部署说明启动专用 Fabric 测试网，保持同一会话的 `TRACERAG_GATEWAY_URL` 与 `TRACERAG_GATEWAY_TOKEN`。

```powershell
python -m uvicorn apps.backend.hipporag_app:create_hipporag_app --factory --host 127.0.0.1 --port 8000
```

该入口由 B 解析文档、计算索引 ID、构建、加载和排序。A 复用已发布工件并继续核验证据，Mock C 消费 B 的排序结果并生成模拟答案。问答响应的 `mode: fabric` 表示账本来源，`X-TraceRAG-Retrieval-Mode: hipporag` 和 `X-TraceRAG-Generation-Mode: mock` 分别标记检索与生成。回答文本带「HippoRAG 检索，模拟生成」标识。

发布样例后可使用下面的问答请求。冷索引首次构建时返回 `503`，构建完成后重发。历史查询在 JSON 中加入 `as_of_revision`。引用复验使用响应中的 `ledger_revision` 和引用的 `ref`。

```powershell
$body = @{ question = '课程实验在哪一天提交？'; top_k = 2 } | ConvertTo-Json
Invoke-RestMethod 'http://127.0.0.1:8000/api/v1/query' -Method Post -ContentType 'application/json; charset=utf-8' -Body $body
```

对没有活跃文档的独立 Fabric 账本执行正向验收。脚本使用真实模型建索引和排序，检查 V1/V2 的 manifest、来源字节范围、缓存复用、新应用实例的重载和撤销。它会写入并撤销自身的验收文档。

```powershell
python -m apps.backend.tests.hipporag_smoke
```

网关传输和模型运行时替身仅用于 `test_hipporag_integration.py` 的离线测试。阶段 3A 混合入口和全离线入口继续按下文启动。

## 阶段 3A · 真实 Fabric 与模拟问答

先按 [D 的部署说明](../../services/blockchain_service/README.md) 用独立测试网启动 Fabric 和 Go 网关。在同一 PowerShell 会话保留启动脚本设置的 `TRACERAG_GATEWAY_TOKEN`，回到仓库根目录启动 A。也可将 `TRACERAG_GATEWAY_URL` 和 `TRACERAG_GATEWAY_TOKEN` 通过本地进程环境配置为 D 提供的值。远程网关使用 HTTPS，或通过经过认证的隧道转到本机环回地址。

```powershell
$env:TRACERAG_GATEWAY_URL = 'http://127.0.0.1:8081'
python -m pip install -r apps/backend/requirements.txt
python -m uvicorn apps.backend.fabric_app:create_fabric_app --factory --host 127.0.0.1 --port 8000
```

该入口将 D 的发布和更新、撤销、历史与快照接到真实 HTTP 网关，链上响应使用 `mode: fabric`。B、C 仍为 A 的测试替身，生成文本带「模拟问答」标识，健康检查和问答响应带 `X-TraceRAG-Knowledge-Mode: mock`。健康检查的 `ready` 表示后端已启动，真实网关连通性可通过快照、历史或独立验收验证。

D 成功确认写入后，A 校验共享响应结构、交易 ID 和回执对应的文档版本。明确的业务拒绝保留原错误码。内部认证失败和未建立连接时，公开 API 返回 `503 DEPENDENCY_UNAVAILABLE`。发送后没有可信写回执时，最多沿用原 `operation_id` 和原请求体重放一次，仍无法确定时返回 `503 COMMIT_UNKNOWN`。读取超时返回 `503 DEPENDENCY_UNAVAILABLE`。网关配置和令牌只通过本地环境提供。

真实验收会写入三笔有效修订。请对专用测试网运行，开始时应没有活跃文档，并避免同时写入。脚本通过 A 调用 D，核对中文来源与撤销原因、原文 UTF-8 字节和哈希、提交回执、历史快照、幂等、冲突、真实凭据校验和引用复验。

```powershell
python -m pip install -r apps/backend/tests/requirements.txt
python -m apps.backend.tests.fabric_smoke
```

如果使用其他有活跃文档的账本，A 构建完整快照索引时需要能读取该快照中每份文档的链下原文。D 的账本向 A 提供原文哈希和元数据。

## 阶段 2 · 本地模拟启动

在仓库根目录用 Python 3.10 环境运行。

```sh
python -m pip install -r apps/backend/requirements.txt
python -m uvicorn apps.backend.mock_app:create_mock_app --factory --host 127.0.0.1 --port 8000
```

该入口使用 A 目录下的 B、C、D 测试替身。响应为 `mode: mock`，交易 ID 为 `null`。重启会清空模拟账本，原文与索引工件分别保存在 `runtime/documents/` 和 `runtime/indexes/`，可通过 `TRACERAG_RUNTIME_DIR` 切换根目录。公开接口文档可在本地 `/docs` 查看。

首次查询一个非空快照时，后端启动索引构建并返回 `503 DEPENDENCY_UNAVAILABLE`。同一索引构建中可以稍后重试。索引可用后才执行召回和生成，历史查询只使用指定修订号的视图。模拟复验仍执行实际的版本和字节检查，成功处理的 HTTP 响应遵循共享契约，统一返回 `verdict: mock`、`reason: null`。

### PowerShell 调用示例

以下命令使用仓库内的中文样本，适用于新启动的模拟账本。再次发送相同的发布请求，会收到相同的版本和修订号。

```powershell
$base = 'http://127.0.0.1:8000/api/v1'
$sample = Get-Content -Raw -Encoding utf8 datasets/samples/documents.json | ConvertFrom-Json
$body = $sample.operations[0].payload | ConvertTo-Json -Depth 6 -Compress

Invoke-RestMethod "$base/health"
Invoke-RestMethod "$base/documents/$($sample.doc_id)/versions" -Method Post -ContentType 'application/json; charset=utf-8' -Body $body
Invoke-RestMethod "$base/documents/$($sample.doc_id)/history"
```

发布后查询修订 1。冷索引构建时，可以间隔片刻重发同一请求。

```powershell
$query = @{ question = '课程实验在哪一天提交？'; as_of_revision = 1; top_k = 2 }
$answer = Invoke-RestMethod "$base/query" -Method Post -ContentType 'application/json; charset=utf-8' -Body ($query | ConvertTo-Json)
$check = @{ ref = $answer.citations[0].ref; ledger_revision = $answer.ledger_revision }
Invoke-RestMethod "$base/citations/verify" -Method Post -ContentType 'application/json; charset=utf-8' -Body ($check | ConvertTo-Json -Depth 6)
```

更新和撤销使用同一测试语料。修订 2 回答「周日」，撤销后最新查询返回证据不足。显式查询修订 1 或 2 仍可访问相应视图。

```powershell
Invoke-RestMethod "$base/documents/$($sample.doc_id)/versions" -Method Post -ContentType 'application/json; charset=utf-8' -Body ($sample.operations[1].payload | ConvertTo-Json -Depth 6)
Invoke-RestMethod "$base/documents/$($sample.doc_id)/versions/2/revoke" -Method Post -ContentType 'application/json; charset=utf-8' -Body ($sample.operations[2].payload | ConvertTo-Json -Depth 6)
```

### 测试

```sh
python -m pip install -r tests/requirements.txt -r apps/backend/tests/requirements.txt
python -m unittest discover -s tests -v
python -m unittest discover -s apps/backend/tests -v
node --test tests/frontend-api.test.mjs
```

## 开发分工

| 文件 | A 的开发工作 |
| --- | --- |
| [app.py](app.py) | 实现工厂与公共路由，注入三类适配器。建议用 FastAPI 承载 HTTP。 |
| [mock_app.py](mock_app.py) · [mock_ledger.py](mock_ledger.py) · [mock_knowledge.py](mock_knowledge.py) | 启动模拟服务，提供版本快照、离线索引与固定样例的问答测试替身。 |
| [workflow.py](workflow.py) · [evidence.py](evidence.py) | 固定查询快照，验证证据并编排召回与生成，复用同一核验入口处理引用复验。 |
| [indexes.py](indexes.py) | 根据 manifest 选取索引视图，协调进程内构建、校验和工件发布。 |
| [ports.py](ports.py) | A 侧定义 `compute_index_id()` 与 `max_citations`，供阶段 2 测试替身使用。真实接入前由接口双方对齐共享签名。 |
| [storage.py](storage.py) | 原子写入链下原文，以哈希定位历史版本。 |
| [gateway_client.py](gateway_client.py) · [fabric_app.py](fabric_app.py) | 实现 `LedgerGateway` HTTP 适配、错误映射、超时和同操作 ID 重试，提供阶段 3A 的混合启动入口。 |
| `tests/` | 提供注入式测试替身与 API 回归用例。 |

优先用 B、C、D 的测试替身调用 `create_app`。核对 [公共 HTTP 协议](../../contracts/public.openapi.json) 和 [网关 HTTP 协议](../../contracts/gateway.openapi.json)，然后注入 B、C 的 `api` 模块及 D 的 HTTP 客户端。

E 在独立开发端口运行时，可通过开发服务器代理公共 API，或由 A 配置允许该源的 CORS。

验收时对当前与历史问题分别检查所用版本。测试篡改原文、候选文本与字节区间对不上、生成返回未知引用、撤销后最新视图无有效证据、网关超时等路径。写入响应的成功条件是 D 确认 Fabric 提交有效。

文档列表与知识图谱查询待团队确认后加入公共 API。 [契约提案](../../contracts/proposals/document-list-and-knowledge-graph.md)

## 后续真实 C 对接条件

- 继续使用 B 在 `indexing.api` 导出的索引身份与来源映射，沿用 `utf8-v1` 和相同模型配置。真实模型验收通过后再为 C 切换生成适配器。
- C 的共享 `api.generate_answer(question, evidence, config)` 保持三参数签名。新合入的 `retrieval.backend.generate_answer(..., max_citations=...)` 可适配 A 的端口。真实联调时确认采用的入口，保留 A 对传入证据与返回引用的数量校验，并将 C 的 `ModelUnavailable` 映射为 `503`。
- B、C 的依赖均锁定 `openai==3.76.1`。阶段 3B 仍使用 Mock C，后续接入时在同一 Python 3.10 环境执行真实生成验收。
- 文档列表和知识图谱查询仍在提案中，当前公开 OpenAPI 中没有这两条路由。仓库内尚无已批准的契约变更记录。
