# F · 数据集

负责语料来源、版本变更序列、QA 金标准和数据集记录。 [samples/documents.json](samples/documents.json) 按顺序提供发布、更新和撤销请求。[samples/qa.jsonl](samples/qa.jsonl) 每行一个标注用例。样本是一份虚构的课程通知，不需要下载。

样本按独立空账本中修订号从 0 开始设计。真实评测客户端应记录本次写入返回的修订号，并据此映射历史样本。金标准按文档 ID 和版本号标注，含预期弃答用例。后续增加多文档、多跳和错误来源等小样例。

数据集原始文件放 `datasets/raw/`，处理结果放 `datasets/processed/`，两者由 Git 忽略。根契约测试校验样本格式与前端 mock 的版本、哈希和答案一致。

## F 首版评测集

[versioned/](versioned/README.md) 提供 12 份虚构文档、23 次有序事件、41 条 QA，包含更新、撤销、重发、历史、多跳、冲突、独立来源及同文异版。标注待独立人工复核。它不替换 samples/，不改变共享 EvaluationCase。

```powershell
python datasets/build_versioned.py
python -m experiments.evaluation.run validate --dataset datasets/versioned
python -m experiments.evaluation.run validate --dataset datasets/samples
```

生成器只写本目录的小型数据，不调用模型。数据哈希、分组、逻辑到实际修订号映射及逐题预测随实验运行保存。基线只能读取该时点语料；禁止传入金标准或未来事件内容。运行和截图命令见 [实验说明](../experiments/README.md)。
