# TraceRAG

2026 同济大学区块链导论期末项目。TraceRAG 是基于许可链知识溯源与版本感知图检索的可信问答系统。每次问答固定一个账本修订号，在对应文档集合上运行 HippoRAG 2，由后端核验候选证据后再生成答案。

本仓库目前提供开发入口、接口、模拟响应和契约测试。真实链码、索引、问答、前端页面和实验执行器均待各成员实现。

## 目录与分工

```text
.
├── apps/
│   ├── backend/                    A · HTTP API、业务编排与证据核验
│   └── frontend/                   E · 前端、可视化与 API 模拟
├── services/
│   ├── knowledge_service/          B、C · 同一套 HippoRAG 工件与配置
│   │   ├── indexing/               B · 解析、索引构建、持久化与加载
│   │   └── retrieval/              C · 检索、候选证据与答案生成
│   └── blockchain_service/         D · 链码、HTTP 网关与 Fabric 接入
├── contracts/                      A 维护，接口双方共同评审
├── datasets/                       F · 数据集、标注与小样本
├── experiments/                    F · 普通 RAG 基线与自动评测
├── infrastructure/                A、D · 环境配置，B、C 共同维护模型配置
├── tests/                         A 维护，B–F 补充跨模块用例
├── docs/                          A 汇总，A–F 各自维护模块内容
└── runtime/                       A 维护约定，各成员本地生成工件
```

| 成员 | 开发入口 | 第一项交付 |
| --- | --- | --- |
| A | [后端](apps/backend/README.md) | 接通假适配器，跑通发布、固定修订号、校验、生成和引用查询 |
| B | [索引](services/knowledge_service/indexing/README.md) | 固定上游版本，用小语料验证索引保存、重载和证据身份 |
| C | [检索与问答](services/knowledge_service/retrieval/README.md) | 用假索引实现分离接口，用假模型验证只消费核验后的证据 |
| D | [Fabric](services/blockchain_service/README.md) | 实现发布、更新、撤销、历史和快照，接入真实提交回执 |
| E | [前端](apps/frontend/README.md) | 用静态场景完成问答、历史和引用核验界面 |
| F | [数据集](datasets/README.md) · [实验](experiments/README.md) | 固化标注格式，实现单独可跑的稠密 RAG 和 API 评测客户端 |

## 本地检查

从仓库根目录执行。Python 3.10 是知识服务的首选环境，与选定的 HippoRAG 开发方式一致。Node 20 或更新版本可运行前端客户端测试。

```sh
python -m pip install -r tests/requirements.txt
python -m unittest discover -s tests -v
node --test tests/frontend-api.test.mjs
```

上述用例只读仓库小样本，无需启动 Fabric、下载模型或填写密钥。真实接入时从 [.env.example](.env.example) 建立本地设置。运行路径和模型配置见 [环境约定](infrastructure/README.md)。

## 设计与联调

- [上游源码调研](docs/upstream.md)
- [系统架构与业务流程](docs/architecture.md)
- [模块协作、验收与联调顺序](docs/integration.md)
- [Git 分支协作规范](docs/git-workflow.md)
- [共享模型与 HTTP 协议](contracts/README.md)
