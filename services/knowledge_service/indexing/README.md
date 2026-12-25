# B · 知识图谱与 HippoRAG 2 索引

输入为版本键、原始 UTF-8 字节、共享模型配置和工件目录。输出为可追溯分块、索引 manifest 与只读查询句柄。开发环境先核对 [上游依赖](../../../docs/upstream.md)，对齐经过测试的上游提交及 Python、模型版本。

## 环境

使用 Python 3.10。HippoRAG 固定为 `d5c8329422e0a0b834a15874545cb6a74b4f9b26`，以可编辑方式安装本地检出，不要 `pip install hipporag`。运行依赖锁定在 [requirements.txt](requirements.txt)。B、C 在同一进程内共用这一组版本，包括 `openai==3.76.1`。

```powershell
python -m pip install -e <HippoRAG 本地目录>
python -m pip install -r services/knowledge_service/indexing/requirements.txt
python -m pip install -r tests/requirements.txt
python -m unittest discover -s tests -v
```

根契约测试不需要密钥。真实索引和问答从本地环境读取 `OPENAI_API_KEY`，不要把密钥写进仓库。

解析模块测试：

```powershell
python -m pytest -q services/knowledge_service/indexing/tests
```

`parse_document()` 按 `utf8-v1` 解析：保留原文，按 500 字符窗口和 50 字符重叠分块，用 UTF-8 字节区间生成片段 ID 和 SHA-256。

`build_index()` 只接受同一视图下每个文档的一个有效版本。相同原文只向 HippoRAG 提交一次，但 `source_map.json` 和 `fact_sources.json` 会保留全部 TraceRAG 片段、版本和字节区间。构建先写入临时目录，工件齐全后再发布到 `output_dir`。

`compute_index_id()` 和 `compute_config_id()` 与构建使用同一套算法。`load_index()` 会核对该目录的配置、manifest、来源映射和 HippoRAG 工件；配置不符或缺文件时直接失败。返回的 `SharedIndex.rank()` 只在当前快照内排序，并把 HippoRAG 命中的原文还原成该视图里的全部 TraceRAG 片段。

索引测试覆盖版本切换、撤销后的空快照、同文多来源失效、重载，以及缺文件或目录非空等异常。不同有效版本集合必须分别构建和加载。

| 文件 | B 的开发工作 |
| --- | --- |
| [api.py](api.py) | 实现 `parse_document`、`build_index`、`load_index`、`compute_index_id`、`compute_config_id`。 |
| `parser.py` | 生成字节区间、片段 ID 和哈希，保留原文片段。 |
| `hipporag_adapter.py` | 封装索引构建、重载和 HippoRAG 检索，把上游原文还原为共享模型。 |
| `tests/` | 放解析、重复文本不同来源、工件完整性和实际重载用例。 |

用 `Chunk.source_id` 与 `metadata` 记录课程项目的片段 ID、版本和区间，并测试相同文本来自不同版本或文档时仍能区分。B 用 A 传入的完整有效语料构建该视图的工件。C 使用 B 提供的排名句柄及配置，A 负责决定选用哪个视图。

先运行根契约测试，再用 [两版小语料](../../../datasets/samples/documents.json) 验证每次构建的 manifest、图与检索集合一致。重启后加载同一视图应可检索，配置不匹配或缺文件应明确失败。
