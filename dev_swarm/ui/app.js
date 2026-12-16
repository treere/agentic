/* dev-swarm dashboard. Vanilla JS, no dependencies. API: GET /runs, /runs/:id, /runs/:id/events, /runs/:id/diff, POST /runs, /runs/:id/retry, DELETE /runs/:id. */
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const KINDS = ["submitted", "phase", "retry", "failed", "done", "cancelled", "interrupted", "result"];

const state = {
  runId: null, tab: "overview", q: "", status: "ALL",
  events: {}, diffs: {}, source: null, poller: null, timeTimer: null,
  autoscroll: true, kindFilter: "ALL", theme: localStorage.getItem("swarm-theme") || "",
};

/* ---------- helpers ---------- */
function toast(msg, bad) {
  const t = document.createElement("div");
  t.className = "toast" + (bad ? " bad" : "");
  t.textContent = msg;
  $("#toasts").appendChild(t);
  setTimeout(() => t.remove(), 4500);
}

async function api(path, opts) {
  let res;
  try {
    res = await fetch(path, opts);
  } catch (e) {
    setConn(false);
    throw new Error("cannot reach server");
  }
  setConn(true);
  if (!res.ok) throw new Error((await res.text()).slice(0, 300) || `HTTP ${res.status}`);
  const ct = res.headers.get("content-type") || "";
  return ct.includes("json") ? res.json() : res.text();
}

function setConn(live) {
  const el = $("#conn");
  el.classList.toggle("live", !!live);
  el.classList.toggle("dead", live === false);
  $("#connText").textContent = live ? "live" : live === false ? "down" : "…";
}

function timeago(iso) {
  if (!iso) return "—";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return `${Math.floor(s)}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

function duration(a, b) {
  if (!a) return "—";
  const s = Math.max(0, ((b ? new Date(b) : new Date()) - new Date(a)) / 1000);
  if (s < 60) return `${Math.floor(s)}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${Math.floor(s % 60)}s`;
  return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
}

function copyText(text, btn) {
  const done = () => { if (btn) { const o = btn.textContent; btn.textContent = "copied"; setTimeout(() => (btn.textContent = o), 1200); } };
  if (navigator.clipboard?.writeText) navigator.clipboard.writeText(text).then(done, () => toast("copy failed", true));
  else { const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select(); try { document.execCommand("copy"); done(); } catch { toast("copy failed", true); } ta.remove(); }
}

/* ---------- theme ---------- */
function applyTheme() {
  let t = state.theme;
  if (!t) t = matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  document.documentElement.dataset.theme = t;
}
$("#themeBtn").onclick = () => {
  state.theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("swarm-theme", state.theme);
  applyTheme();
};
applyTheme();

/* ---------- routing ---------- */
function route() {
  const m = location.hash.match(/^#\/runs\/([\w-]+)/);
  stopFollow();
  if (m) showRun(m[1], true);
  else showRuns();
}
addEventListener("hashchange", route);

/* ---------- runs view ---------- */
async function showRuns() {
  state.runId = null;
  const view = $("#view");
  view.innerHTML = `<div class="toolbar">
      <input id="q" type="search" placeholder="Search task or id…" value="${esc(state.q)}">
      ${["ALL", "RUNNING", "DONE", "FAILED", "CANCELLED"].map((s) => `<button class="chip${state.status === s ? " on" : ""}" data-st="${s}">${s}</button>`).join("")}
    </div><div id="runsBody"><p class="muted">Loading…</p></div>`;
  $("#q").oninput = (e) => { state.q = e.target.value; renderRuns(); };
  view.querySelectorAll(".chip").forEach((c) => (c.onclick = () => { state.status = c.dataset.st; showRuns(); }));
  clearInterval(state.poller);
  state.poller = setInterval(() => { if (!document.hidden) renderRuns(); }, 5000);
  await renderRuns();
}

let runsCache = [];
async function renderRuns() {
  try {
    runsCache = await api("/runs");
  } catch (e) { /* conn dot already red */ }
  const q = state.q.toLowerCase();
  const rows = runsCache
    .filter((r) => (state.status === "ALL" || r.outcome === state.status))
    .filter((r) => !q || r.task.toLowerCase().includes(q) || r.run_id.includes(q));
  const body = $("#runsBody");
  if (!body) return;
  if (!rows.length) { body.innerHTML = `<div class="empty">No runs yet — hit <b>New run</b> to start one.</div>`; return; }
  body.innerHTML = `<table class="runs"><thead><tr><th>run</th><th>task</th><th>outcome</th><th>phase</th><th>iters</th><th>age</th><th>took</th></tr></thead><tbody>` +
    rows.map((r) => `<tr data-run="${r.run_id}">
      <td class="mono">${r.run_id} <button class="copy" data-copy="${r.run_id}" title="copy run id">⧉</button></td>
      <td>${esc(r.task.slice(0, 70))}</td>
      <td><span class="pill ${r.outcome}">${r.outcome}</span></td>
      <td class="mono">${esc(r.phase)}</td><td>${r.iterations}</td>
      <td class="muted" title="${esc(r.created_at || "")}">${timeago(r.created_at)}</td>
      <td class="muted">${duration(r.created_at, r.finished_at)}</td></tr>`).join("") + `</tbody></table>`;
  body.querySelectorAll("tr[data-run]").forEach((tr) => (tr.onclick = (e) => {
    if (e.target.closest("button")) return;
    location.hash = `#/runs/${tr.dataset.run}`;
  }));
  body.querySelectorAll("[data-copy]").forEach((b) => (b.onclick = (e) => { e.stopPropagation(); copyText(b.dataset.copy, b); }));
}

/* ---------- run detail ---------- */
const CANON = ["plan", "implement", "test", "review", "integrate"];
function stepper(history, outcome) {
  const terminal = ["DONE", "FAILED", "CANCELLED", "INTERRUPTED"].includes(outcome);
  const last = history[history.length - 1];
  const extra = history.filter((p) => !CANON.includes(p) && p !== "done" && p !== "failed" && p !== "cancelled");
  const phases = [...CANON, ...extra.filter((p, i) => extra.indexOf(p) === i)];
  return `<div class="stepper">` + phases.map((p) => {
    let cls = "";
    if (history.includes(p) && !(terminal && p === last && outcome !== "DONE")) cls = "done";
    if (!terminal && p === last) cls = "current";
    if (terminal && p === last && outcome !== "DONE") cls = "failed";
    return `<div class="step ${cls}">${esc(p)}</div>`;
  }).join("") + `</div>`;
}

async function showRun(runId, follow) {
  state.runId = runId;
  let r;
  try {
    r = await api(`/runs/${runId}`);
  } catch (e) { $("#view").innerHTML = `<p><a class="crumb" href="#/">← runs</a></p><p class="error">${esc(e.message)}</p>`; return; }
  const term = ["DONE", "FAILED", "CANCELLED", "INTERRUPTED"].includes(r.outcome);
  const evs = state.events[runId] || [];
  const view = $("#view");
  view.innerHTML = `
    <p><a class="crumb" href="#/">← runs</a></p>
    <div class="card"><h2><span class="mono">${r.run_id}</span>
      <button class="copy" id="copyId" title="copy run id">⧉</button>
      <span class="pill ${r.outcome}">${r.outcome}</span></h2>
      <dl class="kv">
        <dt>task</dt><dd>${esc(r.task)}</dd>
        <dt>workspace</dt><dd class="mono">${esc(r.workspace_dir)}</dd>
        <dt>pipeline</dt><dd class="mono">${esc(r.pipeline_source || "default")}</dd>
        <dt>age / took</dt><dd>${timeago(r.created_at)} / ${duration(r.created_at, r.finished_at)} (${r.iterations} iters)</dd>
        ${r.integration?.branch ? `<dt>branch</dt><dd class="mono">${esc(r.integration.branch)} @ ${esc((r.integration.commit || "").slice(0, 12))} pushed=${r.integration.pushed} <button class="copy" id="copyBranch">⧉</button></dd>` : ""}
        ${r.error ? `<dt>error</dt><dd class="error">${esc(r.error.slice(0, 400))}</dd>` : ""}
      </dl>
      ${stepper(r.phase_history || [], r.outcome)}
      <div class="actions">
        ${term ? `<button id="retryBtn">Retry with same parameters</button>` : `<button id="cancelBtn" class="danger">Cancel run</button>`}
        <button id="exportBtn" class="ghost">Export JSON</button>
      </div>
    </div>
    <div class="tabs">
      ${["overview", "events", "diff"].map((t) => `<button data-tab="${t}" class="${state.tab === t ? "on" : ""}">${t[0].toUpperCase() + t.slice(1)}</button>`).join("")}
    </div>
    <div id="tabBody"></div>`;
  $("#copyId").onclick = (e) => copyText(r.run_id, e.target);
  const cb = $("#copyBranch");
  if (cb) cb.onclick = (e) => copyText(r.integration.branch, e.target);
  const rb = $("#retryBtn");
  if (rb) rb.onclick = () => armOrFire(rb, async () => {
    const nid = (await api(`/runs/${runId}/retry`, { method: "POST" })).run_id;
    toast(`resubmitted as ${nid}`);
    location.hash = `#/runs/${nid}`;
  });
  const kb = $("#cancelBtn");
  if (kb) kb.onclick = () => armOrFire(kb, async () => {
    await api(`/runs/${runId}`, { method: "DELETE" });
    toast("cancellation requested");
  });
  const xb = $("#exportBtn");
  if (xb) xb.onclick = () => downloadExport(runId);
  view.querySelectorAll("[data-tab]").forEach((b) => (b.onclick = () => { state.tab = b.dataset.tab; renderTab(r); }));
  renderTab(r);
  if (follow) followRun(runId);
}

function armOrFire(btn, fn) {
  if (!btn.dataset.armed) {
    btn.dataset.armed = "1";
    const orig = btn.textContent;
    btn.textContent = btn.textContent.replace(/\?$/, "") + "?";
    btn.classList.add("armed");
    setTimeout(() => { delete btn.dataset.armed; btn.classList.remove("armed"); btn.textContent = orig; }, 3500);
    return;
  }
  delete btn.dataset.armed;
  fn().catch((e) => toast(e.message, true));
}

function renderTab(r) {
  document.querySelectorAll("[data-tab]").forEach((b) => b.classList.toggle("on", b.dataset.tab === state.tab));
  const box = $("#tabBody");
  const runId = r.run_id;
  if (state.tab === "overview") {
    const t = r.test_report, v = r.review;
    box.innerHTML = `<div class="card"><h2>Steps</h2><div id="stepsBox"></div></div>
      <div class="card"><h2>Plan</h2><p>${esc((r.plan && r.plan.summary) || "—")}</p>
      ${(r.plan?.steps || []).map((s) => `<div>• ${esc(s)}</div>`).join("")}</div>
      <div class="card"><h2>Test ${t ? `<span class="pill ${t.passed ? "DONE" : "FAILED"}">${t.passed ? "passed" : "failed"}</span>` : ""}</h2>
        <p class="mono muted">${esc((t && (t.command || t.error)) || "—")}</p>${t?.output_tail ? `<pre class="log">${esc(t.output_tail.slice(-2000))}</pre>` : ""}</div>
      <div class="card"><h2>Review ${v ? `<span class="pill ${v.approved ? "DONE" : "FAILED"}">${v.approved ? "approved" : "rejected"}</span>` : ""}</h2>
        <p>${esc((v && (v.comments || (v.requested_changes || []).join("; "))) || "—")}</p></div>
      ${(r.warnings || []).length ? `<div class="card"><h2>Warnings</h2>${r.warnings.map((w) => `<p>⚠ ${esc(w)}</p>`).join("")}</div>` : ""}`;
    paintSteps(runId);
  } else if (state.tab === "events") {
    const kinds = [...new Set((state.events[runId] || []).map((e) => e.kind))];
    box.innerHTML = `<p class="row"><label class="muted">kind <select id="kindF">
        <option value="ALL">all</option>${kinds.map((k) => `<option${state.kindFilter === k ? " selected" : ""}>${esc(k)}</option>`).join("")}</select></label>
      <label class="muted"><input type="checkbox" id="autoS" ${state.autoscroll ? "checked" : ""}> autoscroll</label></p>
      <pre class="log" id="events" aria-live="polite"></pre>`;
    $("#kindF").onchange = (e) => { state.kindFilter = e.target.value; paintEvents(runId); };
    $("#autoS").onchange = (e) => { state.autoscroll = e.target.checked; };
    paintEvents(runId);
  } else if (state.tab === "diff") {
    const cached = state.diffs[runId];
    box.innerHTML = cached ? diffHtml(cached) : `<p><button id="loadDiff">Show diff</button></p><div id="diffBox"></div>`;
    const b = $("#loadDiff");
    if (b) b.onclick = async () => {
      try {
        state.diffs[runId] = await api(`/runs/${runId}/diff`);
        renderTab(r);
      } catch (e) { toast(e.message, true); }
    };
    box.querySelectorAll("[data-copy]").forEach((x) => (x.onclick = () => copyText(x.dataset.copy, x)));
  }
}

function diffHtml(d) {
  const stat = d.files.map((f) => `${f.path} +${f.additions}/-${f.deletions}`).join("\n");
  return `<p><b>${d.files.length} files</b> vs <span class="mono">${esc(d.base.slice(0, 12))}</span>
    ${d.truncated ? " <b>(truncated)</b>" : ""} <button data-copy="${esc(d.diff)}">copy patch</button></p>
    <pre class="log">${esc(stat)}</pre><pre class="log">${esc(d.diff)}</pre>`;
}

function paintSteps(runId) {
  const box = $("#stepsBox");
  if (!box) return;
  const steps = (state.events[runId] || []).filter((e) => e.kind === "step");
  if (!steps.length) { box.innerHTML = `<span class="muted">step events stream in as the run progresses…</span>`; return; }
  box.innerHTML = steps.map((e) => {
    const d = typeof e.data === "object" ? e.data : {};
    const ok = d.ok === false ? "bad" : "ok";
    const meta = [d.step_kind || d.step || "", d.model || "unknown", d.duration_ms != null ? `${d.duration_ms}ms` : ""].filter(Boolean).join(" · ");
    return `<span class="pill ${ok}" title="${esc(d.step || "")}">${esc(meta)}</span>`;
  }).join(" ");
}

async function downloadExport(runId) {
  toast("collecting events…");
  try {
    const run = await api(`/runs/${runId}`);
    const resp = await fetch(`/runs/${runId}/events`);
    if (!resp.ok || !resp.body) throw new Error("events unavailable");
    const reader = resp.body.getReader();
    const dec = new TextDecoder();
    let buf = "", evs = [], cur = {};
    for (;;) {
      const { done, value } = await reader.read();
      buf += dec.decode(value || new Uint8Array(), { stream: !done });
      let idx;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2);
        let evKind = "", data = "";
        for (const line of chunk.split("\n")) {
          if (line.startsWith("event: ")) evKind = line.slice(7).trim();
          else if (line.startsWith("data: ")) data += line.slice(6);
        }
        if (evKind === "done") break;
        if (evKind) { try { data = JSON.parse(data); } catch { /* raw */ } cur = { kind: evKind, data }; evs.push(cur); }
      }
      if (done) break;
    }
    try { await reader.cancel(); } catch { /* already closed */ }
    const blob = new Blob([JSON.stringify({ run, events: evs }, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `dev-swarm-${runId}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  } catch (e) { toast(`export failed: ${e.message}`, true); }
}

function paintEvents(runId) {
  const box = $("#events");
  if (!box) return;
  const evs = (state.events[runId] || []).filter((e) => state.kindFilter === "ALL" || e.kind === state.kindFilter).slice(-500);
  box.textContent = evs.map((e) => `[${e.kind}] ${typeof e.data === "string" ? e.data : JSON.stringify(e.data)}`).join("\n");
  if (state.autoscroll) box.scrollTop = box.scrollHeight;
}

/* ---------- live follow ---------- */
function stopFollow() {
  if (state.source) { state.source.close(); state.source = null; }
  clearInterval(state.poller);
}
function followRun(runId) {
  stopFollow();
  if (!state.events[runId]) state.events[runId] = [];
  try {
    const es = new EventSource(`/runs/${runId}/events`);
    state.source = es;
    const push = (kind, data) => {
      try { data = JSON.parse(data); } catch { /* keep raw */ }
      state.events[runId].push({ kind, data });
      if (state.runId !== runId) return;
      if (state.tab === "events") paintEvents(runId);
      if (state.tab === "overview") paintSteps(runId);
    };
    KINDS.forEach((k) => es.addEventListener(k, (e) => push(k, e.data)));
    es.addEventListener("done", () => { stopFollow(); route(); });
    es.onerror = () => { if (es.readyState === 2) { stopFollow(); state.poller = setInterval(route, 4000); } };
  } catch {
    state.poller = setInterval(() => { if (document.hidden) return; route(); }, 4000);
  }
  state.poller = state.poller || setInterval(() => { if (!document.hidden && state.runId === runId) showRun(runId, false); }, 5000);
}

/* ---------- submit modal ---------- */
const modal = $("#submitModal");
$("#newRunBtn").onclick = () => { $("#submitErr").textContent = ""; modal.showModal(); $("#fTask").focus(); };
$("#cancelSubmit").onclick = () => modal.close();
$("#submitForm").onsubmit = async (e) => {
  e.preventDefault();
  const err = $("#submitErr");
  err.textContent = "";
  const body = {
    task: $("#fTask").value, workspace_dir: $("#fDir").value,
    model: $("#fModel").value || null,
    max_iterations: parseInt($("#fIters").value || "3", 10),
    allow_push: $("#fPush").checked,
  };
  try {
    const { run_id } = await api("/runs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    modal.close();
    location.hash = `#/runs/${run_id}`;
  } catch (ex) { err.textContent = ex.message; }
};

/* ---------- ticks ---------- */
setInterval(() => { if (state.runId || !document.hidden) { /* times refresh on next render */ } }, 30000);

route();
