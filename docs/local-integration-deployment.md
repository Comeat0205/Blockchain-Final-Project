# E 演示与 F 实验环境

两套配置沿用 [D 的部署脚本](../services/blockchain_service/network/start.ps1)。启动辅助脚本只为每个环境设定 Compose 项目、私有网关地址、后端地址和数据位置。

交付演示从 [Demo 操作手册](demo-guide.md) 开始，其中用 `-BackendPort 8001` 覆盖脚本的 Demo 默认端口 8000。Eval 的 8002 无需覆盖。已完成 A 的本机部署验收，其他机器首次克隆须独立安装依赖、配置模型和创建账本。

| 用途 | 启动参数 | Compose 项目 | 后端地址 | 私有网关地址 | 数据目录 |
| --- | --- | --- | --- | --- | --- |
| E 演示 | `Demo` | `tracerag-demo` | `http://127.0.0.1:8000` | `http://127.0.0.1:8181` | `runtime/demo` |
| F 实验 | `Eval` | `tracerag-eval` | `http://127.0.0.1:8002` | `http://127.0.0.1:8281` | `runtime/eval` |

各项目有自己的 Docker 网络（默认分别为 `10.252.231.16/28`、`10.252.231.32/28`）、账本卷、证书卷、构建产物及网关令牌。共用的两个外部卷仅用于 Go 依赖与编译缓存。原文位于各自的 `documents/`，索引位于各自的 `indexes/`。旧的独立 Fabric 网络仍可使用 8081。

## 启动、检查与停止

使用支持 `!override` 的 Docker Compose（2.24.4 或以上）。首次克隆后，在仓库根目录准备 Python 3.10 环境、固定版本的 HippoRAG 和本地百炼配置。已有相同环境时可跳过安装。

```powershell
py -3.10 -m venv runtime/.hipporag-venv
git clone https://github.com/OSU-NLP-Group/HippoRAG.git runtime/.hipporag-upstream
git -C runtime/.hipporag-upstream checkout d5c8329422e0a0b834a15874545cb6a74b4f9b26
$py = '.\runtime\.hipporag-venv\Scripts\python.exe'
$requirements = @(
    '-r', 'apps/backend/requirements.txt',
    '-r', 'services/knowledge_service/indexing/requirements.txt',
    '-r', 'services/knowledge_service/retrieval/requirements.txt'
)
& $py -m pip install -e runtime/.hipporag-upstream @requirements
& $py -m pip check
if (!(Test-Path 'runtime/hipporag.bailian.json')) {
    Copy-Item 'apps/backend/hipporag.bailian.example.json' 'runtime/hipporag.bailian.json'
}
```

在本地 JSON 填写百炼工作空间的兼容端点。演示示例使用 `qwen-flash` 和 `qwen3.7-text-embedding`，详见[后端说明](../apps/backend/README.md)。启动脚本默认读取 `runtime/hipporag.bailian.json`，也可通过 `-ModelConfig` 指定其他本地配置，通过 `-Python` 指定其他已配置的解释器。

F 的已验收正式运行在独立 Eval 上使用 `qwen3.8-flash` 和 `qwen3.7-text-embedding`，具体提交、分块和检索参数见[正式实验验收](final-acceptance.md#正式对照实验)。需要复现时，为 Eval 单独指定授权的模型配置，并核对端点、账本初始状态和缓存身份。实际修订号以本次运行的回执为准。

从仓库根目录打开两个 PowerShell 窗口，分别启动一套环境。在每个需要真实 AI 的窗口设置百炼密钥。

```powershell
# 仅在当前窗口尚无百炼密钥时执行这段输入。
if (!$env:OPENAI_API_KEY) {
    $key = Read-Host '输入百炼 API Key' -AsSecureString
    $env:OPENAI_API_KEY = ([PSCredential]::new('bailian', $key)).GetNetworkCredential().Password
    Remove-Variable key
}
Remove-Item Env:OPENAI_LOG -ErrorAction SilentlyContinue
```

```powershell
# 窗口一
& '.\infrastructure\local-integration.ps1' -Profile Demo -Action Start
# 窗口二
& '.\infrastructure\local-integration.ps1' -Profile Eval -Action Start
```

也可用 `-Action Fabric` 先启动指定账本，再用 `-Action Backend` 启动后端。两套账本已启动时使用 `Backend` 可省去重新部署网关。网关令牌保存在对应的忽略目录下的 `gateway.token`，启动脚本自动读取。启动模式默认 `Full`，可换成 `HippoRAG`（真实图谱、模拟生成）、`FabricMock`（真实账本、模拟 AI）或 `Mock`（全模拟，无需 Docker 或百炼）。全模拟使用独立的 `runtime/demo-mock` 或 `runtime/eval-mock`。

如果默认后端端口被占用，启动和检查时传入同一个 `-BackendPort`。例如本机演示验收使用 `-BackendPort 8001`，E 的访问地址也相应改为 `http://127.0.0.1:8001`。私有网关地址保持 8181。

```powershell
& '.\infrastructure\local-integration.ps1' -Profile Demo -Action Check
& '.\infrastructure\local-integration.ps1' -Profile Eval -Action Check
# 检查全模拟后端时增加 -Mode Mock。
```

检查脚本读取后端健康、有效文档列表和真实网关快照。两个真实账本都运行时，可使用下面的隔离测试。它只通过 A 的公开 API 写入并撤销合成文档，不构图或调用模型。运行期间应暂停其他写入，脚本会在两边留下测试发布和撤销的历史事件。

```powershell
& '.\runtime\.hipporag-venv\Scripts\python.exe' -B -m infrastructure.check_isolation
# Demo 改用 8001 时加 --demo-port 8001，Eval 改端口时加 --eval-port。
```

停止指定后端时，在相应前台窗口按 Ctrl+C，然后对相应环境运行 `-Action Stop`。停止操作保留卷、原文、索引和令牌。恢复时使用原项目名与配套目录。若默认子网与本机已有网络重叠，首次启动前为相应配置传入未占用的 `-Subnet`，后续使用同样的配置。Go 依赖下载受限时可在本地会话配置 `TRACERAG_GO_PROXY` 后重试。

## 客户端访问

后端日志在启动脚本所在窗口，前端日志在 Vite 窗口。排查容器时可先运行 `docker ps --filter label=com.docker.compose.project=tracerag-demo`，再用 `docker logs --tail 100 tracerag-demo-gateway-1` 查看最近的网关错误。Eval 使用对应的 `tracerag-eval` 项目和网关名。分享日志前移除工作空间标识、凭据和不必要的原文。端口可用但返回错服务时，先核对 API 健康响应和运行模式。

- 同机开发时，E 将 API 客户端的 `baseUrl` 设为 `http://127.0.0.1:8000`，F 的 `TRACERAG_BACKEND_URL` 使用 `http://127.0.0.1:8002`，请求路径从 `/api/v1` 开始。E 默认允许来自 `http://127.0.0.1:5173` 和 `http://localhost:5173` 的浏览器请求。其他浏览器来源通过 `-FrontendOrigins` 配置完整地址。
- 不同电脑可各自运行对应配置。若访问 A 所在电脑上的环境，使用已获授权的 SSH 主机通过认证的本地端口转发。以下两条命令分别在 E、F 客户端执行，替换命令末尾的主机地址。若本机端口已占用，可改左侧的本地端口，并更新客户端地址。

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8000:127.0.0.1:8000 user@approved-ssh-host
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8002:127.0.0.1:8002 user@approved-ssh-host
```

后端及网关均只绑定回环。远程成员仅转发后端端口，网关令牌和百炼密钥留在运行后端的主机。当前后端面向本地联调，公网部署需要另外确认认证与访问控制。

## E 的小规模真实演示

复用 [样本文档](../datasets/samples/documents.json) 和 [样本问题](../datasets/samples/qa.jsonl)。先启动 `Demo` 的 `Full` 模式。在另一个 PowerShell 窗口使用下面的初始化命令。每次演示生成新的文档 ID 和操作 ID，在同一轮内重试写请求会沿用操作 ID。样本不含真实个人信息。

```powershell
$base = 'http://127.0.0.1:8000/api/v1'
$sample = Get-Content -Raw -Encoding UTF8 'datasets/samples/documents.json' | ConvertFrom-Json
$doc = 'demo-' + [Guid]::NewGuid().ToString('N').Substring(0,12)
$path = "/documents/$doc/versions"
function Send-TraceJson($url, $payload) {
    $body = [Text.Encoding]::UTF8.GetBytes(($payload | ConvertTo-Json -Depth 12 -Compress))
    Invoke-RestMethod "$base$url" -Method Post -ContentType 'application/json; charset=utf-8' -Body $body
}
for ($i = 0; $i -lt $sample.operations.Count; $i++) {
    $sample.operations[$i].payload.operation_id = "$doc-$i"
}
```

1. 发布 V1，记下 `$r1 = (Send-TraceJson $path $sample.operations[0].payload).event.revision`。读取 `$base/documents` 和 `$base/knowledge-graph?doc_id=$doc&as_of_revision=$r1`。首次读取冷图谱可能返回索引未就绪或构建中，稍后重试同一读请求。
2. 运行 `$answer = Send-TraceJson '/query' @{question='课程实验在哪一天提交？'; as_of_revision=$r1; top_k=1}`。检查回答和引用，再用 `Send-TraceJson '/citations/verify' @{ref=$answer.citations[0].ref; ledger_revision=$answer.ledger_revision}` 复验。
3. 更新 V2，记下 `$r2 = (Send-TraceJson $path $sample.operations[1].payload).event.revision`。以实际 `$r2` 查最新版本的图谱及答案，再以 `$r1` 查历史视图。文档事件入口是 `$base/documents/$doc/history`。
4. 执行 `Send-TraceJson "$path/2/revoke" $sample.operations[2].payload`。最新图谱中应没有这个文档支持的关系，最新列表也不再包含它。若没有其他文档支持问题，最新问答应弃答。历史引用继续用原修订号复验。

F 的数据映射、预测与错误记录约定见 [4A 联调说明](phase-4a-integration.md#f--评测接入)。实验导入和基线运行使用 Eval 地址。

## 本机准备验收

Demo 在 8001、Eval 在 8002 同时运行，使用两套真实 Fabric 和 `FabricMock` 后端。两套账本均从 R0 开始，各自在 R1 发布、R2 撤销同一逻辑 ID 的隔离测试文档。任一侧写入时，另一侧的修订号、有效文档列表和对应原文字节状态保持一致。两个环境各自生成了模拟索引工件，路径和索引身份不同。

停止 Eval 后，Demo 的健康检查和 R2 仍可用；重启 Eval 后，R2 从原账本恢复。验收结束后已停止两个验收后端，保留 Fabric 容器及其卷。此轮未调用百炼；E 的浏览器联调、F 的真实实验和跨机 SSH 连通性待相应成员及已授权主机准备好后验证。
