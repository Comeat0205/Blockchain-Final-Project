# TraceRAG 最终交付验收清单

## 功能冻结与实验版本

团队 `main` 与文档交付分支的功能基线为 `ccd17a8f50532cb4b40a89ce68842bf9e8bbaf51`。其中包含 E [PR #13](https://github.com/Comeat0205/Blockchain-Final-Project/pull/13)、F [PR #14](https://github.com/Comeat0205/Blockchain-Final-Project/pull/14) 及 C [PR #15](https://github.com/Comeat0205/Blockchain-Final-Project/pull/15)、[PR #16](https://github.com/Comeat0205/Blockchain-Final-Project/pull/16)。后续文档变更不改变功能基线。本轮未创建发布标签。

F 正式运行使用 `17262b56ee560265598d88412520f3b4a6d74b82`（[PR #17](https://github.com/Comeat0205/Blockchain-Final-Project/pull/17) 合并提交）。该版本相对功能冻结点仅修改七份 Markdown 文档。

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
| F 正式对照实验 | F 在独立 Eval 环境运行两种协议。A 从交付包复算全部汇总并离线核对回执与引用 | [正式对照实验与证据索引](#正式对照实验) |
| E 时间线 SHA-256、节点与谓词筛选 | Edge 只读使用真实历史与图谱；文档、节点和谓词组合筛选、双来源和复验通过。新版 HTTP 浏览器测试使用隔离模拟账本 | 功能提交 `2c119a8`；本地 `runtime/repair-regression/` 保存截图和 HTTP 记录 |
| C 房间号及首跳实体边界修复、F 评测兼容 | 本轮代码级与离线联合回归 | 冻结候选 `ccd17a8`，见下方记录 |

旧联调脚本是复现入口；相应运行记录才是实验证据。本地 `runtime/` 仅用于存放原始证据，克隆仓库后不会附带 A 的数据、配置和截图。需要共享时，另提供经脱敏的验收摘要。

## 最新增量回归

C PR #16 的业务变更局限于证据链起点对齐。仅当首跳关系重复出现在实体尾部，并且原句支持语法边界时进行拆分；明确出现在引文中的完整实体名会保留。沿用原有路径冲突判断、原文校验与后端固定的快照及版本约束。未发现按 case_id 或金标准硬编码。房间号专项仍由 C 原有测试覆盖。

- 本轮 C、A 与契约联合回归 **183 项通过、1 项在线测试跳过**；F 单独 **65 项通过**。未调用模型，未重跑真实业务。
- 上一轮 E 修复基于 `2c119a8`。前端单元 **7 项通过**、浏览器 UI **4 项通过**、模拟 HTTP 浏览器 **1 项通过**，生产构建通过；该轮 C、A 与契约 **172 项通过、1 项跳过**，F **65 项通过**。PR #16 未改前端或公共契约，复用该构建和浏览器结果。
- C 在 PR #16 报告基于模拟账本、真实模型的 41 道已知题诊断，修复前后由 39/41 变为 41/41。这是开发回归记录，没有连接真实 Fabric，也没有使用独立盲测集。

## 正式对照实验

实验编号为 `f20261226-q38-01`，技术验收通过，归档补件见下文。F 在自己的电脑上用真实 Fabric、HippoRAG 2 与百炼运行 TraceRAG，两个基线各自执行。实跑环境为 Python 3.10.22、HippoRAG 上游提交 `d5c8329422e0a0b834a15874545cb6a74b4f9b26`、百炼 `qwen3.8-flash` 和 `qwen3.7-text-embedding`。分块使用 500 字符、重叠 50 字符，配置 `K=5`。TraceRAG 的 K 用于约束最终证据和引用。各方法的候选选择、提示词和弃答策略有所不同。

数据集含 12 份逻辑文档及 23 个版本事件，指纹为 `2b30026bcae606186778830aba8e1fcaafb2d23bb4d2df1c303f58c82357825b`。41 条原始观测中，29 条应作答、12 条应弃答。`amount-latest` 和 `amount-agreeing-sources` 属于同一个任务，任务等权统计先平均这两条观测，再对 40 个不同任务等权，严格 EM 对应其中 28 个应作答任务。

- **有效语料控制组**中，三种方法均读取查询时点的有效版本。
- **历史混合组**中，两种基线读取截至查询时点已出现的版本，包括失效版本。TraceRAG 继续使用账本快照下的有效版本。两组共用 TraceRAG 的同一批预测，因此五条完整路线共 205 条最终预测。

| 协议与方法 | 严格 EM，29 条观测 | 严格 EM，28 个任务等权 | 状态正确，41 条观测 | 正确弃答，12 条观测 |
| --- | ---: | ---: | ---: | ---: |
| TraceRAG，两组共用 | 27/29（93.10%） | 94.64% | 40/41 | 12/12 |
| 有效语料 · Dense RAG | 26/29（89.66%） | 89.29% | 38/41 | 12/12 |
| 有效语料 · 原始 HippoRAG 2 | 27/29（93.10%） | 92.86% | 30/41 | 1/12 |
| 历史混合 · Dense RAG | 15/29（51.72%） | 53.57% | 23/41 | 8/12 |
| 历史混合 · 原始 HippoRAG 2 | 17/29（58.62%） | 60.71% | 30/41 | 1/12 |

本次固定中英文星期别名的等价 EM 与严格 EM 相同。原始 HippoRAG 2 适配器把非空答复标为 `answered`。有效语料组中 11 条预期弃答的状态失分包含 9 条实际表达无法确定或证据不足的答案，以及 2 条在必要关系已撤销时仍明确回答“南京”的答案。

| 指标 | TraceRAG | Dense RAG 有效语料 | Dense RAG 历史混合 |
| --- | ---: | ---: | ---: |
| 全部相关引用版本覆盖 | 34/38 | 32/38 | 19/38 |
| 至少覆盖一组最小充分证据 | 28/29 | 26/29 | 15/29 |
| 多跳必要证据完整 | 6/7 | 4/7 | 4/7 |
| 失效引用 | 0/34 | 0/32 | 5/26 |
| Fabric 模式引用复验通过 | 34/34 | N/A | N/A |

原始 HippoRAG 2 没有正式答案引用，引用和复验指标为 N/A。TraceRAG 公共接口返回最终引用，原始候选版本覆盖率为 N/A。Dense RAG 两组的原始检索版本覆盖率均为 35/38，原始 HippoRAG 2 为 31/33 和 31/32。后一方法分别排除了有来源映射歧义的案例，分母不同。原始检索版本覆盖率与最终引用覆盖率各自报告。

F 的逻辑 R0 对应 Eval 的实际 R3。23 笔交易覆盖实际 R4–R26，包括 12 次发布、7 次更新与 4 次撤销。A 已离线核对回执、查询修订号、引用版本、片段字节及哈希、发布交易 ID 和复验响应。验收依据为 F 原环境导出的记录。历史混合组主要反映在本数据集上隔离失效版本的作用。Fabric 提供可审计的发布事件、交易回执与核验依据。实验未设置实现同等版本策略的普通数据库对照。数据规模、已知题开发诊断和单次完整输出也限制了泛化及稳定性结论。

### 中断和恢复

五条最终完整路线各有 41 条观测，系统错误均为 0/41。另有四次中断，共保留 41 条部分记录和 4 条系统错误。TraceRAG 首轮在 `portal-v1` 返回 503，F 的异常记录将其指向实体抽取返回的 JSON 无法解析。原始 HippoRAG 2 历史混合路线先后受到免费额度不足、缓存工件不完整和账户状态拦截。主表采用各路线的完整结果，运行未重新回放 23 次写入。缓存命中、运行顺序与重试条件有差异，耗时仅反映本次观测。付费续跑的本地预算检查累计值为 3.679808 元，实际账单待 F 核对。

### 归档证据索引

团队通过 `F给A-正式实验交接-20261226.zip` 交接证据。以下路径相对包根目录，原始运行产物单独保管。A 已校验清单中的 108 个文件与哈希，并从逐题预测复算五条路线的 summary 和两组对照表。

| 证据 | 交接包内路径 |
| --- | --- |
| 报告、图表和失败案例 | `report/实验报告.md`、`report/实验报告.html`、`report/failure-cases.csv` |
| 两种协议的汇总 | `results/compare-active-final/`、`results/compare-dynamic-final/` |
| 完整逐题预测、配置和评分 | `results/tracerag-retry1/`、`results/dense-active/`、`results/hipporag-active/`、`results/dense-history/`、`results/hipporag-history-paid-retry3/` |
| 账本回执、执行轨迹和部分失败记录 | `results/replay/revision_map.json`、`results/execution.json`、`results/backend-issue-for-A.md`、`logs/` |
| 人工审核、冻结及完整性清单 | `inputs/qa-human-review.json`、`inputs/signoff/`、`package-manifest.json` |

## 归档及交付待确认

- 原 41 条 QA 有具名审核记录。29 条最小充分证据的原始导出姓名留空；F 已另附审核人徐京的[署名确认与原件说明](../datasets/reviews/evidence-review-archive.md)，绑定原文件指纹、29 个 case_id 及补充确认时间。原始导出、逐题日期与实验使用标注均不回写。此归档依赖人工审核记录 PR 先合入。
- 首次 `portal-v1` 构图 503 的[脱敏后端日志片段](experiments/f20261226-q38-01/failure/first-tracerag-backend.redacted.txt)与[来源字节位置及指纹](experiments/f20261226-q38-01/failure/provenance.json)已补充。日志没有逐请求时间戳或 request ID，不据此编造失败片段或供应商根因。`portal-v1` 为逻辑 R7、实际 Fabric R10；`fund-before-revoke` 为逻辑 R19、实际 Fabric R22；`amount-latest` 为逻辑 R23、实际 Fabric R26。后两例原始预测及失分保留。
- 逐题预测、评分、41 观测与40任务等权指标、真实修订映射、图表、截图及四次中断记录见[仓库内归档索引](experiments/f20261226-q38-01/README.md)。既有完整交接包继续单独保管；本次不改论文正文、不重跑模型。账本卷、本地模型配置、密钥和完整运行目录由原环境保管。复现条件见[正式评测交接指南](f-formal-evaluation-guide.md)。
- A 本机 Demo/Eval 隔离和 F 本机独立 Eval 均有实跑记录。跨机连通、更多干净系统以及 Fabric 多组织和高可用配置仍待验证。
- **答辩**：按[演示手册](demo-guide.md)提前预检 Demo，准备既有截图或已构建的历史视图作为现场备用，明确它们来自此前验收。
