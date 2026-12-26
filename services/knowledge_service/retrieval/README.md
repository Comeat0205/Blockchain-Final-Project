# C · 检索与可信问答

[api.py](api.py) 提供两个进程内入口，签名与 [RetrievalService](../../../contracts/models.py) 一致。由 A 先检索，再核验，最后生成。C 不读取原文件、不直接查链，也不自行切换快照。

## 调用流程

1. A 固定账本快照，传入 B 为该有效版本集合准备好的共享索引。B 在构图时隔离历史版本。C 只能检查返回的片段是否属于索引清单，无法检查图内部是否混入历史关系。
2. A 调用 `retrieve_evidence(question, index, limit=max(10, 3 * top_k))`。用户的 `top_k` 默认为 5，范围 1 至 20。C 向 B 的 `rank` 原样传递候选上限（1 至 100），按片段 ID 保留最高分，同分按 ID 升序排列。不同来源的同文片段保留。分数没有固定阈值，不能解释为可信概率。
3. A 核验版本、文件、字节区间和摘要。若首批达到上限且核验通过数不足，可在同一视图再请求一次 100 条，合并去重后重新核验。C 返回的是去重后的列表，若 B 返回重复项，列表长度可能小于原始召回数。
4. A 按优先级传入最多 `top_k` 条 `VerifiedEvidence`，调用 `generate_answer(question, evidence, config)`。共享入口不含 `top_k`。A 的 Workflow 应传入 [backend.py](backend.py) 作为 retrieval 模块，该适配器接受 `max_citations=top_k`，超限时整份弃答，保留多跳证据的完整性。C 拒绝混合修订号、混合模式和同文档多版本输入。
5. C 将草稿中的每项结论绑定到编号与逐字摘录。程序检查编号、原文包含关系并按首次引用顺序重新编号。返回的 `[1]` 对应 `cited_chunk_ids[0]`，A 组装引用时须保留顺序。即便某个编号非法也会放弃整份草稿。

## 生成和异常

使用共享配置中的 `llm_model`、`llm_base_url` 和环境变量 `OPENAI_API_KEY`。模型服务需兼容 Chat Completions JSON 模式。首次调用读取核验片段，第二次只读取实际引用的片段及答案，复核证据是否支持结论和多跳路径。成功回答通常需要两次调用，每次 SDK 超时参数为 30 秒，不自动重试。复核仍依赖模型判断，不能保证消除幻觉。

- 无证据时不请求模型。证据不足、无引用、格式错误或复核未通过返回 `AnswerDraft(None, ())`，由 A 返回业务弃答。
- SDK 不可用、连接超时或模型服务错误抛出 `client.ModelUnavailable`，由 A 映射到 503。索引调用异常向上传递。非法输入或不一致的索引结果抛出类型或数值异常，不能当成正常弃答。
- 模拟证据保持 mock 模式。草稿不生成链上交易信息，实际复验由 A 和 D 完成。

## 离线验证

在仓库根目录使用 Python 3.10。已配好环境时只需最后一行。

```powershell
uv venv --python 3.10 .venv
uv pip install --python .venv/Scripts/python.exe pytest -r tests/requirements.txt -r apps/backend/tests/requirements.txt -r services/knowledge_service/retrieval/requirements.txt
.\.venv\Scripts\python.exe -m pytest -q tests/test_contracts.py services/knowledge_service/retrieval/tests
```

测试使用假索引、模拟核验证据和预设模型响应。SDK 测试通过内存传输模拟成功、超时和 503，缺少 SDK 时跳过。版本回放检查周五、周日、撤销、重新发布和学院办公室的双来源引用。它们没有测量真实检索准确率、模型推理质量或 Fabric 验证结果。

## 跨模块接入

在 A 的 `create_app` 中使用以下两个模块，沿用 A 选定的账本、配置与数据目录。现有模拟启动入口不会自动切换。

```python
from services.knowledge_service.indexing import api as indexer
from services.knowledge_service.retrieval import backend as retrieval
```

A 传入同一份 HippoRagConfig。B 负责向量和图检索，C 只调用 llm_model 与 llm_base_url。两者使用 openai==3.76.1。更换供应商时应一起配置模型、服务地址和匹配的密钥，不能复用旧配置的索引。仓库示例仍为 OpenAI。百炼模型名称取自 B 的测试配置，离线通过不能说明远端服务可用。

[HTTP 联调测试](tests/test_integration.py) 使用 A 的 FastAPI、原文校验、B 的解析与索引读写、C 的检索和引用处理。外部推理使用替身。模拟网关用 A 提供的 SimulatedWire 和虚构交易号测试 Fabric 协议分支，所有复验结果仅用于断言，不能作为链上证明。

## 可选真实模型测试

在独立 PowerShell 窗口中使用已配置的 OPENAI_API_KEY 和 TRACERAG_HIPPO_CONFIG（本地共享配置路径）。未指定路径时使用仓库示例。测试会向所选模型发送两版合成课程通知并可能计费，默认跳过。两个模式都使用临时目录和模拟账本，不写团队链。

- `llm` 使用 A 的模拟索引和真实 C 模型，成功路径共四次生成与复核请求。
- `full` 另需按 [B 的安装说明](../indexing/README.md) 安装固定版本 HippoRAG 及依赖，启用真实建图、嵌入和检索，会额外调用模型。

```powershell
$env:TRACERAG_C_LIVE = "llm"
.\.venv\Scripts\python.exe -m pytest -q services/knowledge_service/retrieval/tests/test_live.py
```

检查两个修订号分别回答周五、周日，且引用各自的版本与字节范围。关闭此窗口后恢复默认离线运行。
