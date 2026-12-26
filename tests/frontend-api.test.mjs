import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { createApi } from "../apps/frontend/src/api.mjs";

const { responses, alternatives } = JSON.parse(
  await readFile(new URL("../apps/frontend/mocks/scenarios.json", import.meta.url), "utf8"),
);
const docId = "course-notice";

test("E can use the existing API client methods with fixtures and no network", async () => {
  const api = createApi({ fixture: responses });
  assert.equal((await api.health()).mode, "mock");
  assert.equal((await api.publish(docId, {})).event.kind, "update");
  assert.equal((await api.revoke(docId, 2, {})).event.kind, "revoke");
  assert.deepEqual((await api.history(docId)).events.map(({ revision }) => revision), [1, 2, 3]);
  assert.equal((await api.query({ question: "?" })).answer, "周日");
  assert.equal((await api.verify({})).verdict, "mock");

  const historical = createApi({
    fixture: { ...responses, "POST /api/v1/query": alternatives.query_at_revision_1 },
  });
  assert.equal((await historical.query({ as_of_revision: 1 })).answer, "周五");
  await assert.rejects(api.history("missing"), /Missing TraceRAG fixture/);
});

test("live mode sends the citation reference and surfaces API errors", async () => {
  const fixture = responses["POST /api/v1/citations/verify"];
  const body = { ref: fixture.ref, ledger_revision: fixture.ledger_revision };
  const api = createApi({
    baseUrl: "http://127.0.0.1:8000/",
    fetcher: async (url, options) => {
      assert.equal(url, "http://127.0.0.1:8000/api/v1/citations/verify");
      assert.equal(options.method, "POST");
      assert.deepEqual(JSON.parse(options.body), body);
      return new Response(JSON.stringify({ code: "DEPENDENCY_UNAVAILABLE", message: "offline" }), {
        status: 503,
      });
    },
  });
  await assert.rejects(api.verify(body), { code: "DEPENDENCY_UNAVAILABLE", status: 503 });
});
