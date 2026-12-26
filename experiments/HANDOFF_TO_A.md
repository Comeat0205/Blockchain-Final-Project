# F 开发交接历史与正式结果入口

F 已在独立 Eval 完成两种正式对照，正式运行与待归档事项见[最终验收](../docs/final-acceptance.md#正式对照实验)。以下保留早期开发交接记录，其中的阻塞、待验收和尚未运行均对应当时状态。独立复现按[正式评测交接指南](../docs/f-formal-evaluation-guide.md)执行。

已在 feat/f-evaluation 实现数据加载、事件回放、独立 Dense RAG 与固定上游 HippoRAG 适配器、公开 API 客户端、指标、批量执行器、结果页与截图工具。数据集为 12 文档/23 事件/41 QA，待独立人工复核。离线测试通过不代表真实模型和链上实验通过。

## 本轮实际验证

- `python -m unittest discover -s experiments/tests -v`：50 项通过，包括显式假 HTTP 下的 CLI 回放到结果导出全流程、比较协议和失败分支。
- `python -m unittest discover -s tests -v`：6 项共享契约测试通过；测试依赖仅安装在 runtime/f-test-deps，不修改其他成员环境。
- `python -m compileall -q experiments datasets/build_versioned.py`、`git diff --check`：通过。
- samples 与 versioned 两份数据校验通过；新集为 29 条可回答、12 条应弃答。
- 本地 `runtime/evaluation/offline-002/` 保存最终测试日志、配置/源码哈希、标注审阅 HTML 及三张浏览器截图（screenshots/）。该目录被忽略，不随 Git 自动上传。
- 真实基线依赖安装、真实模型调用、Fabric 回放及正式对照：**未完成**，原因是下述环境缺失。没有填入任何真实实验指标。

## 当前本机阻塞

检查发现 localhost:8000 无后端，Docker Engine 未运行；只有 Python 3.11.9，尚未配置 Python 3.10 的 HippoRAG 环境、模型地址与授权密钥。因此尚无正式真实预测/对照结果。

## 请 A/D 提供或确认

1. 一个 F 专用后端 origin 地址（不含 /api/v1）、测试账本和 A 的隔离运行目录标识。需要账本中没有未知活跃资料，且回放期间没有其他写者；namespace 只能避免 ID 冲突，无法隔离检索语料。最新 main 已有 GET /api/v1/documents；F 会在写入前检查空有效视图，发现活跃资料即停止。
2. 入口应为 `create_full_app`；health/query 的账本模式为 fabric、检索 header 为 hipporag、生成 header 为 bailian。F 会在预检及每条 query 检查。
3. 核对实际模型名、两种 Base URL、embedding 维度（若适用）、温度、上游提交及实际 B/C 策略；配置不能包含密钥。F 通过 API 测 TraceRAG 不需要 Gateway Token 或 A 的密钥；两个独立基线需要 F 自己获授权的百炼配置。
4. 确认小样本试跑及正式评测预算。先 3 个样本，再 41 条 QA；按语料视图缓存，不每题重建同一索引。HippoRAG 每个不同视图建图可能有显著调用成本。
5. 当前公开 API 只返回最终 citations，F 将其报告为引用版本召回，不称原始检索 Recall@K。若需要候选级对照，请 A/B 提供独立、受控实验日志，不必修改正式接口。
6. 若要报告 C 的 full 策略效果，需明确启动入口是否启用。F 不会把“策略已实现”等同“全真实入口已启用”。

## 实验协议

- 动态挑战：每时点基线看到已出现的全部版本，TraceRAG 看到当期有效版本；禁止未来资料泄漏。这测量版本有效性机制。
- 有效语料控制：三个方法均使用同一有效语料，区分检索差异与版本过滤收益。
- 两组结果独立汇总；模型生成与复核提示不同的限制明确披露。原始 HippoRAG 不返回正式引用，相关指标 N/A。
- 不会直接访问/修改 Fabric、A 原文或正式索引，不自动删除实验文档；保留独立测试环境供结果追溯。

## 关键截图

离线验收、标注审阅、全真实模式预检、V1/V2/撤销/历史回查、多跳引用复验、两组正式对照表。每张 PNG 配套来源 HTML 和 SHA-256 元数据；原始预测与回执保留在忽略的 runtime/evaluation/。截图不替代运行产物。

本文件随 F 分支 PR 交接。A 已确认其电脑具备独立 Eval、Python 3.10、真实 Fabric/HippoRAG/百炼环境；早期真实试跑由 A 执行；后续正式实验改由 F 在自己的电脑独立部署和运行，等待 A 的完整部署指南。41条标注的逐条机器辅助检查见 datasets/versioned/REVIEW.md，人工签核待用户或 A 完成。

## 同步最新 main 后复测

基于 main 91871de：52 项 F 离线测试、7 项共享契约测试通过；文档列表预检已接入，非空账本在写入前被拒绝。原QA的41条人工确认已完成；后续正式实验由F本机独立运行，新增证据标注待确认。

## 最新修复交接

原41条QA已由徐京人工确认，记录在datasets/reviews/qa-human-review.json。新增最小充分证据字段待确认。评测修复与指标口径见EVALUATION_FIXES.md。后续正式实验改为F本机独立部署运行，等待A指南；本轮没有真实实验。
