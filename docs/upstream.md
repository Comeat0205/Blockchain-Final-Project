# 上游源码调研

## HippoRAG 2

核对的是 OSU-NLP-Group/HippoRAG 的 `main`，提交 `d5c8329422e0a0b834a15874545cb6a74b4f9b26`。

| 源码位置 | 对接结论 |
| --- | --- |
| [main.py](https://github.com/OSU-NLP-Group/HippoRAG/blob/d5c8329422e0a0b834a15874545cb6a74b4f9b26/main.py) | 实验脚本负责加载语料和配置，调用 RAG 类索引和问答。TraceRAG 适配 Python 类接口。 |
| [HippoRAG.py](https://github.com/OSU-NLP-Group/HippoRAG/blob/d5c8329422e0a0b834a15874545cb6a74b4f9b26/src/hipporag/HippoRAG.py) | `index(docs)` 接受字符串或 `Chunk`。索引经 OpenIE 提取实体和事实，写入向量存储与 igraph 图。构造时从对应工作目录加载图、索引及 chunk 元数据。检索依次做事实召回和重排，并用个性化 PageRank 排序，无事实时走稠密检索。 |
| [misc_utils.py](https://github.com/OSU-NLP-Group/HippoRAG/blob/d5c8329422e0a0b834a15874545cb6a74b4f9b26/src/hipporag/utils/misc_utils.py) | `Chunk` 可带 `source_id` 和 `metadata`。 `retrieve([question], num_to_retrieve=k)` 的 `QuerySolution` 提供 `docs`、`doc_scores` 和 `doc_metadata`，B 用 metadata 映射回 TraceRAG 的版本键和字节区间。 |
| [embedding_store.py](https://github.com/OSU-NLP-Group/HippoRAG/blob/d5c8329422e0a0b834a15874545cb6a74b4f9b26/src/hipporag/embedding_store.py) · [配置](https://github.com/OSU-NLP-Group/HippoRAG/blob/d5c8329422e0a0b834a15874545cb6a74b4f9b26/src/hipporag/utils/config_utils.py) | 图和 passage、entity、fact 向量存储共同组成索引视图，构建和加载要使用兼容的配置、工作目录与工件。 |
| [requirements.txt](https://github.com/OSU-NLP-Group/HippoRAG/blob/d5c8329422e0a0b834a15874545cb6a74b4f9b26/requirements.txt) · [setup.py](https://github.com/OSU-NLP-Group/HippoRAG/blob/d5c8329422e0a0b834a15874545cb6a74b4f9b26/setup.py) | 基础依赖包括 OpenAI/LiteLLM、PyTorch、Transformers、igraph、NumPy、Pandas/PyArrow 等。vLLM 属于可选路线。真实依赖由 B 在自己的环境验证并记录，骨架检查无需安装。 |

上游 `qa(queries: list[QuerySolution])` 接受已准备的上下文，而字符串输入的 `rag_qa` 会自行召回。C 可以复用上游 QA 或封装自己的引用提示词，用 A 传入的已验片段生成结构化的引用 ID。上游 `qa` 返回自然语言答案，引用 ID 校验由 TraceRAG 补齐。[QA 与检索源码](https://github.com/OSU-NLP-Group/HippoRAG/blob/d5c8329422e0a0b834a15874545cb6a74b4f9b26/src/hipporag/HippoRAG.py)

## FabricSharp 与 LineageChain

核对的是 ooibc88/FabricSharp 的 `master`，提交 `b6011f90c41b79d670fc52d6ee6f92f8046c6674`。

| 源码位置 | 核对结果 |
| --- | --- |
| [根目录与 README](https://github.com/ooibc88/FabricSharp/tree/b6011f90c41b79d670fc52d6ee6f92f8046c6674) | FabricSharp 是 Fabric 2.2 的分支，代码包括 `core/`、`orderer/`、`cmd/` 等。README 给出定制 peer/orderer 镜像构建方式，并描述 ProvLevelDB 和依赖 ForkBase 的 UstoreDB。 |
| [token.go](https://github.com/ooibc88/FabricSharp/blob/b6011f90c41b79d670fc52d6ee6f92f8046c6674/provenance_chaincode/token/token.go) · [示例 go.mod](https://github.com/ooibc88/FabricSharp/blob/b6011f90c41b79d670fc52d6ee6f92f8046c6674/provenance_chaincode/token/go.mod) | 示例链码有单独的 Go module，以定制 `github.com/RUAN0007/fabric-chaincode-go/shim` 启动。链码经 `Invoke` 分派，示例在 `Refund` 调用 `Hist`，在 `Blacklist` 调用 `Hist`、`Backward`、`Forward`。 |
| [根 go.mod](https://github.com/ooibc88/FabricSharp/blob/b6011f90c41b79d670fc52d6ee6f92f8046c6674/go.mod) · [LineageChain 论文](https://www.comp.nus.edu.sg/~ooibc/lineagechain.pdf) | 核心仓库与示例链码是独立 Go 依赖边界。LineageChain 在底层记录读写依赖并提供版本历史及双向溯源接口。 |

TraceRAG 采用标准 Hyperledger Fabric 2.5 系列与官方 Fabric Gateway Go 客户端。D 用常规链码状态键显式存储版本事件、前序版本和声明的依赖边，利用这些记录重建历史视图。链码不改 peer、orderer、存储引擎或 shim，也没有 FabricSharp 的自动读写依赖跟踪、调度或性能特性。答辩和实验应表述为“基于标准 Fabric、借鉴 LineageChain 的应用层溯源”。[官方 Gateway 文档](https://hyperledger-fabric.readthedocs.io/en/release-2.5/gateway.html)
