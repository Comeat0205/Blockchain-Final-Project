# B、C · 共享知识服务

[indexing/](indexing/README.md) 由 B 负责，[retrieval/](retrieval/README.md) 由 C 负责。A 将同一个 `HippoRagConfig` 分发给两者，从 B 加载固定视图，再把该视图的 `SharedIndex` 交给 C。索引缓存由 A 协调选定，B 负责格式与加载，C 通过句柄调用排名接口。

公共 Python 入口见 [共享类型](../../contracts/models.py)，模型配置示例见 [infrastructure](../../infrastructure/hipporag.example.json)。版本判断和链上访问经 A 完成。
