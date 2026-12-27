# F · 基线与自动评测

输入为版本化语料、标注和运行配置。输出为按用例保存的预测、指标、耗时与复现配置。无模型验证可以先用 [数据样例](../datasets/samples/) 和 E 的 API mock。

| 文件或目录 | F 的开发工作 |
| --- | --- |
| [ports.py](ports.py) | 实现标注加载与评测入口，收敛不同方法的预测格式。 |
| `baselines/` | 实现独立的稠密召回与生成，并封装上游 HippoRAG 2 作为对照。 |
| `evaluation/` | 实现调用 A 的 HTTP 客户端、样本灌入与修订号映射、批量评测和结果导出。 |

基线和系统使用同一批问题、文档切分与模型配置，并记录每题可用文档集合。以同一修订号的语料视图评估主对照。如需衡量忽略版本的代价，将全版本语料另设为对照条件。建议输出答案 EM/F1、按文档版本计算的 Recall@K、引用正确率、弃答准确率和延迟。对系统引用调用公共复验接口，模拟结果单独标记。

验收先检查三个小样本对应周五、周日、弃答，接着在冻结的语料和配置上批量运行。通过 [公共 API](../contracts/public.openapi.json) 接入 A，输出放在忽略的 `runtime/evaluation/` 或 `experiments/results/`。

## 已实现与验收状态

F 已实现独立数据加载/校验、有效及历史视图、稠密 RAG、原始 HippoRAG 适配器、公开 API 客户端、事件回放、指标、批量执行、比较表、结果 HTML 及浏览器截图。现有小样本保持兼容，新增集为 12 文档、23 事件、41 QA。

离线测试可独立运行。F 的两种正式对照已在独立 Eval 环境完成，五条完整路线均已从逐题预测离线复算。协议、配置、结果及归档补件见[最终验收](../docs/final-acceptance.md#正式对照实验)。早期模拟和冒烟记录见[交接记录](HANDOFF_TO_A.md)。

## 1. 离线开发与截图

从仓库根目录运行；Python 3.10/3.11 标准库即可，无需模型、密钥或后端。

```powershell
$env:PYTHONUTF8 = '1'
python -m unittest discover -s experiments/tests -v
python -m experiments.evaluation.run validate --dataset datasets/versioned
python -m experiments.evaluation.offline_check --output runtime/evaluation/offline-001 --screenshots
```

输出目录必须全新；重跑用新编号，防止覆盖旧证据。Windows 受限沙箱可能不支持系统临时目录原子替换，`offline_check` 自动将测试临时文件放 runtime/evaluation/test-temp/。测试替身只存在于 experiments/tests/，含本地 HTTP 协议测试，不接触真实账本。

离线验收保存 `tests.txt`、`offline_manifest.json`、三份 HTML 和 `screenshots/*.png`。截图直接由隐藏 Chromium 渲染实际保存的 HTML；每张图附时间和源文件/图像 SHA-256。屏幕内容明确区分离线测试、金标准、真实实验。浏览器权限不足时记录截图失败，保留原始数据；可在允许启动浏览器的终端单独补拍：

```powershell
python -m experiments.evaluation.report --capture runtime/evaluation/offline-001/01-overview.html --png runtime/evaluation/offline-001/screenshots/01-overview.png --height 1550
```

## 2. 独立真实基线环境

真实 HippoRAG 沿用 B/C 的 Python 3.10 和固定提交，不安装同名 PyPI 包，不修改 B/C 的环境。Dense RAG 的 HTTP 模型请求、余弦相似度和缓存使用标准库，无向量数据库依赖。

```powershell
# 先安装 Python 3.10，并由自己确认授权模型配置。
python3.10 -m venv runtime/f-venv
$py = '.\runtime\f-venv\Scripts\python.exe'
git clone https://github.com/OSU-NLP-Group/HippoRAG.git runtime/f-hipporag
git -C runtime/f-hipporag checkout d5c8329422e0a0b834a15874545cb6a74b4f9b26
& $py -m pip install -e runtime/f-hipporag -r experiments/requirements.txt
& $py -m pip check
Copy-Item experiments/config.example.json runtime/f-models.json
```

Windows 若无 `python3.10` 命令，用实际 Python 3.10 可执行文件路径。将本地 JSON 两个 Base URL 和模型名改为 A/B 确认的实际值；模板占位地址会被拒绝。密钥只通过配置指定的环境变量读取（默认 OPENAI_API_KEY），不写 JSON、不打印。不要把带凭据/查询参数的 URL 放配置。使用前可安全输入：

```powershell
$key = Read-Host 'F 获授权的模型 API Key' -AsSecureString
$env:OPENAI_API_KEY = ([PSCredential]::new('f', $key)).GetNetworkCredential().Password
Remove-Variable key
```

稠密基线：500 Unicode 字符、重叠 50，已用中文/emoji 用例对齐 B；实际 embedding、余弦 top-k、独立 JSON 回答及来源编号。原始 HippoRAG：验证源码提交/工作区，独立目录建图，调用原生 retrieve/rag_qa；不使用 TraceRAG 索引、链上检查或 C 生成器。原始问答保留原生提示，不添加虚构引用，缺少正式引用的指标 N/A。它仅对空答案/空语料映射弃答，不用事后语义猜测将普通文本转换为弃答；此差异须在报告披露。

## 3. 后端预检与数据回放

F 不依赖前端、文档列表或图谱展示接口。由 A/D 确认专用账本、隔离 A 原文/索引目录、无未知活跃资料和无外部写者。最新 main 的公开文档列表用于检查空有效视图；namespace 不能替代环境隔离。通过 API 调完整 TraceRAG 不需要取得 Gateway Token 或后端模型密钥。

```powershell
& $py -m experiments.evaluation.run preflight --base-url http://127.0.0.1:8000
# 先验收最小集；环境标识应填 A/D 实际确认的信息。
& $py -m experiments.evaluation.run replay --dataset datasets/samples --base-url http://127.0.0.1:8000 --isolated-environment A-confirmed-F-dedicated-ledger --namespace fsmoke001 --output runtime/evaluation/smoke-replay-001
& $py -m experiments.evaluation.run run --dataset datasets/samples --method tracerag --config runtime/f-models.json --revision-map runtime/evaluation/smoke-replay-001/revision_map.json --output runtime/evaluation/smoke-trace-001 --screenshots
```

全真实预检/每条 query 检查 mode=fabric、检索 header=hipporag、生成 header=bailian。`--allow-mock` 仅用于显式诊断，不能进入正式比较。

每个事件立即保存回执和逻辑/实际映射，支持账本起始号非 0；同 operation_id 等价重试限 3 次。409 立即停止，不擅改 ID；发现事件修订号不连续立即停止并保留部分记录。索引 building/not ready 有界轮询，其他依赖故障记 ERROR，不当弃答。发生写入失败后保留部分 revision_map，不自动从中断点继续或删除数据；需核查回执与环境后安排新一轮。

## 4. 正式两组对照

最小集验收后，由 A/D 提供另一套干净环境或完成明确的重置交接。正式集回放一次：

```powershell
& $py -m experiments.evaluation.run replay --dataset datasets/versioned --isolated-environment A-confirmed-F-formal-ledger --namespace fformal001 --output runtime/evaluation/replay-001
& $py -m experiments.evaluation.run run --method tracerag --config runtime/f-models.json --revision-map runtime/evaluation/replay-001/revision_map.json --output runtime/evaluation/trace-001 --screenshots
& $py -m experiments.evaluation.run run --method dense --view history --config runtime/f-models.json --output runtime/evaluation/dense-history-001 --screenshots
& $py -m experiments.evaluation.run run --method hipporag --view history --config runtime/f-models.json --output runtime/evaluation/hippo-history-001 --screenshots
& $py -m experiments.evaluation.compare --protocol dynamic --runs runtime/evaluation/trace-001 runtime/evaluation/dense-history-001 runtime/evaluation/hippo-history-001 --output runtime/evaluation/compare-dynamic-001
& $py -m experiments.evaluation.run run --method dense --view active --config runtime/f-models.json --output runtime/evaluation/dense-active-001
& $py -m experiments.evaluation.run run --method hipporag --view active --config runtime/f-models.json --output runtime/evaluation/hippo-active-001
& $py -m experiments.evaluation.compare --protocol active --runs runtime/evaluation/trace-001 runtime/evaluation/dense-active-001 runtime/evaluation/hippo-active-001 --output runtime/evaluation/compare-active-001
```

可用 `--limit 3` 小批量试跑，但比较器要求各方法相同 case 列表。默认 top_k=5，范围1–20。TraceRAG 的 K 是最终证据预算，内部候选可能更多；基线 K 是提供给生成的片段/原生段落预算。原始 HippoRAG 对相同文本去重可能还原多个版本来源，不能声称候选成本完全相同。比较器核对数据哈希、模型配置、K、问题序列和视图协议。

- **dynamic**：基线仅看到截至 r 已出现的全部版本，TraceRAG 只看到 r 的有效版本；不泄漏未来内容。结果是版本有效性机制收益，不能全部归于检索模型。
- **active**：三个方法均使用当期有效集合，评估相同语料条件下的检索/回答差异。生成提示、调用次数和复核步骤仍不同，未执行的消融不得声称完成。

## 5. 指标与测量边界

所有比例输出 value/numerator/denominator，空分母为 null，CSV 展示 N/A。全部分组和失败数保留。

| 指标 | 统计口径 |
| --- | --- |
| answer_em | 所有可回答 QA 为分母，错误/弃答计 0；NFKC、小写、去空白/Unicode 标点及数字引用编号后，严格匹配任一 gold answer，不做子串作弊 |
| answer_char_f1 | 同一标准化，中文字符多重集合 F1，取允许答案最大值 |
| status_accuracy / abstention_accuracy | 全量预期状态正确率／预期弃答样本正确弃答率，ERROR 不算正确 |
| citation_version_recall / precision | 版本键去重，相关支持版本覆盖／引用中相关支持版本比例；TraceRAG 只能测最终引用，不称原始检索 Recall@K |
| retrieved_version_recall | 仅有真实排名来源的基线可测；文本映射多个版本的样本排除并计 ambiguous_source_cases，不能猜具体版本 |
| expired_citation_rate | 引用版本不在该修订号完整有效集合中的比例，不把所有非 gold 版本当过期 |
| chain_verification_rate | verified/(verified+rejected)；mock 不计真实，验证请求错误另报分母/数量，不能掩盖失败 |
| 覆盖和错误率 | 有答案、有可观测引用的答案、弃答、ERROR；原版无引用时引用覆盖率 N/A |
| latency | query_seconds 为最终成功请求（检索+生成等）的耗时，不含引用复验；prepare_seconds 是基线加载/建图/embedding，index_wait_seconds 为索引就绪前请求与轮询耗时。total_seconds 留逐题记录；P95 最近秩，成功数和失败数同报 |

当前是逐题观测延迟，未重复稳定负载测量；不能直接推断容量或严格稳态性能。写入尝试耗时另存 write_timings.json。缓存工件独立保存在 runtime/evaluation/baselines/，用配置与语料身份命名。基线没有链上操作成本，相关字段 N/A。

## 6. 运行产物与截图

每个正式运行输出 run_config.json、predictions.jsonl、summary.json/csv、report.html、case_reports/。TraceRAG 另复制 revision_map.json；回放保存各事件回执和写入耗时。保留错误与重试，不丢弃失败样本。标准答案随预测用于核对，不进入模型上下文。

`--screenshots` 自动截图汇总与每种场景首个案例，保存截图状态；截图失败不改变问答结果。关键人工审阅节点为真实模式、V1/V2、撤销、重发、历史、多跳、引用复验和对照表。比较页可单独截图：

```powershell
& $py -m experiments.evaluation.report --capture runtime/evaluation/compare-dynamic-001/comparison.html --png runtime/evaluation/compare-dynamic-001/comparison.png --height 1800
```

运行产物已被 Git 忽略，不提交缓存、密钥、完整预测和大型文件。小型经审核的真实汇总报告另行提交；当前没有真实结果，不能先填成绩。所有开发只在 F 目录完成，跨模块接口变化交 A 与消费者评审。

## 真实冒烟后修复与执行安排（最新）

指标定义见 [EVALUATION_FIXES.md](EVALUATION_FIXES.md)。原 41 条 QA 有具名审核记录，正式运行采用经逐条审核的 29 条最小充分证据集合。补充证据的审核人署名已补齐（徐京），[PR #19](https://github.com/Comeat0205/Blockchain-Final-Project/pull/19) 已合并；见[审核署名归档](../datasets/reviews/evidence-review-archive.md)。原始审核导出的空姓名字段及逐题时间保持不变。正式运行保留原始数据和标准答案。

F 已在自己的电脑独立完成正式运行。需要复现时使用[正式评测交接指南](../docs/f-formal-evaluation-guide.md)，并按实验编号保留原始预测、真实修订号映射及中断记录。
