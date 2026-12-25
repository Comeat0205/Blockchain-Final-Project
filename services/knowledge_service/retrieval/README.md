# C · 检索与可信问答

[api.py](api.py) 提供两个进程内入口，签名与 [RetrievalService](../../../contracts/models.py) 一致。由 A 先检索，再核验，最后生成。C 不读取原文件、不直接查链，也不自行切换快照。

## 调用流程

1. A 固定账本快照，传入 B 为该有效版本集合准备好的共享索引。B 在构图时隔离历史版本。C 只能检查返回的片段是否属于索引清单，无法检查图内部是否混入历史关系。
2. A 调用 `retrieve_evidence(question, index, limit=max(10, 3 * top_k))`。用户的 `top_k` 默认为 5，范围 1 至 20。C 向 B 的 `rank` 原样传递候选上限（1 至 100），按片段 ID 保留最高分，同分按 ID 升序排列。不同来源的同文片段保留。分数没有固定阈值，不能解释为可信概率。
3. A 核验版本、文件、字节区间和摘要。若首批达到上限且核验通过数不足，可在同一视图再请求一次 100 条，合并去重后重新核验。C 返回的是去重后的列表，若 B 返回重复项，列表长度可能小于原始召回数。
4. A 按优先级传入最多 `top_k` 条 `VerifiedEvidence`，调用 `generate_answer(question, evidence, config)`。该接口不含 `top_k`，请求级上限由 A 控制。C 拒绝混合修订号、混合模式和同文档多版本输入。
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
uv pip install --python .venv/Scripts/python.exe pytest -r tests/requirements.txt -r services/knowledge_service/retrieval/requirements.txt
.\.venv\Scripts\python.exe -m pytest -q tests/test_contracts.py services/knowledge_service/retrieval/tests
```

测试使用假索引、模拟核验证据和预设模型响应。SDK 测试通过内存传输模拟成功、超时和 503，缺少 SDK 时跳过。版本回放检查周五、周日、撤销、重新发布和学院办公室的双来源引用。它们没有测量真实检索准确率、模型推理质量或 Fabric 验证结果。
