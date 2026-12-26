# 环境配置 · A、D

[.env.example](../.env.example) 是 A 和 D 对接进程环境时的变量清单。模型参数集中在 [hipporag.example.json](hipporag.example.json)，B 和 C 共同维护。`OPENAI_API_KEY` 等凭据从本地环境读取，真实配置可放在忽略的 `runtime/`。B 在构建 manifest 时把影响索引结果的全部参数纳入配置身份，包括固定的上游提交、LLM、embedding、端点和解析配置。

后端默认端口 8000，私有 D 网关默认端口 8081。D 后续记录 Fabric 测试网版本、通道、链码和部署步骤。A 负责维护本地启动说明，成员可仅启动自己要调试的组件。

E/F 同机并行环境及启动、停止、健康检查入口见 [演示与实验部署说明](../docs/local-integration-deployment.md)。
