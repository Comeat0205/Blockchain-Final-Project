# A · 统一后端

接收 E、F 的 HTTP 请求，协调 B 的解析与索引、C 的检索与生成以及 D 的链上版本核验。向客户端输出统一的文档事件、历史记录、回答及可验证引用。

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
| `gateway_client.py` | 实现 `LedgerGateway` HTTP 适配、错误映射、超时和提交未知后的重试。 |
| `tests/` | 提供注入式测试替身与 API 回归用例。 |

优先用 B、C、D 的测试替身调用 `create_app`。核对 [公共 HTTP 协议](../../contracts/public.openapi.json) 和 [网关 HTTP 协议](../../contracts/gateway.openapi.json)，然后注入 B、C 的 `api` 模块及 D 的 HTTP 客户端。

E 在独立开发端口运行时，可通过开发服务器代理公共 API，或由 A 配置允许该源的 CORS。

验收时对当前与历史问题分别检查所用版本。测试篡改原文、候选文本与字节区间对不上、生成返回未知引用、撤销后最新视图无有效证据、网关超时等路径。写入响应的成功条件是 D 确认 Fabric 提交有效。

文档列表与知识图谱查询待团队确认后加入公共 API。 [契约提案](../../contracts/proposals/document-list-and-knowledge-graph.md)
