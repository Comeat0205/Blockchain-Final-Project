# F正式实验技术验收归档

实验编号f20261226-q38-01；冻结提交17262b56ee560265598d88412520f3b4a6d74b82。A在本次对话所转述的回复中确认逐题复算及两组对照技术验收通过。此目录新增归档证据，不修改业务实现、原始数据集或评分，不重新调用模型。

五条完整路线分别为tracerag-retry1、dense-active、hipporag-active、dense-history、hipporag-history-paid-retry3；每条41条观测、40个独立任务，最终完整轮次0个ERROR。两组共用TraceRAG一批预测，不是六次独立运行。四次部分尝试共41条记录、4个ERROR单独保存，不拼接主结果。

29条应作答题的严格EM：有效语料组TraceRAG 27/29、Dense 26/29、HippoRAG 27/29；历史混合组27/29、15/29、17/29。41条观测及40任务等权的所有指标、分母见metrics.csv和各路线summary.json，严格EM与固定星期同义词等价评分分开，不做事后人工语义改分。

逻辑L0对应本次实际Fabric F3，L1至L23对应F4至F26；本次F=L+3不是通用映射。首次失败portal-v1为L7/F10；TraceRAG主结果两个失分案例fund-before-revoke为L19/F22，amount-latest为L23/F26。前者仍有有效证据却弃答，严格/等价EM及状态均失分；后者金额正确但额外完整句未命中严格和等价EM，原始评分均为0、状态正确。均保留原输出，不追改评分。

原始HippoRAG适配器将非空自然语言弃答也标为answered。有效语料组11条应弃答状态失分中9条原文表达资料不足、2条明确答南京，不能全部称为幻觉；无正式答案引用的指标为N/A，不能填0。缓存和重试使耗时不是统一冷启动性能对照；小规模合成数据及一次最终完整运行不证明开放域推广、重复稳定性或统计显著性。链上复验不证明资料内容真实。

首次失败的后端片段、精确来源字节位置及原件SHA-256见failure目录。原件没有逐请求时间戳、request_id或失败片段ID，不虚构这些字段或具体厂商根因。共享片段标准化进度日志换行并作必要脱敏。完整大日志与两份封存缓存仍在F本机。

execution.redacted.json来自已验收共享包；专属端点和原仓库绝对路径已脱敏。核心预测、summary及回执保持原字节。输入数据仍使用仓库datasets/versioned；审核人徐京的确认与原始审核记录由配套PR1归档，不覆盖原始空姓名或逐题日期。

本归档不包含runtime环境、API Key、DPAPI文件、专属模型配置、完整索引/账本卷或论文正文。本文是结果索引与可信度边界，不替代之后的第八章写作。checksum-manifest.json用于校验本目录文件；完整已验收压缩包继续作为外部原始归档留存。

复算可使用冻结仓库的experiments.evaluation.metrics.grouped_summary逐目录读取predictions.jsonl，与summary.json完整比对。compare命令使用active三目录和dynamic三目录，TraceRAG共用tracerag-retry1；输出到新目录，不覆盖现有归档。上述均为离线计算，不调用模型。
