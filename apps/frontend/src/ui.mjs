export const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const paths = {
  upload: "M12 16V3m-5 5 5-5 5 5M4 14v6h16v-6",
  library: "M3 5h4v15H3z M10 5h4v15h-4z M16 6l3-1 4 14-3 1z",
  chat: "M4 4h16v13H9l-5 4z M8 9h8 M8 12h5",
  graph:
    "M6 6l12 4-10 8-2-12 M9 6a3 3 0 1 1-6 0 3 3 0 0 1 6 0 M21 10a3 3 0 1 1-6 0 3 3 0 0 1 6 0 M11 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
  layers: "M2 8l10-5 10 5-10 5z M2 12l10 5 10-5 M2 16l10 5 10-5",
  file: "M5 2h9l5 5v15H5z M14 2v6h5 M8 13h8 M8 17h5",
  time: "M21 12a9 9 0 1 1-3-7 M12 6v6l4 3",
  plus: "M12 5v14 M5 12h14",
  arrow: "M4 12h15 M13 6l6 6-6 6",
  search: "M15 15l6 6 M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0",
};
export const icon = (name) =>
  '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="' +
  paths[name] +
  '"/></svg>';
export function indexPending(e) {
  return e.code === "DEPENDENCY_UNAVAILABLE" &&
    ["Index view is building.", "Index view is not ready."].includes(e.message);
}
export function message(e, proposed = false) {
  if (proposed && [404, 501].includes(e.status))
    return "接口待接入，请联系后端负责人。";
  if (e.code === "COMMIT_UNKNOWN") return "提交结果待确认，请重试原请求。";
  if (e.code === "TRANSPORT_ERROR")
    return "连接中断或响应不完整，请检查后端连接。";
  if (indexPending(e))
    return "索引正在构建或尚未就绪，请稍后重试。";
  return (
    {
      400: "输入或修订号无效，请检查后重试。",
      404: "未找到文档或版本。",
      409: "操作冲突，请刷新历史并重新确认。",
      503: "后端依赖暂不可用，请稍后重试。",
      500: "服务器内部错误，请联系后端负责人。",
    }[e.status] || "请求未完成，请重试。"
  );
}
export function issue(e, proposed = false) {
  return (
    '<p role="alert" class="notice">' +
    esc(message(e, proposed)) +
    " <small>" +
    esc(e.status || "") +
    " " +
    esc(/^[A-Z_]{1,40}$/.test(e.code) ? e.code : "") +
    "</small></p>"
  );
}
export const kindName = { publish: "发布", update: "更新", revoke: "撤销" };
export const tag = (text) => '<span class="tag">' + esc(text) + "</span>";
export const docPattern = "[A-Za-z0-9_\\-]{1,64}";
export function revisionLabel(r) {
  return r == null ? "最新快照" : "历史快照 · R" + r;
}
export function evidence(c, revision) {
  const r = c.ref;
  return (
    '<article class="evidence"><strong>' +
    esc(c.source?.title || r.key.doc_id) +
    "</strong> " +
    tag("V" + r.key.version) +
    (c.text ? "<blockquote>" + esc(c.text) + "</blockquote>" : "") +
    "<dl>" +
    Object.entries({
      "文档 ID": r.key.doc_id,
      片段: r.chunk_id,
      字节区间: r.start_byte + " – " + r.end_byte,
      片段哈希: r.chunk_hash,
      ...(c.content_hash
        ? {
            全文哈希: c.content_hash,
            发布交易: c.publication_tx_id || "无交易 ID",
            "来源 URI": c.source?.uri || "未提供",
          }
        : {}),
    })
      .map(([k, v]) => "<dt>" + k + "</dt><dd>" + esc(v) + "</dd>")
      .join("") +
    "</dl>" +
    '<div class="actions"><button data-check="original">原快照复验 · R' +
    esc(revision) +
    "</button>" +
    '<button hidden data-check="latest">最新快照复验</button>' +
    '</div><div class="checks" aria-live="polite"></div></article>'
  );
}
export function bindEvidence(root, api, citations, revision, available) {
  root.querySelectorAll(".evidence").forEach((el, i) => {
    available.then((ok) => {
      el.querySelector('[data-check="latest"]').hidden = !ok;
    });
    for (const btn of el.querySelectorAll("[data-check]"))
      btn.onclick = async () => {
        const latest = btn.dataset.check === "latest";
        btn.disabled = true;
        const out = el.querySelector(".checks");
        const row = document.createElement("p");
        row.textContent = "正在复验…";
        out.append(row);
        try {
          const r = latest ? (await api.documents()).ledger_revision : revision;
          if (!Number.isSafeInteger(r) || r < 0)
            throw new Error("Missing ledger revision");
          const v = await api.verify({
            ref: citations[i].ref,
            ledger_revision: r,
          });
          const label = {
            verified: "完整性已验证",
            rejected: "引用未通过",
            mock: "模拟复验",
          };
          row.textContent =
            (latest ? "最新" : "原快照") +
            " · R" +
            v.ledger_revision +
            " · " +
            (v.mode === "mock" && v.verdict === "verified"
              ? "模拟复验"
              : label[v.verdict]) +
            " · " +
            (v.reason || "无附加说明");
        } catch (e) {
          row.innerHTML = issue(e, latest && e.status === 404);
        } finally {
          btn.disabled = false;
        }
      };
  });
}
