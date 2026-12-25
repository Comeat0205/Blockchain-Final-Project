// E calls the public API through this module. A fixture can be supplied locally.
export function createApi({ baseUrl = "", fixture, fetcher = globalThis.fetch } = {}) {
  async function request(method, path, payload) {
    const endpoint = `/api/v1${path}`;
    const route = `${method} ${endpoint}`;
    if (fixture !== undefined) {
      if (!Object.hasOwn(fixture, route)) {
        throw new Error(`Missing TraceRAG fixture for ${route}`);
      }
      return structuredClone(fixture[route]);
    }
    const response = await fetcher(`${baseUrl.replace(/\/$/, "")}${endpoint}`, {
      method,
      ...(payload === undefined ? {} : {
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }),
    });
    const result = await response.json();
    if (!response.ok) {
      throw Object.assign(new Error(result.message), {
        code: result.code,
        status: response.status,
      });
    }
    return result;
  }

  const documentPath = (docId) => `/documents/${encodeURIComponent(docId)}`;
  return {
    health: () => request("GET", "/health"),
    publish: (docId, body) => request("POST", `${documentPath(docId)}/versions`, body),
    revoke: (docId, version, body) =>
      request("POST", `${documentPath(docId)}/versions/${version}/revoke`, body),
    history: (docId) => request("GET", `${documentPath(docId)}/history`),
    query: (body) => request("POST", "/query", body),
    verify: (body) => request("POST", "/citations/verify", body),
  };
}
