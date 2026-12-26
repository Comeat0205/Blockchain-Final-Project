import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createApi } from "../src/api.mjs";
import { createDemo } from "../src/demo.mjs";
import { message } from "../src/ui.mjs";

const fixtures = JSON.parse(
  await readFile(new URL("../mocks/scenarios.json", import.meta.url), "utf8"),
);
test("proposal URLs encode filters, preserve zero, omit absent values", async () => {
  const urls = [];
  const api = createApi({
    fetcher: async (url) => {
      urls.push(url);
      return Response.json({});
    },
  });
  await api.documents();
  await api.documents(0);
  await api.graph({ doc_id: "a /中", limit: 1 });
  await api.graph();
  assert.deepEqual(urls, [
    "/api/v1/documents",
    "/api/v1/documents?as_of_revision=0",
    "/api/v1/knowledge-graph?doc_id=a+%2F%E4%B8%AD&limit=1",
    "/api/v1/knowledge-graph",
  ]);
  await assert.rejects(
    createApi({ fixture: { "GET /api/v1/documents": {} } }).documents(1),
    /Missing/,
  );
});
test("response modes are independent and transport errors are recognized", async () => {
  const api = createApi({
    fetcher: async () =>
      Response.json(
        { mode: "fabric" },
        { headers: { "X-TraceRAG-Retrieval-Mode": "hipporag" } },
      ),
  });
  assert.deepEqual(await api.health(), { mode: "fabric" });
  assert.deepEqual(api.modes, { retrieval: "hipporag", generation: null });
  await assert.rejects(
    createApi({ fetcher: async () => new Response("invalid") }).query({}),
    { code: "TRANSPORT_ERROR" },
  );
});
test("explicit index and generic dependency failures have distinct messages", () => {
  assert.notEqual(
    message({
      code: "DEPENDENCY_UNAVAILABLE",
      status: 503,
      message: "Index view is building.",
    }),
    message({
      code: "DEPENDENCY_UNAVAILABLE",
      status: 503,
      message: "unavailable",
    }),
  );
});
test("demo snapshot, graph and answer refer to the same revision through revoke", async () => {
  const api = createDemo(fixtures, 3);
  for (const [r, answer] of [
    [1, "周五"],
    [2, "周日"],
    [3, null],
  ]) {
    const q = await api.query({
      question: "实验在哪天提交",
      as_of_revision: r,
    });
    const g = await api.graph({ as_of_revision: r });
    assert.equal(q.answer, answer);
    assert.equal(q.ledger_revision, g.ledger_revision);
    assert.equal((await api.documents(r)).items.length, answer ? 1 : 0);
    if (answer)
      assert.deepEqual(q.citations[0].ref, g.edges[0].evidence_refs[0]);
    else assert.equal(g.edges.length, 0);
  }
  await assert.rejects(api.documents(7), { status: 400 });
});
test("demo writes, retry identity and republish after revoke", async () => {
  const api = createDemo(fixtures, 3);
  const b = {
    operation_id: "republish",
    expected_version: 2,
    source: { title: "新版本", uri: null },
    content: "新文本",
    depends_on: [],
  };
  assert.deepEqual(
    await api.publish("course-notice", b),
    await api.publish("course-notice", b),
  );
  assert.equal((await api.documents()).items[0].key.version, 3);
  await assert.rejects(
    api.publish("course-notice", { ...b, content: "冲突" }),
    { code: "OPERATION_CONFLICT" },
  );
  assert.equal((await api.history("course-notice")).events.length, 4);
});
