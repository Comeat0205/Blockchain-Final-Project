import "./style.css";
import fixtures from "../mocks/scenarios.json";
import { createApi } from "./api.mjs";
import { createDemo } from "./demo.mjs";
import { library } from "./library.mjs";
import { question, graph } from "./explore.mjs";
import { icon, esc, revisionLabel } from "./ui.mjs";

const pages = {
  library: ["知识库", library, "library"],
  question: ["智能问答", question, "chat"],
  graph: ["知识图谱", graph, "graph"],
};
const base =
  import.meta.env.VITE_TRACERAG_API_BASE_URL || "http://127.0.0.1:8000";
const initialMode =
  import.meta.env.VITE_TRACERAG_MODE === "real" ? "real" : "mock";
let mode = sessionStorage.getItem("tracerag-mode") || initialMode;
let stage = 2,
  revision = null,
  api,
  demo;
const pendingKey = "tracerag-pending:" + base;
let demoPending = null;
function connect() {
  api =
    mode === "mock"
      ? (demo ??= createDemo(fixtures, stage))
      : createApi({ baseUrl: import.meta.env.DEV ? "" : base });
}
connect();
const root = document.querySelector("#app");
root.innerHTML = `<aside><div class="brand"><span>${icon("layers")}</span>TraceRAG</div><div class="subbrand">可信知识工作台</div>
<nav aria-label="主导航">${Object.entries(pages)
  .map(
    ([id, [name, , symbol]]) => `<a href="#${id}">${icon(symbol)}${name}</a>`,
  )
  .join("")}</nav>
<section class="connection"><label>数据连接<select id="mode"><option value="mock">模拟演示</option><option value="real">后端 API</option></select></label>
<div id="connectionInfo" aria-live="polite"></div></section></aside>
<div class="workspace"><div class="top"><span>工作空间 <em>/</em> <b id="crumb"></b></span><span class="badge" id="badge"></span></div>
<main><div class="toolbar"><div id="stagebox"><label>演示场景 <select id="stage">
<option value="1">R1 · 初次发布</option><option value="2" selected>R2 · 更新版本</option><option value="3">R3 · 撤销版本</option></select></label></div>
<form id="snapshot"><label>快照 <input aria-label="历史修订号" type="number" min="0" max="9007199254740991" placeholder="最新" step="1"></label><button>应用</button><button type="button" id="latest">最新</button></form></div>
<div id="view"></div><div id="toast" role="status"></div></main></div>`;
const $ = (s) => root.querySelector(s);
function pending() {
  return mode === "mock"
    ? demoPending
    : JSON.parse(sessionStorage.getItem(pendingKey) || "null");
}
function setPending(value) {
  if (mode === "mock") demoPending = value;
  else if (value) sessionStorage.setItem(pendingKey, JSON.stringify(value));
  else sessionStorage.removeItem(pendingKey);
}
let toastTimer;
function toast(value) {
  $("#toast").textContent = value;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("#toast").textContent = ""), 10000);
}
async function health() {
  const client = api,
    out = $("#connectionInfo");
  out.textContent = "正在连接…";
  try {
    const h = await client.health();
    if (client !== api) return;
    out.innerHTML =
      "账本　" +
      esc(h.mode) +
      "<br>检索　" +
      esc(client.modes.retrieval || "未知") +
      "<br>生成　" +
      esc(client.modes.generation || "未知");
  } catch {
    if (client === api) {
      out.innerHTML = "连接失败 <button>重试</button>";
      out.querySelector("button").onclick = health;
    }
  }
}
function render() {
  const key = Object.hasOwn(pages, location.hash.slice(1))
    ? location.hash.slice(1)
    : "library";
  const [name, draw] = pages[key],
    client = api;
  $("#crumb").textContent = name;
  document.title = name + " · TraceRAG";
  $("#mode").value = mode;
  $("#stagebox").hidden = mode !== "mock";
  $("#badge").textContent =
    (mode === "mock" ? "模拟演示" : "后端 API") +
    " · " +
    revisionLabel(revision);
  $("#snapshot input").value = revision ?? "";
  for (const a of root.querySelectorAll("nav a")) {
    if (a.hash === "#" + key) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  const page = document.createElement("div");
  $("#view").replaceChildren(page);
  let capability;
  draw(page, {
    api: client,
    revision,
    pending,
    setPending,
    toast,
    hasList: () =>
      (capability ??= client.documents().then(
        (data) =>
          Number.isSafeInteger(data.ledger_revision) &&
          data.ledger_revision >= 0,
        () => false,
      )),
  });
}
$("#mode").onchange = (e) => {
  mode = e.target.value;
  sessionStorage.setItem("tracerag-mode", mode);
  revision = null;
  connect();
  render();
  void health();
};
$("#stage").onchange = (e) => {
  stage = Number(e.target.value);
  revision = null;
  demoPending = null;
  demo = null;
  connect();
  render();
};
$("#snapshot").onsubmit = (e) => {
  e.preventDefault();
  const input = $("#snapshot input");
  revision = input.value === "" ? null : input.valueAsNumber;
  render();
};
$("#latest").onclick = () => {
  revision = null;
  render();
};
window.onhashchange = render;
render();
void health();
