# A · 统一后端

接收 E、F 的 HTTP 请求，协调 B 的解析与索引、C 的检索与生成以及 D 的链上版本核验。向客户端输出统一的文档事件、历史记录、回答及可验证引用。

| 文件 | A 的开发工作 |
| --- | --- |
| [app.py](app.py) | 实现工厂与公共路由，注入三类适配器。建议用 FastAPI 承载 HTTP。 |
| `workflow.py` | 实现发布、更新、撤销、快照查询与问答编排，控制候选校验与引用白名单。 |
| `storage.py` | 原子写入链下原文，以哈希定位历史版本，协调索引视图的发布和缓存。 |
| `gateway_client.py` | 实现 `LedgerGateway` HTTP 适配、错误映射、超时和提交未知后的重试。 |
| `tests/` | 提供注入式测试替身与 API 回归用例。 |

优先用 B、C、D 的测试替身调用 `create_app`。核对 [公共 HTTP 协议](../../contracts/public.openapi.json) 和 [网关 HTTP 协议](../../contracts/gateway.openapi.json)，然后注入 B、C 的 `api` 模块及 D 的 HTTP 客户端。

E 在独立开发端口运行时，可通过开发服务器代理公共 API，或由 A 配置允许该源的 CORS。

验收时对当前与历史问题分别检查所用版本。测试篡改原文、候选文本与字节区间对不上、生成返回未知引用、撤销后最新视图无有效证据、网关超时等路径。写入响应的成功条件是 D 确认 Fabric 提交有效。
