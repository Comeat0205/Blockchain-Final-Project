# TraceRAG 可信知识工作台

知识库、智能问答和知识图谱共用页头的快照选择器。留空或点击「最新」可读取最新数据，输入非负整数并点击「应用」可查看历史修订。回答、关系和复验各自显示本次响应的实际修订号。

## 启动

实测 Node 24.19、npm 11.17，项目要求 Node 22.12 及以上。使用原生 JavaScript 模块、Vite 和 Playwright。以下命令从仓库根目录开始。

```powershell
cd apps/frontend
npm ci
npm run dev
```

打开终端显示的本机地址，通常是 http://127.0.0.1:5173 。默认进入模拟演示。生产构建使用 `npm run build`，输出在 `dist/`。运行 `npm run preview` 可检查构建产物。

## 模拟演示

初始场景是 R2。切换「演示场景」会重新载入所选的演示账本，切换「快照」只改变查询视图。刷新浏览器会重置内存演示账本。

| 演示场景 | 有效版本 | 提问「课程实验在哪一天提交？」 | 图谱 |
| --- | --- | --- | --- |
| R1 初次发布 | V1 | 周五 | 课程实验 → 提交窗口 → 周五 |
| R2 更新版本 | V2 | 周日 | 课程实验 → 提交窗口 → 周日 |
| R3 撤销版本 | 无 | 证据不足 | 空 |

选择 R3 场景，再应用历史修订 1，可检查历史答案的原快照复验和最新快照复验。前者显示模拟复验，后者显示 R3 引用未通过。节点可缩放、平移，点关系标签或下方关系按钮可看证据。模拟问答和关系只使用课程通知样例；自定义文档可演示写入和版本生命周期。原有静态 fixture 入口 `createApi({ fixture })` 仍按方法及完整路径精确匹配。连续写入使用独立的内存适配器。

## 连接 A 的 API

复制 `.env.example` 为 `.env.local`，按实际地址修改，重启 Vite。切换左侧「数据连接」为「后端 API」。该选择在当前标签页内保留，优先于默认模式。

```dotenv
VITE_TRACERAG_MODE=real
VITE_TRACERAG_API_BASE_URL=http://127.0.0.1:8000
```

基址不含 `/api/v1`。远程联调应填写 A 提供的演示后端地址。开发服务器将同源 `/api/v1` 请求代理到配置的基址；静态构建直接请求构建时设置的基址，跨域时需后端允许前端来源并暴露模式响应头。后端文档位于基址的 `/docs`。部署使用 HTTPS 或本机 localhost 以支持 Web Crypto。前端环境变量均为公开配置，只填写地址和模式。

连接面板显示健康响应的账本模式，回答卡另行显示本次检索和生成模式。响应头不可读时标记「未知」。交易 ID、版本、修订号及复验结论取自响应。来源 URI 以文本展示。原快照复验提交原始 ref 和实际修订号；仅在成功获取全局修订号后开放最新复验，点击时重新读取最新快照。

## 文档写入

点击「发布文档」输入 ID、标题、正文及可选 URI。对于已有 ID，在时间线点击「更新版本」或「撤销版本」。从最后一个事件读取版本号，撤销后重新发布也以最后版本为前置条件。历史视图仅供查询。列表不可用时仍可手输 ID 查询历史与管理版本。

连接中断或后端返回提交状态未知时，按钮变为「重试原请求」。后端连接模式下，当前标签页按基址在 sessionStorage 保存待确认请求的操作 ID、路径参数及正文，刷新后可继续处理。已确认的版本和文档列表都从 API 读取。冲突后时间线会刷新，请重新查看版本并确认操作。索引构建中可手动再提交查询。

## 验证

在前端目录运行：

```powershell
npm test
npm run test:ui
npm run build
```

浏览器测试默认使用已安装的 Microsoft Edge；也可安装 Playwright 的 Chromium（`npx playwright install chromium`），并设置 `$env:TRACERAG_BROWSER='chromium'`。UI 测试使用独立端口 15173。

HTTP 联调测试自动启动 A 的 mock 后端和 Vite，使用临时运行目录与独立内存账本。需在仓库根目录建立 Python 虚拟环境并安装依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r apps/backend/requirements.txt
.\.venv\Scripts\python -m unittest discover -s tests -p test_contracts.py
node --test tests/frontend-api.test.mjs
cd apps/frontend
npm run test:backend
```

可通过 `TRACERAG_TEST_PYTHON` 指定已有解释器。端口 18181、15174 须空闲。两组浏览器测试会在结束时关闭各自的服务器。

## 本次联调与给 A 的接口清单

基于 main 提交 `150b88f`，Edge 通过 Vite 代理连接 A 的 FastAPI。六个正式接口均实际发出了 HTTP 请求。独立模拟账本依次返回发布 R1、更新 R2、撤销 R3，交易 ID 均为 null。原始答案为周五，更新后为周日，切回 R1 仍为周五；原快照复验返回 mock，撤销后最新查询返回 insufficient_evidence。

| 请求 / 复现步骤 | 实际结果 | 待 A 提供或确认 |
| --- | --- | --- |
| 后端 API → 知识库，GET /api/v1/documents | 404，目录显示接口待接入，仍可手输 ID 操作 | 正式有效文档列表、实际全局修订号、历史查询；验收后开放真实最新复验 |
| 后端 API → 知识图谱，GET /api/v1/knowledge-graph?limit=100 | 404，页面显示接口待接入 | 正式图谱响应、边的 evidence_refs、截断及索引未就绪响应 |
| 连接 A 的本地 mock 工厂后查看模式 | GET /api/v1/health 为 200，mode=mock，检索和生成响应头缺省，显示未知 | 在独立 Fabric 演示环境提供基址；静态站点跨域时确认 CORS 及模式响应头可见性 |

本次未取得可用的独立 Fabric / HippoRAG / 百炼演示地址。真实交易回执、真实模型答案及两个提案接口的全链路展示仍待验收。收到地址后按上述三次写入顺序记录实际修订号，并用每次实际响应的 ref、ledger_revision 验证历史和最新视图。仅在专用演示账本执行写入。

正式接口见 [公共 OpenAPI](../../contracts/public.openapi.json)，新增查询见 [接口提案](../../contracts/proposals/document-list-and-knowledge-graph.md)。
