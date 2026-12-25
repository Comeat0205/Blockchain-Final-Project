# Git 分支协作

以团队远端的 `main` 为共同基线，按功能开短分支。每个成员先在自己的目录交付可单测的变更，再由 A 合入下一轮联调需要的依赖。

| 成员 | 分支示例 | 默认评审搭档 |
| --- | --- | --- |
| A | `feat/a-backend-workflow` | 受影响的模块成员 |
| B | `feat/b-index-lifecycle` | C |
| C | `feat/c-evidence-and-qa` | B、A |
| D | `feat/d-fabric-version-ledger` | A |
| E | `feat/e-citation-view` | A |
| F | `feat/f-dense-rag-baseline` | B 或 C |

1. 从最新 `main` 创建分支。提交围绕一个目的，PR 附本地测试命令、样例输入和跨模块影响。
2. 涉及 `contracts/` 的变更先请接口两端评审。同步更新类型、OpenAPI、fixture 和契约测试。需要破坏兼容性时由接口两端确定切换方案。
3. 在 PR 内解决与当前 `main` 的冲突，至少一名接口消费者或供应方评审通过后合并。联调按 [模块协作说明](integration.md) 的顺序推进，双方分支尚未合并时可临时用测试替身。
4. 提交前检查 `git status --short` 与 `git diff --check`。真实密钥、模型和数据工件放在忽略目录。小型样本进入 `datasets/samples/`，并记录其来源。
