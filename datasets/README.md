# F · 数据集

负责语料来源、版本变更序列、QA 金标准和数据集记录。 [samples/documents.json](samples/documents.json) 按顺序提供发布、更新和撤销请求。[samples/qa.jsonl](samples/qa.jsonl) 每行一个标注用例。样本是一份虚构的课程通知，不需要下载。

样本按独立空账本中修订号从 0 开始设计。真实评测客户端应记录本次写入返回的修订号，并据此映射历史样本。金标准按文档 ID 和版本号标注，含预期弃答用例。后续增加多文档、多跳和错误来源等小样例。

数据集原始文件放 `datasets/raw/`，处理结果放 `datasets/processed/`，两者由 Git 忽略。根契约测试校验样本格式与前端 mock 的版本、哈希和答案一致。
