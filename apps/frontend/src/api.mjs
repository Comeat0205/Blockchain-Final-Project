// E calls the public API through this module. A fixture can be supplied locally.
export function createApi({
  baseUrl = "",
  fixture,
  fetcher = globalThis.fetch,
} = {}) {
  async function request(method, path, payload) {
    const endpoint = `/api/v1${path}`;
    const route = `${method} ${endpoint}`;
    if (fixture !== undefined) {
      if (!Object.hasOwn(fixture, route)) {
        throw new Error(`Missing TraceRAG fixture for ${route}`);
      }
      return structuredClone(fixture[route]);
    }
    let response, result;
    try {
      response = await fetcher(`${baseUrl.replace(/\/$/, "")}${endpoint}`, {
        method,
        signal: AbortSignal.timeout(90000),
        ...(payload === undefined
          ? {}
          : {
              headers: { "Content-Type": "application/json; charset=utf-8" },
              body: JSON.stringify(payload),
            }),
      });
      result = await response.json();
    } catch {
      throw Object.assign(new Error("未收到完整的 API 响应"), {
        code: "TRANSPORT_ERROR",
        status: response?.status || 0,
      });
    }
    if (!response.ok) {
      throw Object.assign(new Error(result.message), {
        code: result.code,
        status: response.status,
      });
    }
    if (path === "/health" || path === "/query") {
      modes.retrieval = response.headers.get("X-TraceRAG-Retrieval-Mode");
      modes.generation = response.headers.get("X-TraceRAG-Generation-Mode");
    }
    return result;
  }

  const documentPath = (docId) => `/documents/${encodeURIComponent(docId)}`;
  const modes = { retrieval: null, generation: null };
  function params(values) {
    const query = new URLSearchParams(
      Object.entries(values).filter(([, v]) => v != null && v !== ""),
    );
    return query.size ? "?" + query : "";
  }
  return {
    modes,
    documents: (revision) =>
      request("GET", "/documents" + params({ as_of_revision: revision })),
    graph: ({ as_of_revision, doc_id, limit } = {}) =>
      request(
        "GET",
        "/knowledge-graph" + params({ as_of_revision, doc_id, limit }),
      ),
    health: () => request("GET", "/health"),
    publish: (docId, body) =>
      request("POST", `${documentPath(docId)}/versions`, body),
    revoke: (docId, version, body) =>
      request(
        "POST",
        `${documentPath(docId)}/versions/${version}/revoke`,
        body,
      ),
    history: (docId) => request("GET", `${documentPath(docId)}/history`),
    query: (body) => request("POST", "/query", body),
    verify: (body) => request("POST", "/citations/verify", body),
  };
}
