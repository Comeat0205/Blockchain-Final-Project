# 公共 API 提案 · 文档列表与知识图谱查询

阶段 4A 按以下提案实现，正式定义见 [公共 OpenAPI](../public.openapi.json) 和 [共享契约](../README.md)。

## GET /api/v1/documents

E 用于展示指定账本修订号下的有效文档和当前版本。A 从 D 的有效版本快照组装响应。

| 查询参数 | 类型 | 规则 |
| --- | --- | --- |
| `as_of_revision` | 非负整数，可省略 | 省略时由 D 解析最新已提交修订号。 |

`200` 响应包含 `mode`、实际查询的 `ledger_revision` 和按 `doc_id` 升序排列的 `items`。每项沿用现有的 `VersionRecord`，同一文档最多一项。空快照返回空数组，超出账本范围的修订号返回 `400 INVALID_REQUEST`，网关暂不可用返回 `503 DEPENDENCY_UNAVAILABLE`。

```json
{
  "mode": "mock",
  "ledger_revision": 1,
  "items": [
    {
      "key": {"doc_id": "course-notice", "version": 1},
      "content_hash": "48d35c2d28bcf82f7ef5a194cd79046099441e96fb9301481bed16aad57fe88c",
      "source": {"title": "课程通知（模拟数据）", "uri": "urn:tracerag:fixture:course-notice"},
      "previous_version": null,
      "depends_on": [],
      "published_revision": 1,
      "publication_tx_id": null
    }
  ]
}
```

## GET /api/v1/knowledge-graph

E 用于展示指定账本修订号的知识图谱。A 固定 D 的快照，读取 B 对应索引视图的图谱投影。

| 查询参数 | 类型 | 规则 |
| --- | --- | --- |
| `as_of_revision` | 非负整数，可省略 | 与文档列表一致。 |
| `doc_id` | 现有 `DocId`，可省略 | 只显示至少有一个证据片段来自该文档的关系；引用仍限定在当前快照。 |
| `limit` | 整数，可省略 | 返回的关系边上限，建议默认 100，范围 1 至 500。 |

`200` 响应包含 `mode`、`ledger_revision`、`nodes`、`edges` 和 `truncated`。节点为 `node_id` 和 `label`，关系边为 `edge_id`、`source_node_id`、`target_node_id`、`predicate` 和 `evidence_refs`。证据引用复用现有 `EvidenceRef`。A 按稳定边 ID 截取关系，并返回这些边引用的节点。有效结果为空时返回空节点和空边数组。非法请求返回 `400 INVALID_REQUEST`，所需的账本或图谱视图暂不可用时返回 `503 DEPENDENCY_UNAVAILABLE`。

```json
{
  "mode": "mock",
  "ledger_revision": 1,
  "nodes": [
    {"node_id": "course-experiment", "label": "课程实验"},
    {"node_id": "friday", "label": "周五"}
  ],
  "edges": [
    {
      "edge_id": "sample-edge-1",
      "source_node_id": "course-experiment",
      "target_node_id": "friday",
      "predicate": "提交窗口",
      "evidence_refs": [
        {
          "chunk_id": "course-notice:v1:b0-36",
          "key": {"doc_id": "course-notice", "version": 1},
          "start_byte": 0,
          "end_byte": 36,
          "chunk_hash": "48d35c2d28bcf82f7ef5a194cd79046099441e96fb9301481bed16aad57fe88c"
        }
      ]
    }
  ],
  "truncated": false
}
```

阶段 4A 复用 B 已有的工件与验证函数。B 后续需确认工件字段的兼容承诺，E 后续需通过实际页面确认显示及返回规模，协作边界见 [4A 联调说明](../../docs/phase-4a-integration.md)。
