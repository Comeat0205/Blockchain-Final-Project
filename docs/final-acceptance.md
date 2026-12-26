# TraceRAG 最终交付验收清单

## 建议冻结的功能版本

团队 `main` 与文档交付分支的功能基线为 `ccd17a8f50532cb4b40a89ce68842bf9e8bbaf51`。其中包含 E [PR #13](https://github.com/Comeat0205/Blockchain-Final-Project/pull/13)、F [PR #14](https://github.com/Comeat0205/Blockchain-Final-Project/pull/14) 及 C [PR #15](https://github.com/Comeat0205/Blockchain-Final-Project/pull/15)、[PR #16](https://github.com/Comeat0205/Blockchain-Final-Project/pull/16)。后续文档变更不改变功能基线。本轮未创建发布标签。

F 在新实验开始前记录完整 Git SHA、数据及人工审阅版本、模型配置、实验协议和真实账本映射。若已开始一组实验，保留并报告实际使用的版本，不在运行途中切换。比较前核对 C 的修复是否改变了生成路径、答案或引用；不同功能版本单独记录，不能拼成同一组结果。

## 证据与验证范围

| 已验证内容 | 验证方式 | 版本及证据 |
| --- | --- | --- |
| 3A Fabric 发布、更新、撤销、历史状态及幂等重试 | 真实 Fabric；提交结果未知场景使用客户端受控故障注入并核对真实回执 | [PR #5](https://github.com/Comeat0205/Blockchain-Final-Project/pull/5)、[验收入口](../apps/backend/tests/fabric_smoke.py) |
| 3B HippoRAG 构图、索引落盘和重载、版本隔离、缓存复用 | 真实 Fabric 与 HippoRAG，答案使用模拟生成 | [PR #7](https://github.com/Comeat0205/Blockchain-Final-Project/pull/7)、[验收入口](../apps/backend/tests/hipporag_smoke.py) |
| 3C 百炼问答、跨文档证据链、核验和引用复验 | 全真实正向业务；篡改及部分故障为受控注入 | [PR #8](https://github.com/Comeat0205/Blockchain-Final-Project/pull/8)、[验收入口](../apps/backend/tests/full_integration_smoke.py) |
| 4A 文档列表、历史图谱、图谱来源复验、撤销与已构建图谱复用 | 真实 Fabric、HippoRAG 与百炼构图；损坏工件和非法参数另有离线回归 | [PR #9](https://github.com/Comeat0205/Blockchain-Final-Project/pull/9) |
| 4B 八个公共 API、三个前端页面、最新/历史问答与撤销 | Edge 上全真实；网络错误、通用 503、COMMIT_UNKNOWN 和冲突另用受控注入 | [前端 PR #10](https://github.com/Comeat0205/Blockchain-Final-Project/pull/10)；本地 `runtime/phase4b/` 保存操作记录和真实截图 |
| Demo/Eval 独立部署与双向隔离 | 两套真实 Fabric 验证写入隔离；索引隔离曾用模拟 AI 检查 | [PR #11](https://github.com/Comeat0205/Blockchain-Final-Project/pull/11)、[部署验收](local-integration-deployment.md#本机准备验收) |
| 4C 真实三方对照冒烟 | 有效语料控制组三题通过。各方法分别执行两版问题和撤销后的弃答 | [F PR #12](https://github.com/Comeat0205/Blockchain-Final-Project/pull/12)；本地 `runtime/phase4c/smoke-001/` 保存预测、回执、映射、用量记录和比较输出 |
| E 时间线 SHA-256、节点与谓词筛选 | Edge 只读使用真实历史与图谱；文档、节点和谓词组合筛选、双来源和复验通过。新版 HTTP 浏览器测试使用隔离模拟账本 | 功能提交 `2c119a8`；本地 `runtime/repair-regression/` 保存截图和 HTTP 记录 |
| C 房间号及首跳实体边界修复、F 评测兼容 | 本轮代码级与离线联合回归 | 冻结候选 `ccd17a8`，见下方记录 |

旧联调脚本是复现入口；相应运行记录才是实验证据。本地 `runtime/` 仅用于存放原始证据，克隆仓库后不会附带 A 的数据、配置和截图。需要共享时，另提供经脱敏的验收摘要。

## 最新增量回归

C PR #16 的业务变更局限于证据链起点对齐。仅当首跳关系重复出现在实体尾部，并且原句支持语法边界时进行拆分；明确出现在引文中的完整实体名会保留。沿用原有路径冲突判断、原文校验与后端固定的快照及版本约束。未发现按 case_id 或金标准硬编码。房间号专项仍由 C 原有测试覆盖。

- 本轮 C、A 与契约联合回归 **183 项通过、1 项在线测试跳过**；F 单独 **65 项通过**。未调用模型，未重跑真实业务。
- 上一轮 E 修复基于 `2c119a8`。前端单元 **7 项通过**、浏览器 UI **4 项通过**、模拟 HTTP 浏览器 **1 项通过**，生产构建通过；该轮 C、A 与契约 **172 项通过、1 项跳过**，F **65 项通过**。PR #16 未改前端或公共契约，复用该构建和浏览器结果。
- C 在 PR #16 报告基于模拟账本、真实模型的 41 道已知题诊断，修复前后由 39/41 变为 41/41。这是开发回归记录，没有连接真实 Fabric，也没有使用独立盲测集。

## 最终交付仍待确认

- **F 正式结果**：在 F 的发布版实验报告中分别补充有效语料控制组和动态版本冲突组。记录代码 SHA、签核版本、实际 Fabric 修订映射和回执、预测与引用、分母与故障、耗时和模型用量。两组分析及图表作为报告附件，再在本文和根 README 的项目状态处链接。实验命令见 [F 交接](f-formal-evaluation-guide.md)。A 不代跑。
- **独立环境**：已验收 A 的本机部署。F 自己的环境与全量实验仍由 F 验证。跨机连通、更多干净系统以及 Fabric 多组织和高可用配置超出已验收范围。
- **答辩**：按[演示手册](demo-guide.md)提前预检 Demo，准备既有截图或已构建的历史视图作为现场备用，明确它们来自此前验收。
