# TraceRAG · 版本感知的可信知识问答

TraceRAG 是同济大学区块链导论期末项目，用于回答课程通知、规章或其他持续更新的文档中的问题。系统在指定账本快照下查找有效资料，结合知识图谱支持跨文档检索，并为答案给出可追溯到原文、文档版本和 Fabric 发布交易的引用。

## 系统架构

```mermaid
flowchart LR
    E["E · 知识库 / 问答 / 图谱"] --> A["A · FastAPI"]
    F["F · 评测客户端"] --> A
    A --> D["D · 私有 HTTP 网关"]
    D --> L["Fabric · 版本、哈希和交易事件"]
    A --> R["链下 · UTF-8 原文"]
    A --> B["B · HippoRAG 2 构图及索引"]
    B --> I["链下 · 快照图谱、向量和来源映射"]
    A --> C["C · 检索、证据链及答复"]
    C --> I
    B --> M["百炼 · 模型服务"]
    C --> M
    F --> N["独立 Dense RAG / 原始 HippoRAG"]
```

后端先固定账本快照，再选择只含该快照有效版本的索引。B 使用 HippoRAG 提取知识和构建图谱，C 召回候选并处理多跳证据；A 核对链上文档哈希及链下片段后，才允许候选进入答案生成。引用 ID 必须属于当次核验通过的集合。更新和撤销影响最新视图，旧快照及其原文和历史引用可继续回查。知识图谱页面可查看事实来源，并按对应修订号复验。[架构、数据边界与技术局限](docs/architecture.md)

| 成员 | 负责模块 |
| --- | --- |
| A | [后端 API、流程与证据核验](apps/backend/README.md) |
| B | [文档分块、HippoRAG 构图和索引](services/knowledge_service/indexing/README.md) |
| C | [检索、证据链、百炼问答](services/knowledge_service/retrieval/README.md) |
| D | [Fabric 链码、版本账本和私有网关](services/blockchain_service/README.md) |
| E | [前端知识库、问答和图谱](apps/frontend/README.md) |
| F | [数据集](datasets/README.md)、[两种基线和评测工具](experiments/README.md) |

```text
apps/                         backend、frontend
services/knowledge_service/   indexing、retrieval
services/blockchain_service/  chaincode、ledger、gateway、network
contracts/                     公共和私有 HTTP 契约
infrastructure/                隔离部署与验收脚本
datasets/、experiments/         数据、独立基线和评测
tests/、docs/                   跨模块测试和交付文档
runtime/                       本机原文、索引、配置和结果
```

## 从新克隆启动

需要 Git、Python 3.10、Docker Desktop（Linux 容器，Compose 2.24.4+）和 Node.js 22.12+。Fabric 测试网使用 2.5.12，容器构建 Go 1.24.13。完整模式使用固定 HippoRAG 上游提交和 OpenAI SDK 3.76.1。

1. 克隆仓库并进入根目录。按照[首次安装步骤](docs/local-integration-deployment.md#启动检查与停止)建立 Python 环境、检出固定上游、安装依赖，填写本地百炼模型配置并在终端安全输入已授权密钥。示例模型为 `qwen-flash` 和 `qwen3.7-text-embedding`。

```powershell
git clone https://github.com/Comeat0205/Blockchain-Final-Project.git TraceRAG
Set-Location TraceRAG
```

2. 在配置密钥的 PowerShell 窗口启动 Demo。Fabric 已运行时用 `-Action Backend`；首次启动用 `Start`。

```powershell
& '.\infrastructure\local-integration.ps1' -Profile Demo -Action Start -Mode Full -BackendPort 8001
```

3. 在新窗口配置并启动前端。如果已有 `.env.local`，只核对下列两项。

```dotenv
VITE_TRACERAG_MODE=real
VITE_TRACERAG_API_BASE_URL=http://127.0.0.1:8001
```

配置文件位于 `apps/frontend/.env.local`。

```powershell
Set-Location apps/frontend
npm ci
npm run dev -- --port 5174 --strictPort
```

打开 [前端工作台](http://127.0.0.1:5174) 或 [Demo API 文档](http://127.0.0.1:8001/docs)。默认 Demo 后端端口为 8000，交付演示命令覆盖为 8001。Demo 使用网关 8181 和 `runtime/demo`；Eval 使用后端 8002、网关 8281 和 `runtime/eval`。回环地址供本机访问。启动、检查、停止和故障处理见[答辩演示手册](docs/demo-guide.md)与[部署说明](docs/local-integration-deployment.md)。

启动脚本的 `Full` 使用真实 Fabric、HippoRAG 与百炼，`HippoRAG` 使用真实 Fabric 和 HippoRAG、模拟生成，`FabricMock` 使用真实 Fabric 和模拟 AI，`Mock` 全部模拟。模式由健康响应中的账本模式和检索、生成模式头共同确认。

## 八个公共 API

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/v1/health` | 就绪与运行模式 |
| GET | `/api/v1/documents` | 最新或指定修订号的有效文档 |
| POST | `/api/v1/documents/{doc_id}/versions` | 发布或更新 |
| GET | `/api/v1/documents/{doc_id}/history` | 版本历史 |
| POST | `/api/v1/documents/{doc_id}/versions/{version}/revoke` | 撤销当前版本 |
| GET | `/api/v1/knowledge-graph` | 快照图谱与证据来源 |
| POST | `/api/v1/query` | 最新或历史快照问答 |
| POST | `/api/v1/citations/verify` | 指定快照的引用复验 |

文档列表和图谱已是正式接口，空视图返回 200 及空集合。[公共 OpenAPI](contracts/public.openapi.json) · [共享协议](contracts/README.md) · [后端调用说明](apps/backend/README.md)

## 回归测试

从根目录使用已安装依赖的 Python 3.10。必要时安装 [后端测试依赖](apps/backend/tests/requirements.txt)。F 的测试单独执行，避免与其他目录的同名测试模块冲突。

```powershell
$py = '.\runtime\.hipporag-venv\Scripts\python.exe'
& $py -m pytest -q tests apps/backend/tests services/knowledge_service/indexing/tests services/knowledge_service/retrieval/tests
& $py -m pytest -q experiments/tests
```

Go 网关或链码单测从 `services/blockchain_service` 执行 `go test ./...`，容器方式见 [D 的说明](services/blockchain_service/README.md#验收)。前端从 `apps/frontend` 运行 `npm test`、`npm run test:ui`、`npm run test:backend` 和 `npm run build`。浏览器和 Mock 联调环境的配置见 [E 的说明](apps/frontend/README.md#验证)。真实模型测试按各模块的显式配置单独运行。

## 交付与实验状态

核心系统已完成真实 Fabric、HippoRAG、百炼和浏览器全流程验收。F 在独立 Eval 环境完成有效语料和历史混合两种正式对照，共 41 条问答观测、40 个不同任务。有效语料组中，TraceRAG、Dense RAG 和原始 HippoRAG 2 的严格 EM 分别为 27/29、26/29 和 27/29。历史混合组仍采用同一批 TraceRAG 预测，两条基线分别为 15/29 和 17/29。TraceRAG 返回的 34 条引用均通过指定快照下的 Fabric 模式复验。

历史混合组比较的是有效版本隔离在本次合成语料中的作用。Fabric 为这些版本状态和引用提供了可回查的事件、交易回执及原文核验依据。两组结果、指标分母、中断记录和待归档补件见[最终验收与证据索引](docs/final-acceptance.md#正式对照实验)。早期三题真实冒烟及模拟账本开发诊断另行记录。

- [最终验收清单与功能版本](docs/final-acceptance.md)
- [答辩演示手册](docs/demo-guide.md)
- [F 正式评测交接](docs/f-formal-evaluation-guide.md)
