import {
  esc,
  icon,
  tag,
  issue,
  indexPending,
  evidence,
  bindEvidence,
  docPattern,
  revisionLabel,
} from "./ui.mjs";

export function question(root, ctx) {
  root.innerHTML = `<div class="sectionHead"><div><h1>智能问答</h1><p>在选定快照中检索答案，查看引用原文与版本。</p></div></div>
    <section class="panel"><form id="ask"><label>问题<textarea required maxlength="4000" name="question" placeholder="请输入问题"></textarea></label>
    <div class="formrow"><label>检索条数<input required type="number" name="top" value="5" min="1" max="20"></label><button class="primary">提交问题 ${icon("arrow")}</button></div></form></section>
    <section class="panel" aria-live="polite"><header><h2>回答与引用</h2></header><div id="answer" class="muted">提交问题后，在此查看回答。</div></section>`;
  const form = root.querySelector("form"),
    out = root.querySelector("#answer");
  form.onsubmit = async (e) => {
    e.preventDefault();
    const button = form.querySelector("button");
    if (button.disabled) return;
    button.disabled = true;
    out.textContent = "正在检索证据…";
    try {
      const data = await ctx.api.query({
        question: form.elements.question.value,
        top_k: Number(form.elements.top.value),
        as_of_revision: ctx.revision,
      });
      const available = ctx.hasList();
      out.innerHTML =
        tag(
          (ctx.revision == null ? "提交时快照" : "历史快照") +
            " · R" +
            data.ledger_revision,
        ) +
        " " +
        tag("账本 · " + data.mode) +
        " " +
        tag("检索 · " + (ctx.api.modes.retrieval || "未知")) +
        " " +
        tag("生成 · " + (ctx.api.modes.generation || "未知")) +
        (data.status === "insufficient_evidence"
          ? "<p>证据不足，此快照无法回答该问题。</p>"
          : "<h3>" +
            esc(data.answer) +
            "</h3><h4>证据引用</h4>" +
            data.citations
              .map((c) => evidence(c, data.ledger_revision))
              .join("") +
            "<small>复验仅检查引用在指定快照中的完整性。</small>");
      bindEvidence(
        out,
        ctx.api,
        data.citations,
        data.ledger_revision,
        available,
      );
    } catch (err) {
      out.innerHTML = issue(err) + "<p>可再次提交问题重试。</p>";
    } finally {
      button.disabled = false;
    }
  };
}

// Group by role, not API node order. An entity can appear in both columns.
function relationLayout(nodes, edges) {
  const labels = new Map(nodes.map((n) => [n.node_id, n.label]));
  const subjects = new Map();
  edges.forEach((edge, index) => {
    if (!subjects.has(edge.source_node_id)) subjects.set(edge.source_node_id, []);
    subjects.get(edge.source_node_id).push(index);
  });
  const rows = [...subjects.values()].flat();
  const objects = new Set(rows.map((i) => edges[i].target_node_id));
  const isolated = [...labels.keys()].filter((id) => !subjects.has(id) && !objects.has(id));
  const height = Math.max(290, Math.max(rows.length, isolated.length) * 78 + 90);
  const yAt = (i, size) => height / 2 + (i - (size - 1) / 2) * 78;
  const dots = [];
  function column(ids, x) {
    const positions = new Map();
    ids.forEach((id, i) => {
      const y = yAt(i, ids.length);
      positions.set(id, y);
      dots.push(`<g transform="translate(${x} ${y})"><circle r="15"/><circle class="core" r="5"/><text y="35">${esc(labels.get(id))}</text></g>`);
    });
    return positions;
  }
  const left = column([...subjects.keys()], 112);
  const right = column([...objects], 528);
  column(isolated, 320);
  // Each predicate gets its own horizontal lane, including parallel edges.
  const lines = rows.map((index, row) => {
    const edge = edges[index];
    const start = left.get(edge.source_node_id);
    const end = right.get(edge.target_node_id);
    const y = yAt(row, rows.length);
    const d = `M128 ${start} C188 ${start} 196 ${y} 256 ${y} H384 C444 ${y} 452 ${end} 509 ${end}`;
    return `<g data-edge="${index}" class="edge"><path d="${d}" marker-end="url(#relation-arrow)"/><text x="320" y="${y - 9}">${esc(edge.predicate)}</text></g>`;
  }).join("");
  return { labels, height, lines, dots: dots.join("") };
}

export function graph(root, ctx) {
  root.innerHTML = `<div class="sectionHead"><div><h1>知识图谱</h1><p>探索实体间的关系，沿关系查看来源证据。</p></div></div>
    <section class="panel"><form class="filters"><label>来源文档<input name="doc" pattern="${docPattern}" placeholder="请输入文档 ID"></label>
    <label>关系上限<input required type="number" name="limit" min="1" max="500" value="100"></label><button class="primary">查询图谱</button></form></section>
    <section class="panel"><header><h2>关系视图</h2><span class="muted">${revisionLabel(ctx.revision)}</span></header>
    <div class="filters"><label>节点标签<input type="search" name="label" placeholder="请输入节点标签"></label>
    <label>关系谓词<input type="search" name="predicate" placeholder="请输入关系谓词"></label></div>
    <div id="map" aria-live="polite"></div></section>
    <section class="panel"><header><h2>关系证据</h2></header><div id="proof" class="muted">选择一条关系查看其证据。</div></section>`;
  const form = root.querySelector("form"),
    map = root.querySelector("#map"),
    proof = root.querySelector("#proof");
  let token = 0;
  let snapshot;
  const labelInput = root.querySelector('[name="label"]');
  const predicateInput = root.querySelector('[name="predicate"]');
  async function refresh() {
    const ticket = ++token;
    snapshot = null;
    map.textContent = "正在加载图谱…";
    proof.textContent = "选择一条关系查看其证据。";
    try {
      const query = {
        as_of_revision: ctx.revision,
        doc_id: form.elements.doc.value,
        limit: Number(form.elements.limit.value),
      };
      for (let attempt = 0; ticket === token && root.isConnected; attempt++) {
        try {
          const g = await ctx.api.graph(query);
          if (ticket !== token || !root.isConnected) return;
          snapshot = g;
          render();
          return;
        } catch (e) {
          if (ticket !== token || !root.isConnected) return;
          if (attempt >= 30 || !indexPending(e)) throw e;
          map.textContent = "正在构建索引、提取关系，完成后将自动展示图谱…";
          await new Promise((resolve) => setTimeout(resolve, 2000));
        }
      }
    } catch (e) {
      if (ticket === token) map.innerHTML = issue(e, true);
    }
  }
  function render() {
    if (!snapshot) return;
    proof.textContent = "选择一条关系查看其证据。";
    const label = labelInput.value.trim().toLowerCase();
    const predicate = predicateInput.value.trim().toLowerCase();
    const matches = new Set(
      snapshot.nodes
        .filter((n) => n.label.toLowerCase().includes(label))
        .map((n) => n.node_id),
    );
    const edges = snapshot.edges.filter(
      (e) =>
        e.predicate.toLowerCase().includes(predicate) &&
        (matches.has(e.source_node_id) || matches.has(e.target_node_id)),
    );
    const endpoints = new Set(
      edges.flatMap((e) => [e.source_node_id, e.target_node_id]),
    );
    const g = {
      ...snapshot,
      edges,
      nodes: snapshot.nodes.filter(
        (n) =>
          endpoints.has(n.node_id) || (!predicate && matches.has(n.node_id)),
      ),
    };
    const latest = ctx.hasList();
    map.innerHTML =
      "<p>" +
      tag("R" + g.ledger_revision) +
      "　" +
      g.nodes.length +
      " 个实体 · " +
      g.edges.length +
      " 条关系</p>" +
      (g.truncated
        ? '<p class="notice">关系已截断，可提高关系上限或按文档筛选。</p>'
        : "");
    if (!g.nodes.length) {
      map.insertAdjacentHTML(
        "beforeend",
        '<p class="empty">此快照与筛选条件下没有关系。</p>',
      );
      return;
    }
    const { labels, height, lines, dots } = relationLayout(g.nodes, g.edges);
    const viewportHeight = Math.min(height, 570);
    map.insertAdjacentHTML(
      "beforeend",
      `<div class="canvas"><svg class="network" viewBox="0 0 640 ${viewportHeight}" style="--graph-height:${viewportHeight + 10}px" aria-label="关系图">
      <defs><marker id="relation-arrow" markerUnits="userSpaceOnUse" markerWidth="14" markerHeight="14" refX="14" refY="7" orient="auto"><path d="M0 0 L14 7 L0 14 L3 7 Z"/></marker></defs>
      <g>${lines}${dots}</g></svg>
      <div class="zoom"><button aria-label="缩小">−</button><button aria-label="放大">+</button><button>复位</button></div></div><div class="actions relations">${g.edges.map((e, i) => '<button data-edge="' + i + '">' + esc(labels.get(e.source_node_id)) + " → " + esc(e.predicate) + " → " + esc(labels.get(e.target_node_id)) + "</button>").join("")}</div>`,
    );
    for (const el of map.querySelectorAll("[data-edge]"))
      el.onclick = () => {
        const edge = g.edges[el.dataset.edge],
          citations = edge.evidence_refs.map((ref) => ({ ref }));
        proof.innerHTML =
          "<b>" +
          esc(edge.predicate) +
          "</b>" +
          citations.map((c) => evidence(c, g.ledger_revision)).join("");
        bindEvidence(proof, ctx.api, citations, g.ledger_revision, latest);
      };
    const svg = map.querySelector(".network");
    let scale = 1,
      x = 0,
      y = 0,
      drag;
    function paint() {
      svg.setAttribute("viewBox", [x, y, 640 / scale, viewportHeight / scale].join(" "));
    }
    function zoom(factor) {
      const old = scale;
      scale = Math.min(5, Math.max(0.4, scale * factor));
      x += 320 / old - 320 / scale;
      y += (viewportHeight / 2) * (1 / old - 1 / scale);
      paint();
    }
    const buttons = map.querySelectorAll(".zoom button");
    buttons[0].onclick = () => zoom(0.8);
    buttons[1].onclick = () => zoom(1.25);
    buttons[2].onclick = () => {
      x = y = 0;
      scale = 1;
      paint();
    };
    svg.onwheel = (e) => {
      e.preventDefault();
      zoom(e.deltaY < 0 ? 1.1 : 0.9);
    };
    svg.onpointerdown = (e) => {
      if (e.target.closest("[data-edge]")) return;
      drag = [e.clientX, e.clientY, x, y];
      svg.setPointerCapture(e.pointerId);
    };
    svg.onpointermove = (e) => {
      if (!drag) return;
      const unit = 1 / svg.getScreenCTM().a;
      x = drag[2] - (e.clientX - drag[0]) * unit;
      y = drag[3] - (e.clientY - drag[1]) * unit;
      paint();
    };
    svg.onlostpointercapture = () => {
      drag = null;
    };
  }
  labelInput.oninput = predicateInput.oninput = render;
  form.onsubmit = (e) => {
    e.preventDefault();
    void refresh();
  };
  void refresh();
}
