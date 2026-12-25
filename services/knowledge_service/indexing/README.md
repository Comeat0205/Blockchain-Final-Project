# B · 知识图谱与 HippoRAG 2 索引

输入为版本键、原始 UTF-8 字节、共享模型配置和工件目录。输出为可追溯分块、索引 manifest 与只读查询句柄。开发环境先核对 [上游依赖](../../../docs/upstream.md)，对齐经过测试的上游提交及 Python、模型版本。

| 文件 | B 的开发工作 |
| --- | --- |
| [api.py](api.py) | 实现 `parse_document`、`build_index`、`load_index`。 |
| `parser.py` | 生成字节区间、片段 ID 和哈希，保留原文片段。 |
| `hipporag_adapter.py` | 封装索引构建、持久化、重载和 `SharedIndex.rank`，将上游候选 metadata 还原为共享模型。 |
| `tests/` | 放解析、重复文本不同来源、工件完整性和实际重载用例。 |

用 `Chunk.source_id` 与 `metadata` 记录课程项目的片段 ID、版本和区间，并测试相同文本来自不同版本或文档时仍能区分。B 用 A 传入的完整有效语料构建该视图的工件。C 使用 B 提供的排名句柄及配置，A 负责决定选用哪个视图。

先运行根契约测试，再用 [两版小语料](../../../datasets/samples/documents.json) 验证每次构建的 manifest、图与检索集合一致。重启后加载同一视图应可检索，配置不匹配或缺文件应明确失败。
