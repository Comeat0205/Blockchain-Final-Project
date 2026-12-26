# 成员 D 开发进度｜区块链与智能合约

2026-12-26 · 本地分支 `feat/d-integration` · 主分支基线 `f118fcb`

**阶段 3A 已通过。** FastAPI TestClient 驱动 A 的后端，经真实 HTTP 网关访问 Fabric 2.5.12。原文存储、交易确认和引用复验使用实际实现，索引和问答使用 A 提供的模拟组件。尚未验收真实 B、C 与 D 的全链路。复测见 [D 模块说明](../services/blockchain_service/README.md)。

## 本轮联调结果

独立 Docker Compose 项目 `tracerag-d-integration` 从 R0 启动，与原开发网的修订号独立。最终到 R53，无活跃文档。以下按实际执行顺序记录。

| 修订范围 | 验证内容 | 结果 |
| --- | --- | --- |
| R1–R6 | A 的 fabric_smoke 在字符集修复前后各一次 | 真实凭据、中文来源、撤销原因、原文字节与 SHA-256、幂等、冲突、历史和引用通过。模拟答案从周五变为周日，撤销后证据不足。 |
| R7–R11 | D 原有验收 | 发布、同版本竞争、历史重放、撤销和重发通过。 |
| R12–R18 | [多文档与快照](../services/blockchain_service/tests/integration_d.py) | 两文档并发发布均成功，第三份文档依赖二者。调换依赖顺序重放返回同一事件。上游更新和撤销后下游仍有效，原快照不变。 |
| R19–R20 | 真实故障恢复 | 停网关时 A 返回 503 DEPENDENCY_UNAVAILABLE，停 Peer 时快照查询返回同一错误。停 Orderer 写入返回 503 COMMIT_UNKNOWN，恢复后以原请求重试并重放，只产生一次发布，随后撤销。 |
| R21–R50 | [本地性能测试](../services/blockchain_service/tests/benchmark_d.py) | 18 笔串行变更、6 笔双并发发布和 6 笔清理撤销。 |
| R51–R53 | [原文完整性](../services/blockchain_service/tests/evidence_d.py) | R51 引用在 R51 通过，在 R52、R53 拒绝。仅向临时原文追加一个字节后，R51 复验也拒绝且问答证据不足。原文缺失返回 503，恢复原始字节后再次通过。 |

链上交易回执（联调网）：

| 修订 | 操作 | Fabric TxID |
| --- | --- | --- |
| R19 | 故障恢复发布 | `042ec2871ed30ca773de62d1d35543d92a0df809bbfab7d20e43da597f3b95a2` |
| R51 | 发布 | `da7a8bc456c8df7bbfdcd6dc6e35fbab483d689abf91f7d4203d2840276d37a2` |
| R52 | 更新 | `ae81e25591cedc4077c1f5a1a197dc4f75f8da98323b15ca218c7b19535907fa` |
| R53 | 撤销 | `9448119483c4e8a5fc24d7406caa5442a64fcb23e75a0710550125a7c29c737e` |

**编码修复。** 旧网关未声明响应字符集。Windows PowerShell 对同一 R1 标题返回 18 个错误解码字符，Python 读取正常。网关显式返回 `application/json; charset=utf-8` 后，原账本直接读回“中文联调公告”，无需重写数据。

**接口提案评审。** [文档列表和知识图谱提案](contracts/proposals/document-list-and-knowledge-graph.md)所需的 D 侧快照已满足按 doc_id 升序、每文档一个有效版本、空数组、历史固定和未来修订号 400 的要求。A 应将省略的修订号映射为 null，将 records 映射为 items，并用响应的实际修订号约束 B 的图谱投影。D 无需新增接口。公开路由与图谱投影未在此轮测试。

## 本地性能基线

Windows Docker Desktop，单组织、单 Peer、单 Orderer，出块超时 500 ms。使用 HTTPX 复用连接，计时包含请求、网关和交易确认或查询，截止响应体接收完毕。两次读测均查询空有效视图和同一文档的 3 条历史。单位为毫秒。

| 操作 | 样本数 | 中位数 | P95 |
| --- | ---: | ---: | ---: |
| 发布 | 6 | 547.41 | 553.14 |
| 更新 | 6 | 551.01 | 553.56 |
| 撤销 | 6 | 550.62 | 559.72 |
| R23 快照 | 12 | 23.65 | 27.05 |
| R38 快照 | 12 | 34.16 | 37.66 |
| R23 历史 | 12 | 24.23 | 28.12 |
| R38 历史 | 12 | 33.50 | 36.63 |

2 个工作线程提交 6 份独立文档，6/6 有效提交，耗时 3.295 秒，实测 1.821 TPS。样本较小，最近秩 P95 等于各组最大值。全局修订号竞争会导致重试，历史重放成本随事件数增加。该结果只反映本机本轮负载，不能推断容量上限。

回归通过 5 个 Go 单测、go vet、6 个共享测试及 35 个 A 后端测试。FastAPI TestClient 提示 HTTPX 适配将弃用，当前运行通过。

## 后续验证

- 与 A、B、C 验证真实索引视图、模型输出及多跳引用。当前只验证了模拟问答下的链上证据。
- 真实停机覆盖了排序服务不可用和恢复重放，尚未单独注入交易已落块但回执丢失的故障。单组织环境未覆盖多组织背书和高可用。

## 已交付

| 模块 | 实现与验证范围 |
| --- | --- |
| [测试网络](../services/blockchain_service/network/) | Docker Compose 启动单应用组织、单 Peer、单 Raft 排序节点。脚本生成测试身份、创建通道、部署外部链码并查询快照检查就绪状态。重启后可读回首轮 5 笔有效业务事件。 |
| [Go 链码](../services/blockchain_service/chaincode/)与[账本逻辑](../services/blockchain_service/ledger/) | 记录文档哈希、来源、前序版本和显式依赖。发布、更新、撤销原子更新版本状态、事件、全局修订号和幂等记录。撤销不恢复旧版本，也不级联撤销依赖方。 |
| [HTTP 网关](../services/blockchain_service/gateway/) | Bearer 认证，使用官方 Go SDK 连接 Peer。写入等待有效提交，查询在一次 Evaluate 中固定修订号。并发读写冲突最多尝试 3 次。 |
| [测试与复现](../services/blockchain_service/README.md) | 提供 PowerShell 启动脚本、离线单测、真实网络验收脚本和查询示例。无需启动 A、B、C 或 E 的服务。 |

## 第一阶段独立测试记录（原开发网）

本地首轮测试从空账本开始。以下交易 ID 仅对应本机测试网，其他环境复跑时会不同。

| 修订号 | course-notice 的操作 | 当时有效版本 | Fabric 交易 ID |
| --- | --- | --- | --- |
| R1 | 首次发布 | V1 | `4c0bbcd2e80b2e5b7bae166f72d69d7e087420afd7013d119c0f84781e23abff` |
| R2 | 两次并发更新中一次成功 | V2 | `bf640f6d621f559e6b7abdcfeb0084d0fa4101d98332a2e67d0fcd4ffed07ddd` |
| R3 | 撤销 V2 | 无 | `415cdd5672c2cd8202bf8c30037c6ee00ff86d3d1ee4148e40430dd361e187e4` |

撤销后回查 R1、R2 仍能取得对应记录。R4 重新发布分配 V3，R5 再次撤销。第二轮使用新文档，Peer 日志记录了 `MVCC_READ_CONFLICT`，两个并发请求分别得到 201 和 409。

- 4 个 Go 单测及 `go vet ./...` 通过。离线覆盖历史快照、依赖排序和重放、非法输入、提交结果未知等错误映射。
- 仓库 5 个 Python 共享契约测试通过。
- [真实网络验收脚本](../services/blockchain_service/tests/fabric_test.py) 两轮通过，按共享 Schema 校验响应。每次执行新增 5 个有效修订，建议在无其他写入的测试网上运行。

## 与 A 的接口约定

网关默认地址为 `http://127.0.0.1:8081`。A 与 D 在本地配置相同的 `TRACERAG_GATEWAY_TOKEN`，请求携带 Bearer 令牌。完整字段见[内部 OpenAPI](../contracts/gateway.openapi.json) 和[共享 Schema](../contracts/schemas.json)。

| 接口 | 联调检查点 |
| --- | --- |
| POST /internal/v1/documents/{doc_id}/versions | A 保存原文并计算 SHA-256，只发送哈希和元数据。首次 expected_version 传 null，后续传最后发布版本号。验证响应包含真实交易 ID。 |
| POST /internal/v1/documents/{doc_id}/versions/{version}/revoke | 仅撤销当前活跃版本。核对最新视图移除该文档，原历史视图保持可查。 |
| GET /internal/v1/documents/{doc_id}/history | A 核对事件顺序、版本关系、撤销原因和交易 ID。 |
| POST /internal/v1/versions/resolve | 查询最新时显式传 as_of_revision 为 null。A 固定返回的 ledger_revision，供本次检索、核验和引用复验使用。 |
