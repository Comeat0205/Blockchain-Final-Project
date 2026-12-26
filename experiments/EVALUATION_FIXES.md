# F 真实冒烟后的评测修复

本轮仅修改 F 评测代码与记录；没有执行新的真实模型/链上实验。A 转达的3题冒烟结果不作为正式41题结果。

## 引用复验

HTTP 200 不代表复验成功。客户端核对完整响应字段、整数修订号、完整 ref（包括字节区间/片段哈希）、模式与 verdict/reason 的合法组合。fabric/verified 必须 reason=null；fabric/rejected 必须有契约允许的拒绝原因；mock 只能返回 mock/null。TraceRAG 还检查复验模式与原问答模式相同。

匹配成功的响应在本地结果加 protocol_validated=true；只有此标记且 mode=fabric 的 verified/rejected 才进入真实复验分母。模式/修订号/ref错误计 protocol；HTTP/连接失败单列；合法 rejected、mock 分别计数。历史预测没有校验标记时计 verification_unvalidated，不冒认为已通过；重新计算历史文件须从可信原响应重新校验，不能直接补标记。

## 答案指标

- `answer_em` **保留原定义不变**：NFKC、小写、去空白及Unicode标点和数字引用编号后完整匹配原 gold_answers。历史名称虽称严格 EM，已有这层基础规范化；本轮不改它。
- 新增 `answer_equivalent_em_v1`：在同样基础上，将完整答案中的星期名称按固定的周一至周日七组规则统一。英文全称 Monday–Sunday 与“周一/星期一/礼拜一”等对应；星期日也接受“周天/星期天/礼拜天”。所有方法使用同一固定表，不修改原答案。
- 仅完整答案等价，不采用子串、模型裁判或预测后按方法补白名单。“Friday.”可对应“周五”；“not Friday”“Friday is the deadline”不作该映射。
- 尚未确认的缩写、英文整句、Nanjing/南京、年级英文表达不扩展，后续若要纳入需先另行确认并升级规则版本，不追改v1定义。
- 分母仍为全部可回答案例，ERROR和弃答计0。新旧指标并列，不把新得分充当旧EM。

## 重复案例与权重

`amount-latest` 与 `amount-agreeing-sources` 在当前23事件序列中都解析为R23，问题、标准答案、支持版本及测试目标相同，属于实质重复。保留原数据，不删除、不改版本。

`all` 仍为41条原始观测；另输出 `equal_task_weight`，按问题、解析后的修订号、状态、答案及支持版本聚合为40个不同任务（可回答任务28个，原始29条）。相同任务有多次随机模型观测时先取其指标均值，再按任务等权，不挑较好预测。

例如两条重复题均得分x，其余可回答题得分之和S：原EM=(S+2x)/29，任务等权EM=(S+x)/28；两条预测不同时将x换为二者均值。必须并列报告，不隐瞒原始成绩。该辅助结果写入summary.json、summary.csv及HTML结果页。其他指标的任务等权是宏平均，不能与原微平均混称同一口径。

## 三种证据口径

原 `citation_version_recall` / `retrieved_version_recall` 是全部相关版本的覆盖比例，保留不变。新增 F 自有侧文件 `datasets/versioned/evidence_annotations.proposed.json`，绑定原数据哈希，不改共享EvaluationCase或原QA。

- sufficient_sets 内一组版本必须全部出现；组间任选一组即可。独立来源为 [[甲],[丙]]；两跳必要证据为 [[归属,位置]]。
- `citation_minimal_sufficiency_rate` / `retrieval_minimal_sufficiency_rate`：可观测的可回答案例中，是否至少覆盖一组最小充分证据。
- `citation_multihop_completeness_rate` / `retrieval_multihop_completeness_rate`：上述案例中仅 kind=multi_hop 的必要证据完整率。
- 未确认的补充标注、原始HippoRAG无生成引用、来源映射歧义、ERROR分别不进入不适用的分母，输出N/A及待确认数/失败数；已有全量ERROR和覆盖率仍同时报告，不以排除错误夸大覆盖。
- 空引用但可观测的成功请求计0；单跳或独立来源不进入多跳分母。证据集合满足只表示覆盖，不独立证明答案语义正确。

启用：运行命令增加 `--evidence-labels datasets/versioned/evidence_annotations.proposed.json`。当前29条建议全部 human_confirmed=false，**不会计算成已人工确认的新指标**。请先审阅 `datasets/versioned/补充证据审核.md`，按case_id反馈；确认后由F记录审核人、时间与最终集合。不得直接一键置为true。原41条QA的人审不自动替代对此新增结构的签核。

比较器同时核对scoring_version和补充标注，防止不同评分规则混比。各运行配置保存实际使用的补充字段。

## 人工记录与后续部署

`datasets/reviews/qa-human-review.json` 原样保留徐京导出的完整人工记录：41题正确，含第15/17题；两道冲突题建议展示不同来源，但不给唯一确定答案。原events/qa/metadata不修改，metadata中早期pending是冻结时的历史状态，最新人工记录与REVIEW.md为补充凭据。

后续正式实验由 **F 在自己的电脑独立部署和运行**，等待A的完整部署/执行指南再接环境，不再按“A统一执行正式实验”的旧安排。本轮不部署、不申请密钥、不跑正式41题。

## 本轮验证

65项F离线测试通过（新增13项，含多组边界子用例），7项共享契约测试通过；compileall、diff检查通过。原始events.jsonl、qa.jsonl、metadata.json未改动。离线测试日志保留于runtime/evaluation/fixes-check/f-tests.txt，不是正式实验数据。
