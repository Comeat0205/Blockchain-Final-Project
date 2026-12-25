# 本地运行数据

A 维护目录约定，成员按模块写入自己的路径。仓库只跟踪本说明。

| 路径 | 数据和负责人 |
| --- | --- |
| `runtime/documents/<sha256>` | 原始字节，A |
| `runtime/indexes/<index_id>/` | 已发布的知识索引视图和 manifest，B 构建，A 调度 |
| `runtime/models/` | 模型和供应商缓存，B、C |
| `runtime/fabric/` | 测试网本地配置和凭据，D |
| `runtime/evaluation/` | 评测预测与指标，F |
