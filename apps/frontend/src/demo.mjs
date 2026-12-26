// Isolated, volatile teaching ledger. Graph relationships and answers come from the two fixtures.
export function createDemo({ responses, alternatives }, stage = 2) {
  const history =
    responses["GET /api/v1/documents/course-notice/history"].events;
  const events = structuredClone(history.slice(0, stage));
  const answers = [
    alternatives.query_at_revision_1,
    responses["POST /api/v1/query"],
  ];
  const calls = new Map();
  function fail(status, code, message) {
    throw Object.assign(new Error(message), { status, code });
  }
  function snapshot(revision) {
    const r = revision ?? events.length;
    if (!Number.isSafeInteger(r) || r < 0 || r > events.length)
      fail(400, "INVALID_REQUEST", "revision");
    const active = new Map();
    for (const event of events.slice(0, r)) {
      const id = event.record.key.doc_id;
      if (event.kind === "revoke") active.delete(id);
      else active.set(id, event.record);
    }
    return {
      mode: "mock",
      ledger_revision: r,
      items: [...active.values()].sort((a, b) =>
        a.key.doc_id.localeCompare(b.key.doc_id),
      ),
    };
  }
  function sample(record) {
    return answers.find(
      (a) =>
        a.citations[0].content_hash === record.content_hash &&
        record.key.doc_id === "course-notice" &&
        a.citations[0].ref.key.version === record.key.version,
    );
  }
  async function write(id, body, revokeVersion) {
    const signature = JSON.stringify([id, body, revokeVersion]);
    const prior = calls.get(body.operation_id);
    if (prior) {
      if (prior.signature !== signature)
        fail(409, "OPERATION_CONFLICT", "operation");
      return prior.result;
    }
    const last = events.findLast((e) => e.record.key.doc_id === id);
    const version = last?.record.key.version ?? null;
    if (
      revokeVersion !== undefined
        ? revokeVersion !== version || last?.kind === "revoke"
        : body.expected_version !== version
    )
      fail(409, "VERSION_CONFLICT", "version");
    const revision = events.length + 1;
    const kind =
      revokeVersion !== undefined ? "revoke" : last ? "update" : "publish";
    let record = last?.record;
    if (kind !== "revoke") {
      const digest = await crypto.subtle.digest(
        "SHA-256",
        new TextEncoder().encode(body.content),
      );
      record = {
        key: { doc_id: id, version: (version ?? 0) + 1 },
        previous_version: version,
        source: body.source,
        content_hash: Array.from(new Uint8Array(digest), (b) =>
          b.toString(16).padStart(2, "0"),
        ).join(""),
        published_revision: revision,
        publication_tx_id: null,
        depends_on: [],
      };
    }
    const event = {
      kind,
      revision,
      record,
      tx_id: null,
      reason: body.reason ?? null,
    };
    events.push(event);
    const result = { mode: "mock", event };
    calls.set(body.operation_id, { signature, result });
    return result;
  }
  return {
    modes: { retrieval: "mock", generation: "mock" },
    health: async () => ({ mode: "mock", status: "ready" }),
    documents: async (r) => snapshot(r),
    history: async (id) => {
      const matches = events.filter((e) => e.record.key.doc_id === id);
      if (!matches.length) fail(404, "NOT_FOUND", "document");
      return { mode: "mock", events: matches };
    },
    publish: (id, body) => write(id, body),
    revoke: (id, version, body) => write(id, body, version),
    query: async ({ question, as_of_revision }) => {
      const { items, ledger_revision } = snapshot(as_of_revision);
      const record = items.find((r) => sample(r));
      if (
        record &&
        /实验.*(提交|截止)|提交.*(时间|日期|哪天|周几)/u.test(question)
      ) {
        const answer = structuredClone(sample(record));
        answer.citations[0].source = record.source;
        return { ...answer, ledger_revision };
      }
      return {
        mode: "mock",
        ledger_revision,
        status: "insufficient_evidence",
        answer: null,
        citations: [],
      };
    },
    graph: async ({ as_of_revision, doc_id, limit = 100 } = {}) => {
      const { items, ledger_revision } = snapshot(as_of_revision);
      const record = items.find(
        (r) => sample(r) && (!doc_id || r.key.doc_id === doc_id),
      );
      const answer = record && sample(record);
      const edges = answer
        ? [
            {
              edge_id: "demo-submission",
              source_node_id: "experiment",
              target_node_id: "day",
              predicate: "提交窗口",
              evidence_refs: [answer.citations[0].ref],
            },
          ]
        : [];
      return {
        mode: "mock",
        ledger_revision,
        edges: edges.slice(0, limit),
        truncated: edges.length > limit,
        nodes: answer
          ? [
              { node_id: "experiment", label: "课程实验" },
              { node_id: "day", label: answer.answer },
            ]
          : [],
      };
    },
    verify: async ({ ledger_revision, ref }) => {
      const { items } = snapshot(ledger_revision);
      const matches = items.some((r) => {
        const known = sample(r)?.citations[0].ref;
        return (
          known &&
          r.key.doc_id === ref.key.doc_id &&
          r.key.version === ref.key.version &&
          known.chunk_id === ref.chunk_id &&
          known.chunk_hash === ref.chunk_hash &&
          known.start_byte === ref.start_byte &&
          known.end_byte === ref.end_byte
        );
      });
      return {
        mode: "mock",
        ledger_revision,
        ref,
        verdict: matches ? "mock" : "rejected",
        reason: matches
          ? "模拟快照中存在该引用，未执行链上复验。"
          : "所选快照中没有对应的有效版本。",
      };
    },
  };
}
