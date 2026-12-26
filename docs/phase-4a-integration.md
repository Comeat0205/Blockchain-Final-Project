# 阶段 4A · E/F 联调与环境隔离

[公共 OpenAPI](../contracts/public.openapi.json) 是接口来源，包含健康检查、文档列表、发布或更新、文档历史、撤销、知识图谱、问答及引用复验。各成员通过后端 HTTP 接入。

## 启动与环境隔离

按 [演示与实验部署说明](local-integration-deployment.md) 启动。两套环境可在同机并行，分别使用独立的 Compose 项目、私有网关端口、账本卷、原文和索引目录。接口示例中的地址适用于演示环境，实验环境使用 `http://127.0.0.1:8002`。

## E · 页面接入

当前仓库只有 [API 客户端](../apps/frontend/src/api.mjs) 和 [模拟响应](../apps/frontend/mocks/scenarios.json)。E 可沿用原六个方法，加上两个读取方法，并负责页面和交互。浏览器来源必须与允许值完全一致，包括协议、主机和端口。若开发服务器使用 `localhost`，则在后端配置中显式加入 `http://localhost:5173`。多来源用逗号分隔。

```javascript
const base = "http://127.0.0.1:8000/api/v1";
const params = new URLSearchParams({ as_of_revision: "2" });
const documents = await fetch(`${base}/documents?${params}`);
params.set("doc_id", "course-notice");
params.set("limit", "100");
const graph = await fetch(`${base}/knowledge-graph?${params}`);
// 先检查 response.ok，再解析响应体或显示 code/message。
```

示例修订号应替换成用户选取的实际修订号，默认视图可省略该参数。刷新同一页面的列表和图谱时，固定使用列表响应中的修订号。图谱响应的 `truncated` 用于显示结果是否被截断。`mode` 表示账本模式。混合及全真实入口的图谱响应头 `X-TraceRAG-Knowledge-Mode` 区分 `mock` 和 `hipporag`，问答用 `X-TraceRAG-Generation-Mode` 区分 `mock` 和 `bailian`。纯模拟入口的 `mode: mock` 已表明全部为模拟。

问答引用用回答所带的 `ref` 和 `ledger_revision` 复验。图谱边的任一 `evidence_refs` 可用该图谱快照的修订号复验。发布或更新的交易 ID 来自写响应中的 `event.tx_id`，问答引用的发布交易 ID 来自 `publication_tx_id`。界面按响应处理 409 冲突、503 依赖或索引问题，以及 200 的 `insufficient_evidence`。

## F · 评测接入

现有数据只有示例版本操作及 QA，[实验接口](../experiments/ports.py) 尚无评测实现。F 负责版本化数据、基线和指标。本轮交付真实后端的接口及环境约定。

1. 用 `GET /documents` 记录实验起始修订号。提交版本化数据按操作顺序保存真实 `event.revision`、`event.tx_id` 和逻辑修订号的映射。重试写请求沿用原 `operation_id` 和载荷。
2. 每条问题发送 `POST /api/v1/query`，将逻辑修订号转换成实际 `as_of_revision`，固定 `top_k`。保存原始预测、请求耗时、状态、引用文档与版本，并使用对应修订号自动复验。
3. 分开记录 HTTP 错误和正常弃答。索引正在构建时 A 返回 `503 DEPENDENCY_UNAVAILABLE`，当前消息为 `Index view is not ready.` 或 `Index view is building.`。正式评测分别记录预热与热态延迟。其他依赖错误另行记录；公共错误码用于识别依赖故障，部分模型和网关故障需结合具体消息确认。
4. 固定数据集、模型与端点、配置、分块规则、检索预算、版本可见范围和代码提交。普通向量 RAG、原始 HippoRAG 2 和 TraceRAG 使用同一 QA 与版本标注，并记录各方法可见的语料范围。等 F 提供基线和评测入口后，先用小样本验证版本映射、指标和故障分类。

## B 工件边界

A 读取按版本集合和配置确定的索引目录，使用 B 的 manifest、配置及来源验证函数校验 `fact_sources.json`、`source_map.json` 和快照身份。图谱查询可触发缺失视图的现有构建流程；读取已发布投影只解析 JSON。损坏投影返回 503，图谱读取不会反复触发重建，已有问答的索引恢复流程可处理损坏索引。投影聚合相同有向三元组的独立有效来源，`doc_id` 匹配一条有效来源即可保留关系及其他有效来源。

B 需确认这两个工件的字段与兼容策略，重点是三字符串 `triple`、源记录的 `chunk_id`、版本、字节区间及哈希。若 B 后续提供正式导出函数，A 可在同一适配层迁移。E 需在实际页面确认展示字段、来源链接与默认关系数。这两项确认以及浏览器与正式评测联调留待下一阶段。
