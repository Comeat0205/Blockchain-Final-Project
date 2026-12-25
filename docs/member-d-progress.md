# 成员 D 开发进度｜区块链与智能合约

截至 2026-12-25，分支 `feat/d-blockchain`，开发基线 `ca37f37`。

**独立开发和本地测试已完成，可进入 A、D 联调。** 已在真实 Hyperledger Fabric 2.5.12 测试网上验证版本存证、历史快照、幂等重放和并发冲突。尚未接入 A 的后端，未验证整套问答流程。

## 已交付

| 模块 | 实现与验证范围 |
| --- | --- |
| [测试网络](../services/blockchain_service/network/) | Docker Compose 启动单应用组织、单 Peer、单 Raft 排序节点。脚本生成测试身份、创建通道、部署外部链码并查询快照检查就绪状态。重启后可读回首轮 5 笔有效业务事件。 |
| [Go 链码](../services/blockchain_service/chaincode/)与[账本逻辑](../services/blockchain_service/ledger/) | 记录文档哈希、来源、前序版本和显式依赖。发布、更新、撤销原子更新版本状态、事件、全局修订号和幂等记录。撤销不恢复旧版本，也不级联撤销依赖方。 |
| [HTTP 网关](../services/blockchain_service/gateway/) | Bearer 认证，使用官方 Go SDK 连接 Peer。写入等待有效提交，查询在一次 Evaluate 中固定修订号。并发读写冲突最多尝试 3 次。 |
| [测试与复现](../services/blockchain_service/README.md) | 提供 PowerShell 启动脚本、离线单测、真实网络验收脚本和查询示例。无需启动 A、B、C 或 E 的服务。 |

## 验收证据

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

## 与 A 联调的约定和待办

网关默认地址为 `http://127.0.0.1:8081`。A 与 D 在本地配置相同的 `TRACERAG_GATEWAY_TOKEN`，请求携带 Bearer 令牌。完整字段见[内部 OpenAPI](../contracts/gateway.openapi.json) 和[共享 Schema](../contracts/schemas.json)。

| 接口 | 联调检查点 |
| --- | --- |
| POST /internal/v1/documents/{doc_id}/versions | A 保存原文并计算 SHA-256，只发送哈希和元数据。首次 expected_version 传 null，后续传最后发布版本号。验证响应包含真实交易 ID。 |
| POST /internal/v1/documents/{doc_id}/versions/{version}/revoke | 仅撤销当前活跃版本。核对最新视图移除该文档，原历史视图保持可查。 |
| GET /internal/v1/documents/{doc_id}/history | A 核对事件顺序、版本关系、撤销原因和交易 ID。 |
| POST /internal/v1/versions/resolve | 查询最新时显式传 as_of_revision 为 null。A 固定返回的 ledger_revision，供本次检索、核验和引用复验使用。 |

下一轮先跑发布、更新、撤销和历史查询，再检查 A 对 409 冲突及 503 COMMIT_UNKNOWN 的处理。提交结果未知时用原 operation_id 和相同请求重试。最后由 A 结合链下原文验证篡改拒绝、旧引用在 R3 失效及在 R1 可复验。

## 已知限制

- 提交结果未知仅验证了错误映射，尚未通过真实断网复现。单组织测试网未覆盖多组织背书或高可用。
- 历史视图按事件重建，查询成本随事件数量增长。全局修订号会使并发写入竞争同一个状态键，尚未做规模压测。
- Windows PowerShell 查询时观察到中文标题乱码，待核对响应编码与客户端解码。联调时需比较 UTF-8 原始响应与解析后的标题。
