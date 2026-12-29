# 三组织 Fabric 本地验证

独立 Compose 项目 tracerag-d-multi。三家业务组织各有一个 Peer、客户端身份、链码服务和网关。排序组织运行三个 Raft 节点。只将网关绑定到本机 18081、18082、18083。测试环境由同一个管理员生成全部密钥，链码服务运行在内部网络，不能据此声称实现了跨机构密钥托管或拜占庭容错。

## 复测

从仓库根目录在同一 PowerShell 会话执行。需要 Docker Desktop Linux 容器、Compose v2 和装有 apps/backend/tests/requirements.txt 依赖的 Python 环境。

```powershell
$n = './services/blockchain_service/network/multi'
& "$n/start.ps1"
& "$n/verify.ps1" -Faults -Benchmark
docker compose -f "$n/compose.yaml" stop
```

每个新会话需重新执行 start.ps1 使网关使用当前会话生成的三个独立令牌。stop 保留卷和历史。专用测试账本应无有效文档，运行时不要并行使用其他写入端。若中断，先查当前快照，由所属组织撤销遗留测试版本。默认验证权限、并发、背书不足和原文完整性。-Faults 会暂停并恢复本项目节点，-Benchmark 会新增 32 次发布及 32 次撤销。单独复测可在启动后执行以下命令，场景可选 permissions、insufficient、evidence、faults、benchmark。

```powershell
python -m services.blockchain_service.tests.consortium permissions
```

## 组织与策略

网关使用各自的 TRACE_ORG1_TOKEN 至 TRACE_ORG3_TOKEN 进行 Bearer 认证。链码从交易签名身份读取 MSP。发起首次发布的组织拥有该文档，后续更新、撤销和操作重试均校验所属组织。其他组织可以读取。撤销不会转移所有权。

首次发布可附加请求头 `X-Trace-Endorsers: Org1MSP,Org2MSP`，按序列出包含所属组织的集合，默认仅所属组织。初始化为七种非空组合预设带状态背书策略的保护键。首次写入同时修改对应保护键，后续通过文档头上的背书策略要求所有指定 Peer 背书。策略固定。Peer 背书代表执行校验，不代表人工审批。基础链码策略允许任一组织背书，共享状态依赖可信 Peer 正确执行链码。

多组织网关提供 `GET /internal/v1/documents/{doc_id}/policy`，返回 owner_msp 和 required_endorsers。令牌不匹配返回 401，越权返回 403，版本冲突返回 409。背书节点不可用可能返回 503。遇到 COMMIT_UNKNOWN 时保留原操作 ID、请求体和背书集合重试，避免重复写入。

## 查询与并发

按文档链接历史事件，每 32 个修订号保存一次有效版本快照，查询从检查点回放后续事件。旧索引缺失时回退到事件回放。检查点增加了存储与写入成本。每个网关串行提交，跨网关遇到 MVCC 冲突最多尝试三次。全局修订号仍限制并行写入。

## 联调边界

保留原单组织入口。新网络使用独立账本。后续由后端根据可信身份选择网关并保存重试参数，前端展示所有权和背书要求，评测侧另行开展统一负载下的数据库对照。不要将网关令牌下发浏览器。

[实测记录](../../tests/consortium-results.md)
