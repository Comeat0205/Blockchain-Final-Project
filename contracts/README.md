# 共享契约

A 维护此目录，接口两端共同评审。[public.openapi.json](public.openapi.json) 供 A、E、F 使用，[gateway.openapi.json](gateway.openapi.json) 供 A、D 使用。两个 OpenAPI 3.1 文件共享 [schemas.json](schemas.json) 的 JSON Schema。Python 进程内接口在 [models.py](models.py)，HTTP 适配器负责映射数据类、可空字段和数组。

## 公开 HTTP

| 方法与路径 | 用途 | 正常响应 |
| --- | --- | --- |
| `GET /api/v1/health` | 后端就绪情况 | 200 |
| `POST /api/v1/documents/{doc_id}/versions` | 发布或更新 | 201，已提交发布事件 |
| `POST /api/v1/documents/{doc_id}/versions/{version}/revoke` | 撤销当前活跃版本 | 200，已提交撤销事件 |
| `GET /api/v1/documents/{doc_id}/history` | 查发布、更新和撤销历史 | 200，按修订号升序 |
| `POST /api/v1/query` | 默认查最新版本，也可按修订号问答 | 200，回答或证据不足 |
| `POST /api/v1/citations/verify` | 用回答中的修订号和片段引用复验 | 200，含复验结论 |

## 网关 HTTP

| 方法与路径 | 用途 |
| --- | --- |
| `POST /internal/v1/documents/{doc_id}/versions` | 提交版本哈希和元数据 |
| `POST /internal/v1/documents/{doc_id}/versions/{version}/revoke` | 提交撤销事件 |
| `GET /internal/v1/documents/{doc_id}/history` | 读取文档变更事件 |
| `POST /internal/v1/versions/resolve` | 在给定修订号或最新修订号解析有效版本集合 |

网关由 A 使用 Bearer 凭据访问，默认仅本地监听。部署时保持私有网络可达，Fabric 身份由网关保管。公开 API 所称“公开”表示对应用客户端开放。课程本地联调绑定环回地址，远程部署的权限机制由 A、D 在实际部署前共同确定。

## 字段与错误

公开 API 的意外服务端错误返回 `500 INTERNAL_ERROR`，消息不包含底层异常详情。已知业务错误和依赖错误继续使用各自的状态码及错误码。

- ID 区分大小写。片段 ID 格式为 `{doc_id}:v{version}:b{start_byte}-{end_byte}`。字节区间使用左闭右开，起止符位于 UTF-8 字符边界，结束位置大于开始位置。证据文本等于原文字节区间解码后的内容。
- JSON 字段统一用 `snake_case`。内容和片段的哈希都是原始字节的 64 位小写十六进制 SHA-256。首版内容字段只接收 UTF-8 可编码的纯文本，保留所有原有字符，不做 Unicode 或换行规范化。来源 URI 为声明的标识，由客户端按安全协议选择是否渲染为链接。
- 写接口对相同操作 ID 和等价载荷返回原成功响应。版本不存在返回 404，前置版本或幂等键冲突返回 409，格式非法或修订号超过链上当前值返回 400。依赖或候选索引未就绪返回 503。错误响应至少包含 `code` 和 `message`。
- `mode: fabric` 的引用和事件携带实际发布交易 ID。`mode: mock` 的交易 ID 为 `null`。验证接口接收原 `ref` 与 `ledger_revision`，实时读取对应的账本视图。真实验证结果为 `verified` 或 `rejected`，后者给出原因。模拟验证的结论固定为 `mock`。
- `top_k` 限制回答引用数，默认 5，范围 1 至 20。A 可以向 C 请求更多候选以应对证据校验失败。缺少有效且被模型引用的片段时，状态为 `insufficient_evidence`，`answer` 为 `null`，`citations` 为空。

调试请求可用 [样本文档](../datasets/samples/documents.json) 和 [模拟响应](../apps/frontend/mocks/scenarios.json)。修改协议时同步更新受影响的接口入口、样例和 [根测试](../tests/)。
