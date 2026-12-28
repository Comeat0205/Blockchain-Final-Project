import { esc, icon, issue, kindName, tag, docPattern } from "./ui.mjs";
import { bindDocumentInput } from "./document-input.mjs";

export function library(root, ctx) {
  const { api, revision } = ctx;
  let activeId = "",
    historyToken = 0,
    listToken = 0,
    records = [];
  root.innerHTML = `<div class="sectionHead"><div><h1>知识库</h1><p>管理知识文档，追踪每一次版本变更。</p></div>
    <button class="primary" id="new">${icon("plus")}发布文档</button></div>
    <div class="metrics">
      <div><i>${icon("file")}</i><section>有效文档<strong id="count">—</strong></section></div>
      <div><i>${icon("layers")}</i><section>账本修订号<strong id="ledger">—</strong></section></div>
      <div><i>${icon("time")}</i><section>快照视图<strong>${revision == null ? "最新" : "历史"}</strong></section></div>
    </div>
    <section class="panel"><header><h2>文档目录</h2><button id="refresh">刷新</button></header>
      <label class="search">${icon("search")}<input id="filter" placeholder="请输入标题或文档 ID" aria-label="搜索文档"></label>
      <div id="catalog" aria-live="polite"></div></section>
    <section class="panel"><header><h2>版本时间线</h2><form id="lookup"><input required pattern="${docPattern}" aria-label="查询文档 ID" placeholder="请输入文档 ID"><button>查历史</button></form></header>
    <div id="history" aria-live="polite" class="muted">选择一份文档，或输入文档 ID 查询历史。</div></section>`;
  const $ = (s) => root.querySelector(s);
  $("#new").disabled = revision != null && !ctx.pending();
  $("#new").onclick = () => editor(ctx, "", null, load);
  if (ctx.pending()) {
    $("#new").textContent = "确认待处理操作";
  }
  const catalog = $("#catalog"),
    hist = $("#history");
  function table() {
    const q = $("#filter").value.trim().toLowerCase();
    const rows = records.filter((r) =>
      (r.key.doc_id + " " + r.source.title).toLowerCase().includes(q),
    );
    catalog.innerHTML = rows.length
      ? '<div class="scroll"><table><thead><tr><th>文档名称 / ID</th><th>版本</th><th>来源</th><th>发布修订号</th><th></th></tr></thead><tbody>' +
        rows
          .map(
            (
              r,
              i,
            ) => `<tr><td><div class="doccell"><i>${icon("file")}</i><div><b>${esc(r.source.title)}</b><small>${esc(r.key.doc_id)}</small></div></div></td>
      <td>${tag("V" + r.key.version)}</td><td class="uri">${esc(r.source.uri || "未提供")}</td><td>R${esc(r.published_revision)}</td><td><button data-row="${i}">查看历史</button></td></tr>`,
          )
          .join("") +
        "</tbody></table></div>"
      : '<p class="empty">' +
        (q ? "没有匹配的文档。" : "此快照没有有效文档。") +
        "</p>";
    for (const b of catalog.querySelectorAll("[data-row]"))
      b.onclick = () => showHistory(rows[b.dataset.row].key.doc_id);
  }
  async function load(id) {
    const token = ++listToken;
    catalog.textContent = "正在读取文档…";
    $("#filter").disabled = true;
    if (id || activeId) void showHistory(id || activeId);
    try {
      const data = await api.documents(revision);
      if (token !== listToken) return;
      records = data.items;
      $("#count").textContent = records.length;
      $("#ledger").textContent = "R" + data.ledger_revision;
      $("#filter").disabled = false;
      table();
      if (!activeId && records.length) void showHistory(records[0].key.doc_id);
    } catch (e) {
      if (token !== listToken) return;
      $("#count").textContent = $("#ledger").textContent = "—";
      catalog.innerHTML =
        issue(e, true) +
        '<p class="muted">可通过下方文档 ID 查询历史和管理版本。</p>';
    }
  }
  async function showHistory(id) {
    activeId = id;
    const token = ++historyToken;
    $("#lookup input").value = id;
    hist.textContent = "正在读取历史…";
    try {
      const { events } = await api.history(id);
      if (token !== historyToken) return;
      const visible = events
        .filter((e) => revision == null || e.revision <= revision)
        .reverse();
      hist.innerHTML =
        '<div class="detailhead"><b>' +
        esc(id) +
        '</b><span id="actions"></span></div>' +
        (visible
          .map(
            (
              e,
            ) => `<div class="event"><i></i><div><b>${kindName[e.kind]} V${esc(e.record.key.version)}</b> ${tag("R" + e.revision)}
        <p>${esc(e.reason || e.record.source.title)}</p><p><small>全文哈希 · <code>${esc(e.record.content_hash)}</code></small></p><small>交易 ID · ${esc(e.tx_id || "无交易 ID")}</small></div></div>`,
          )
          .join("") || "<p>此修订号尚无事件。</p>");
      if (revision == null && visible.length) {
        $("#actions").innerHTML =
          '<button id="edit">更新版本</button> ' +
          (visible[0].kind !== "revoke"
            ? '<button id="revoke">撤销版本</button>'
            : "");
        $("#edit").onclick = () => editor(ctx, id, visible[0], load);
        if ($("#revoke"))
          $("#revoke").onclick = () => editor(ctx, id, visible[0], load, true);
      }
    } catch (e) {
      if (token === historyToken) hist.innerHTML = issue(e);
    }
  }
  $("#filter").oninput = table;
  $("#refresh").onclick = () => load();
  $("#lookup").onsubmit = (e) => {
    e.preventDefault();
    void showHistory($("#lookup input").value.trim());
  };
  void load();
}

function editor(ctx, id, last, onDone, revoke = false) {
  const dialog = document.createElement("dialog");
  document.body.append(dialog);
  const pending = ctx.pending();
  if (pending) {
    id = pending.id;
    revoke = pending.kind === "revoke";
  }
  const prior =
    pending?.body.expected_version ?? last?.record.key.version ?? null;
  const heading = revoke ? "撤销版本" : prior ? "更新版本" : "发布文档";
  dialog.innerHTML = `<form><header><h2>${heading}</h2><button aria-label="关闭" type="button">×</button></header>
    <fieldset><label>文档 ID<input name="id" value="${esc(id)}" pattern="${docPattern}" required ${id ? "readonly" : ""}></label>
    ${
      revoke
        ? '<label>撤销原因<textarea required maxlength="1000" name="reason"></textarea></label>'
        : `<label>标题<input name="title" maxlength="256" required></label>
           <label>来源 URI（可选）<input type="url" name="uri" maxlength="2048"></label>
           <div class="bodyEditor">
             <div class="bodyHead">
               <label for="editorContent">正文（UTF-8）</label>
               ${pending ? "" : `<button type="button" id="upload">${icon("upload")}上传文档</button>
               <input hidden type="file" id="documentFile" accept=".txt,.md,.markdown,.docx,.pdf" aria-label="选择文档">`}
             </div>
             <textarea id="editorContent" required name="content" maxlength="1000000" placeholder="请输入正文，或上传文档" aria-describedby="bodyHint"></textarea>
             <div class="bodyMeta"><small id="bodyHint">TXT、Markdown、DOCX、文字版 PDF · 最大 10 MB</small><small id="charCount"></small></div>
             <div id="fileStatus" role="status"></div>
           </div>`
    }
    </fieldset><p class="muted">${prior ? "根据已读取的 V" + esc(prior) + " 提交变更。" : "首发将检查文档 ID 是否已存在。"}</p>
    <div id="feedback" aria-live="polite"></div><footer><button class="primary" id="submit">${heading}</button></footer></form>`;
  const form = dialog.querySelector("form"),
    fields = form.elements,
    button = dialog.querySelector("#submit"),
    feedback = dialog.querySelector("#feedback");
  if (!revoke) {
    fields.title.value =
      pending?.body.source.title ?? last?.record.source.title ?? "";
    fields.uri.value =
      pending?.body.source.uri ?? last?.record.source.uri ?? "";
    fields.content.value = pending?.body.content ?? "";
    bindDocumentInput(form);
  } else fields.reason.value = pending?.body.reason ?? "";
  if (pending) {
    form.querySelector("fieldset").disabled = true;
    button.textContent = "重试原请求";
  }
  let busy = false;
  dialog.querySelector("header button").onclick = () => dialog.close();
  dialog.oncancel = (e) => {
    if (busy) e.preventDefault();
  };
  dialog.onclose = () => dialog.remove();
  form.onsubmit = async (e) => {
    e.preventDefault();
    if (busy || button.disabled) return;
    busy = true;
    button.disabled = true;
    const upload = dialog.querySelector("#upload");
    if (upload) upload.disabled = true;
    dialog.querySelector("header button").disabled = true;
    feedback.textContent = "正在提交…";
    const key = fields.id.value;
    let op = ctx.pending();
    try {
      if (!op) {
        if (!last) {
          try {
            const history = await ctx.api.history(key);
            if (history.events.length) {
              feedback.textContent = "文档已存在，请从版本时间线选择更新。";
              onDone(key);
              return;
            }
          } catch (err) {
            if (err.status !== 404) throw err;
          }
        }
        const operation_id = crypto.randomUUID();
        const body = revoke
          ? { operation_id, reason: fields.reason.value }
          : {
              operation_id,
              expected_version: prior,
              content: fields.content.value,
              source: {
                title: fields.title.value,
                uri: fields.uri.value || null,
              },
              depends_on: [],
            };
        op = {
          id: key,
          version: prior,
          kind: revoke ? "revoke" : "publish",
          body,
        };
        ctx.setPending(op);
      }
      const result =
        op.kind === "revoke"
          ? await ctx.api.revoke(op.id, op.version, op.body)
          : await ctx.api.publish(op.id, op.body);
      ctx.setPending(null);
      ctx.toast(
        kindName[result.event.kind] +
          "成功 · R" +
          result.event.revision +
          " · 交易 ID " +
          (result.event.tx_id || "无"),
      );
      onDone(op.id);
      dialog.close();
    } catch (err) {
      feedback.innerHTML = issue(err);
      if (
        op &&
        (err.code === "TRANSPORT_ERROR" ||
          err.code === "COMMIT_UNKNOWN" ||
          err.status >= 500)
      ) {
        feedback.append(" 已保留操作 ID 和原始请求，可安全重试。");
        form.querySelector("fieldset").disabled = true;
        button.textContent = "重试原请求";
      } else {
        ctx.setPending(null);
        if (err.status === 409) {
          onDone(key);
          form.querySelector("fieldset").disabled = true;
          button.hidden = true;
        }
      }
    } finally {
      busy = false;
      button.disabled = false;
      if (upload) upload.disabled = false;
      dialog.querySelector("header button").disabled = false;
    }
  };
  dialog.showModal();
}
