# D · TraceRAG 版本账本

三组织网络、联合背书及故障测试见[多组织验证说明](network/multi/README.md)。以下保留原单组织流程。

在本目录运行。独立验证只需要 Docker Desktop（Linux 容器、Compose v2）、PowerShell 和带 jsonschema 的 Python。构建使用容器内 Go 1.24.13，节点与工具为 Fabric 2.5.12。首次启动需要联网拉取镜像和 Go 依赖。

## 本地运行

```powershell
# 在 services/blockchain_service 下执行
./network/start.ps1
python -m pip install -r ../../tests/requirements.txt  # 已有 jsonschema 可跳过
python tests/fabric_test.py
```

启动脚本复用当前会话的 TRACERAG_GATEWAY_TOKEN，未设置时生成随机值。后续命令在同一个 PowerShell 窗口执行。新窗口重新运行脚本即可更新令牌，保留账本。Docker 项目为 tracerag-d，主机仅开放 127.0.0.1:8081。请勿提交凭据或将这个开发网络暴露给公网。

```powershell
$headers = @{ Authorization = "Bearer $env:TRACERAG_GATEWAY_TOKEN" }
$root = 'http://127.0.0.1:8081/internal/v1'
Invoke-RestMethod "$root/versions/resolve" -Method Post -Headers $headers -ContentType application/json -Body '{"as_of_revision":1}' | ConvertTo-Json -Depth 10
Invoke-RestMethod "$root/documents/course-notice/history" -Headers $headers | ConvertTo-Json -Depth 10
docker compose -f network/compose.yaml stop
```

再次执行启动脚本可恢复。脚本按顺序构建二进制、生成测试身份与通道块、启动排序节点和 Peer、加入通道、安装并批准提交外部链码定义、启动链码和网关，最后读取真实快照。测试网仅有一个应用组织、一个 Peer 和一个 Raft 排序节点。网关使用 Org1 用户身份和 TLS 连接 Peer。外部链码通过 Docker 内网明文通信，节点共享测试证书卷。此配置仅供本机开发，未验证多组织背书和高可用性。

## 验收

- 离线单测可直接运行 `go test ./...` 和 `go vet ./...`。没有本机 Go 时，在启动脚本运行后执行 `docker compose -f network/compose.yaml run --rm -e CGO_ENABLED=1 build go test ./...`。单测用空交易 ID 标识模拟环境，对照 tests/snapshots.json 校验 R0–R3，另测依赖顺序、撤销不级联、非法输入和提交状态未知映射。
- tests/fabric_test.py 调用真实网关并对照 [共享 JSON Schema](../../contracts/schemas.json) 校验响应。测试会写入 5 个有效修订，请在无其他写入的独立测试网执行。首次从空账本创建 course-notice，R1 发布 V1，R2 两个并发更新中一个成功，R3 撤销 V2，R4 重发 V3，R5 撤销 V3。重复运行使用新文档及相对修订号，旧历史保留。每次打印前三笔真实交易 ID。
- 上述独立脚本仅覆盖 D。原文存储、重新计算哈希、引用复验和索引由调用方处理。

## 实现和协议

[内部 OpenAPI](../../contracts/gateway.openapi.json) 定义四个路由，认证头为 Authorization: Bearer <token>。写请求禁止传全文。首次发布 expected_version 为 null，之后为最后发布版本，即使已撤销。查询最新视图按 schema 显式传 as_of_revision 为 null。

ledger/ 在同一笔交易内维护 revision、event、head、version、operation 状态。依赖键排序后比较请求。重放相同请求返回原事件及交易 ID，操作 ID 被不同请求复用返回 409。撤销不回退也不级联。查询在一次 Evaluate 内读取修订号并重放事件，结果按 doc_id 排序。时间复杂度随事件总数线性增长，全局计数器会串行化写入，适合课程规模。

gateway/ 对 MVCC 冲突最多尝试三次，重新校验前置版本。仅在有效提交后返回成功。提交或确认阶段结果未知返回 503 COMMIT_UNKNOWN，调用方应使用相同 operation_id 和请求体重试。离线测试模拟此错误，独立联调网还覆盖停机恢复及相同请求重放。

独立运行 cmd/gateway 时按根目录 .env.example 设置 FABRIC_* 变量及 TRACERAG_GATEWAY_TOKEN，证书和私钥路径指向单个文件。可用 FABRIC_TLS_SERVER_NAME 指定证书主机名，TRACERAG_LISTEN 默认 127.0.0.1:8081。

## 阶段 3A 联调与性能复测

在仓库根目录另开 PowerShell 会话，使用安装了 Python 3.11 的虚拟环境。确保 Docker Desktop 正在运行、主机 8081 空闲。本组测试使用独立 Compose 项目，默认开发网可以保留数据并停止运行。测试开始前该联调账本应没有活跃文档，运行期间不要同时写入。

```powershell
python -m pip install -r apps/backend/tests/requirements.txt
$env:COMPOSE_PROJECT_NAME = 'tracerag-d-integration'
$env:TRACERAG_GATEWAY_URL = 'http://127.0.0.1:8081'
./services/blockchain_service/network/start.ps1
python -m services.blockchain_service.tests.evidence_d
python -m services.blockchain_service.tests.integration_d --faults
python -m services.blockchain_service.tests.benchmark_d
docker compose -f services/blockchain_service/network/compose.yaml stop
```

- evidence_d 复用 A 的 fabric_smoke，在临时目录修改和恢复测试原文。新增 3 个修订，B/C 使用模拟问答。
- integration_d 验证跨文档并发写入、依赖排序、非级联撤销和历史快照，新增 7 个修订。可去掉 --faults 跳过停机测试。启用后会依次停启此项目的 gateway、Peer 和 Orderer，并在恢复后重试同一请求，额外写入 2 个修订。
- benchmark_d 通过本地 HTTP 计时，输出 JSON 格式的延迟和成功吞吐量。6 组串行生命周期和 6 个双并发请求及清理最多新增 30 个修订。测试结束通过撤销清空有效文档，历史交易保留。
- 这些脚本只用于上述专用联调网。如中途失败，请先检查快照和容器状态再重试。不要在共享账本运行。可重新执行启动脚本恢复本地服务。

[联调记录和测量结果](../../docs/member-d-progress.md)
