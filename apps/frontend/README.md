# E · 前端与可视化

输入是 A 的公开 API 响应。输出是文档管理、问答、版本历史与引用复验界面。先用静态数据开发，后以同一客户端切换到 A 的地址。

| 文件 | E 的开发工作 |
| --- | --- |
| [src/api.mjs](src/api.mjs) | 复用公开 API 客户端，补充页面所需的请求适配。 |
| [mocks/scenarios.json](mocks/scenarios.json) | 提供所有路由的固定响应，以及不同修订号和证据不足的替换场景。 |
| `src/components/` | 实现文档表单、版本时间线、带引用答案、引用复验和错误状态。 |

以 `createApi({ fixture: scenarios.responses })` 调试默认静态场景。要预览旧答案或证据不足，把对应的 `alternatives` 响应覆盖到 `POST /api/v1/query`。静态数据按路由选取，文档操作不会在内存中改变其他响应。联调用 `createApi({ baseUrl })`，页面调用方式相同。

运行 `node --test tests/frontend-api.test.mjs`。验收覆盖最新与历史查询、撤销后的空证据、版本与来源显示、模拟标识及复验状态。复验请求必须携带原回答的 `ledger_revision` 和引用的 `ref`。接口见 [公共 OpenAPI](../../contracts/public.openapi.json)。
