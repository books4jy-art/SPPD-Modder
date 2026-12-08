"use strict";
// Integration diagnostics page: what the connected server offers, where changes go, the status
// of every change plugins made, and (only for the SPPD Modder mock environment) its controls.

const SECRET = document.querySelector('meta[name="canvas-secret"]').content;
const $ = id => document.getElementById(id);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const short = v => { const t = typeof v === "string" ? v : JSON.stringify(v); return t && t.length > 140 ? t.slice(0, 140) + "…" : (t ?? ""); };

async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (method === "POST") {
    opts.headers["Content-Type"] = "application/json";
    opts.headers["X-Canvas-Secret"] = SECRET;
    opts.body = JSON.stringify(body || {});
  }
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}

let diag = null;
let mock = null;
let mockError = "";
let lastToken = "";

function act(fn) {
  return async ev => {
    ev.preventDefault();
    try { await fn(ev); } catch (e) { alert(e.message); }
    await load();
  };
}

// --- sections -----------------------------------------------------------------------------

function renderBanner() {
  const b = $("banner");
  const w = diag.where_changes_go;
  b.className = "banner " + (diag.mock ? "mock" : w.simulated ? "sim" : "real");
  if (!diag.connected) b.textContent = "Not connected: " + (diag.connection_error || "no connection") + ". Nothing below comes from a server.";
  else if (diag.mock) b.textContent = "MOCK ENVIRONMENT: fictional accounts on this computer. Not a game server, not Phone Destroyer data.";
  else if (w.kind === "sandbox") b.textContent = "Local sandbox: every change here is simulated. No server, no game.";
  else if (w.simulated) b.textContent = "Changes are simulated on this server: " + w.text;
  else b.textContent = "Connected to a real server. " + w.text;
  $("conn-summary").textContent = diag.description || "not connected";
}

function renderWhere() {
  const a = diag.access || {};
  const limits = a.limits ? Object.entries(a.limits).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ") : "";
  $("where").innerHTML = `<h2>Where changes go</h2>
    <p>${esc(diag.where_changes_go.text)}</p>
    <table>
      <tr><th>Connection</th><td>${esc(diag.connection_type)} — ${esc(diag.description)}</td></tr>
      <tr><th>Server</th><td>${esc(diag.server.name || "–")} ${esc(diag.server.version || "")} (${esc(diag.server.environment || "?")})</td></tr>
      <tr><th>Game version (server says)</th><td>${esc(diag.server.game_version || "not reported")}</td></tr>
      <tr><th>Token</th><td>${esc(a.role || "unknown")} ${esc(a.name || "")}</td></tr>
      ${a.players ? `<tr><th>Players allowed</th><td>${esc(a.players.join(", ") || "none")}</td></tr>` : ""}
      ${limits ? `<tr><th>Limits</th><td><code>${esc(limits)}</code></td></tr>` : ""}
    </table>`;
}

function renderBridge() {
  const b = diag.bridge;
  if (!b.data_source) {
    $("bridge").innerHTML = `<h2>Data source</h2><p class="muted">The server did not report a data source
      (no <code>data_source</code> in server.info). Canvas cannot tell whether changes reach game data.</p>`;
    return;
  }
  const fields = b.bridge_fields ? Object.entries(b.bridge_fields).map(([k, v]) =>
    `<tr><th>${esc(k)}</th><td>${esc(Array.isArray(v) ? v.join(", ") || "none" : v)}</td></tr>`).join("") : "";
  $("bridge").innerHTML = `<h2>Data source</h2>
    <table>
      <tr><th>Source</th><td>${esc(b.data_source)}</td></tr>
      ${b.bridge_mode ? `<tr><th>Bridge mode</th><td>${esc(b.bridge_mode)}</td></tr>` : ""}
      ${b.bridge_backend ? `<tr><th>Backend</th><td>${esc(b.bridge_backend)}</td></tr>` : ""}
      ${fields}
    </table>
    ${b.data_source === "standalone" ? `<p class="no">Standalone: the game does not read these values.</p>` : ""}`;
}

function visibilityFor(journalIds) {
  if (!mock || !journalIds || !journalIds.length) return "";
  const entry = mock.journal.find(j => journalIds.includes(j.id) && j.phase === "applied");
  if (!entry) return "";
  const parts = entry.client.map(c => `<div class="vis-${esc(c.state)}">client (simulated): ${esc(c.text)}</div>`);
  if (entry.rolled_back) parts.push(`<div class="muted">rolled back</div>`);
  return parts.join("");
}

function renderChanges() {
  const s = diag.sync;
  const counts = diag.statuses.map(k => `<span class="st ${k}">${k} ${s[k] || 0}</span>`).join(" ");
  const rows = diag.changes.map(c => {
    const canRollBack = diag.mock && c.journal && c.journal.length && !c.rolled_back &&
      ["confirmed", "pending", "changed", "mismatch"].includes(c.status);
    return `<tr>
      <td>${esc(c.time)}</td><td>${esc(c.plugin)}</td><td><code>${esc(c.op)}</code></td><td>${esc(c.player_id)}</td>
      <td><code>${esc(short(c.params))}</code></td>
      <td><span class="st ${esc(c.status)}">${esc(c.status)}</span>${c.rolled_back ? ' <span class="muted">rolled back</span>' : ""}</td>
      <td>${esc(c.detail)}${c.observed !== undefined && c.observed !== null ? `<div class="muted">read back: <code>${esc(short(c.observed))}</code></div>` : ""}
          ${visibilityFor(c.journal)}</td>
      <td>${c.journal && c.journal.length ? `<code>${esc(c.journal.join(", "))}</code>` : "–"}</td>
      <td><button data-recheck="${c.id}">Recheck</button>
          ${canRollBack ? `<button data-rollback="${esc(c.journal[0])}">Roll back</button>` : ""}</td></tr>`;
  }).join("");
  $("changes").innerHTML = `<h2>Changes made by plugins</h2>
    <p>${counts}</p>
    <p class="muted"><b>simulated</b>: nothing reached game data (sandbox, dry run or standalone file).
      <b>pending</b>: accepted, not read back. <b>confirmed</b>: the server's data source returned the new value.
      <b>changed</b>: a recheck found another value. Confirmed means stored, not shown by a game client.</p>
    <div class="row"><button id="btn-recheck-all">Recheck all</button><button id="btn-clear">Clear list</button></div>
    ${rows ? `<table><tr><th>Time</th><th>Plugin</th><th>Operation</th><th>Player</th><th>Parameters</th><th>Status</th><th>Detail</th><th>Journal</th><th></th></tr>${rows}</table>`
      : `<p class="muted">No changes yet. Use Card Lab, Test Resources or Energy Lab; their changes appear here.</p>`}`;
  $("btn-recheck-all").onclick = act(() => api("POST", "/api/integration/recheck", {}));
  $("btn-clear").onclick = act(() => api("POST", "/api/integration/clear", {}));
  document.querySelectorAll("[data-recheck]").forEach(b => b.onclick = act(() =>
    api("POST", "/api/integration/recheck", { id: Number(b.dataset.recheck) })));
  document.querySelectorAll("[data-rollback]").forEach(b => b.onclick = act(async () => {
    try { await api("POST", "/api/integration/mock/rollback", { change_id: b.dataset.rollback }); }
    catch (e) {
      if (!/changed since/.test(e.message) || !confirm(e.message + "\n\nOverwrite anyway?")) throw e;
      await api("POST", "/api/integration/mock/rollback", { change_id: b.dataset.rollback, force: true });
    }
  }));
}

function renderOps() {
  const rows = diag.operations.map(o => `<tr>
    <td><code>${esc(o.op)}</code></td><td>${esc(o.what)}</td>
    <td class="${o.available ? "yes" : "no"}">${o.available ? "available" : "unavailable"}</td>
    <td>${esc(o.used_by.map(u => `${u.plugin} (${u.need})`).join(", ") || "–")}</td>
    <td class="muted">${esc(o.reason)}</td></tr>`).join("");
  const missing = diag.unavailable.length
    ? `<p class="no">${diag.unavailable.length} operation(s) plugins could use are unavailable. Canvas does not replace them with local values: the plugins hide or refuse those features.</p>` : "";
  $("ops").innerHTML = `<h2>Operations</h2>${missing}
    <table><tr><th>Operation</th><th>Purpose</th><th>On this connection</th><th>Used by</th><th>Why not</th></tr>${rows}</table>`;
}

function renderPlugins() {
  const rows = diag.plugins.map(p => `<tr><td>${esc(p.name)}</td><td>${esc(p.state)}</td>
    <td class="${p.missing_required.length ? "no" : ""}">${esc(p.missing_required.join(", ") || "none")}</td>
    <td class="muted">${esc(p.missing_optional.join(", ") || "none")}</td></tr>`).join("");
  $("plugins").innerHTML = `<h2>Plugins and missing server capabilities</h2>
    <table><tr><th>Plugin</th><th>State</th><th>Missing (required: plugin cannot run)</th><th>Missing (optional: feature hidden)</th></tr>${rows}</table>`;
}

// --- game host -------------------------------------------------------------------------------

let host = null;

function renderHost() {
  const box = $("host");
  if (!host) { box.innerHTML = "<h2>Game host</h2><p class='muted'>Not available.</p>"; return; }
  const c = host.compatibility, s = host.session;
  const caps = c.capabilities.map(x => `<tr><td><code>${esc(x.name)}</code></td><td>${esc(x.description)}</td>
      <td class="${x.supported ? "yes" : "no"}">${x.supported ? (x.available ? "available" : "supported, not now") : "unavailable"}</td>
      <td><span class="ev ${esc(x.evidence)}">${esc(x.evidence.replace("_", " "))}</span></td><td>${esc(x.via)}</td>
      <td class="muted">${esc(x.reason)}</td></tr>`).join("");
  const perms = host.plugins.map(p => `<tr><td>${esc(p.name)}</td><td>${esc(p.state)}</td><td>${p.permissions.map(q =>
      q.level === "sensitive"
        ? `<label class="inline"><input type="checkbox" data-grant="${esc(p.id)}" data-perm="${esc(q.permission)}" ${q.granted ? "checked" : ""}> ${esc(q.permission)}</label>`
        : `<span class="muted">${esc(q.permission)} (automatic)</span>`).join(" · ")}</td></tr>`).join("");
  const history = (s.history || []).slice(0, 6).map(h => `<div><code>${esc(h.time)}</code> ${esc(h.event)}</div>`).join("");
  box.innerHTML = `<h2>Game host</h2>
    <form id="host-select" class="row"><label>Game adapter <select name="adapter">${host.adapters.map(a =>
      `<option value="${esc(a.id)}" ${a.id === c.adapter ? "selected" : ""}>${esc(a.name)}</option>`).join("")}</select></label>
      <button>Use</button><span class="muted">platform: ${esc(c.platform)}</span></form>
    <p><b>${esc(c.name)}</b> (${esc(c.package)}): ${c.installed_version ? "installed " + esc(c.installed_version) : "not installed here"}.
      <span class="${c.version_supported ? "yes" : "no"}">${esc(c.text)}</span></p>
    <p class="muted">Integration: ${c.integration ? `<b>${esc(c.integration.name)}</b> — ${esc(c.integration.description)}` : "none (the game offers no interface)"}</p>
    <div class="row">Session: <b>${esc(s.state)}</b>${s.game ? ` — ${esc(s.game.game_name)} ${esc(s.game.game_version)} (${esc(s.game.protocol)})` : ""}
      ${["launch", "attach", "disconnect", "restart", "close"].map(a => `<button data-host="${a}">${a}</button>`).join("")}</div>
    ${history}
    <table><tr><th>Capability</th><th>Purpose</th><th>Status</th><th>Evidence</th><th>Via</th><th>Why</th></tr>${caps}</table>
    <h3>Plugin permissions</h3>
    ${perms ? `<table><tr><th>Plugin</th><th>State</th><th>Permissions (sensitive ones need your tick)</th></tr>${perms}</table>` : '<p class="muted">No plugin uses the host API.</p>'}`;
  $("host-select").onsubmit = act(ev => api("POST", "/api/gamehost/select", { adapter: ev.target.adapter.value }));
  document.querySelectorAll("[data-host]").forEach(b => b.onclick = act(() => api("POST", "/api/gamehost/" + b.dataset.host, {})));
  document.querySelectorAll("[data-grant]").forEach(i => i.onchange = act(() =>
    api("POST", "/api/gamehost/grant", { plugin: i.dataset.grant, permission: i.dataset.perm, granted: i.checked })));
}

// --- mock environment controls --------------------------------------------------------------

function wallet(rec) {
  if (!rec) return "–";
  const w = rec.wallet || {}, e = rec.energyState || {};
  return `coins ${w.coins}, cash ${w.cash}, tickets ${w.tickets}; energy ${e.current}/${e.max} (${e.regenSeconds}s)`;
}

function renderMock() {
  const box = $("mock");
  box.hidden = !diag.mock;
  if (!diag.mock) return;
  const tokenRow = `<form id="mock-token" class="row"><label>Mock control token
      <input name="token" type="password" autocomplete="off" placeholder="mock_… (printed by the mock server)"></label>
      <button>Use</button><span class="muted">${mock ? "controls connected" : esc(mockError)}</span></form>`;
  if (!mock) { box.innerHTML = `<h2>Mock environment controls</h2>${tokenRow}`; bindToken(); return; }
  const behaviours = mock.behaviours.map(b => `<option value="${esc(b.id)}">${esc(b.id)}: ${esc(b.text)}</option>`).join("");
  const accounts = mock.accounts.map(a => `<tr>
      <td><b>${esc(a.player_id)}</b>${a.in_bridge ? "" : ' <span class="no">(not in bridge players)</span>'}</td>
      <td><select data-behaviour="${esc(a.player_id)}" ${a.online ? "disabled" : ""}>${behaviours.replace(`value="${esc(a.behaviour)}"`, `value="${esc(a.behaviour)}" selected`)}</select></td>
      <td>${a.online ? '<span class="yes">logged in</span>' : "offline"}${a.client && a.client.dirty ? ' <span class="no">unsaved cache</span>' : ""}</td>
      <td><code>${esc(wallet(a.storage))}</code></td>
      <td><code>${esc(a.client ? wallet(a.client.view) : "–")}</code></td>
      <td>${a.online
        ? `<button data-client="logout" data-p="${esc(a.player_id)}">Log out</button>
           <button data-client="request" data-p="${esc(a.player_id)}">Client request</button>
           <button data-client="spend_coins" data-p="${esc(a.player_id)}">Spend 100 coins</button>`
        : `<button data-client="login" data-p="${esc(a.player_id)}">Log in</button>`}</td></tr>`).join("");
  const testers = mock.testers.map(t => `<tr><td>${esc(t.name)}</td><td>${esc(t.players.join(", "))}</td><td>${esc(t.allow.join(", "))}</td>
      <td>${t.enabled ? "enabled" : '<span class="no">disabled</span>'}</td><td>${esc(t.expires || "never")}</td>
      <td>${["disable", "enable", "expire", "new_token", "remove"].map(x => `<button data-tester="${x}" data-name="${esc(t.name)}">${x.replace("_", " ")}</button>`).join(" ")}</td></tr>`).join("");
  const journal = mock.journal.slice(0, 15).map(j => `<tr><td>${esc(j.time)}</td><td><code>${esc(j.id)}</code></td><td>${esc(j.phase)}${j.rolled_back ? " (rolled back)" : ""}</td>
      <td>${esc(j.player_id)}</td><td><code>${esc(j.op)}</code></td>
      <td><code>${esc(j.changes.map(c => `${c.path}: ${short(c.before)} → ${short(c.after)}`).join("; "))}</code>${j.error ? `<div class="no">${esc(j.error)}</div>` : ""}</td>
      <td>${j.client.map(c => `<div class="vis-${esc(c.state)}">${esc(c.text)}</div>`).join("")}</td></tr>`).join("");
  const events = mock.events.slice(0, 12).map(e => `<div><code>${esc(e.time.slice(11, 19))}</code> ${esc(e.player_id)}: ${esc(e.what)}</div>`).join("");
  box.innerHTML = `<h2>Mock environment controls</h2>
    <p><b>${esc(mock.notice)}</b><br><span class="muted">${esc(mock.disclaimer)}</span></p>
    ${tokenRow}
    <h3>Bridge</h3>
    <form id="mock-bridge" class="row">
      <label>Mode <select name="mode">${["read_only", "dry_run", "write"].map(m => `<option ${m === mock.bridge.mode ? "selected" : ""}>${m}</option>`).join("")}</select></label>
      <label class="inline"><input type="checkbox" name="allow_online_writes" ${mock.bridge.allow_online_writes ? "checked" : ""}> allow writes while a player is logged in</label>
      <button>Apply</button><button type="button" id="mock-reset">Reset mock to start</button>
    </form>
    <h3>Accounts: storage and simulated client</h3>
    <table><tr><th>Account</th><th>Client behaviour (simulation)</th><th>Session</th><th>Storage</th><th>Client shows</th><th></th></tr>${accounts}</table>
    <h3>Tester tokens (mock)</h3>
    <form id="mock-add-tester" class="row">
      <input name="name" placeholder="name" required size="10">
      <input name="players" placeholder="players, e.g. mock-alice" required size="18">
      <input name="allow" placeholder="groups: resources,cards,energy,decks,profile" size="30">
      <input name="max_resource_amount" type="number" min="0" placeholder="max amount" style="width:8em">
      <input name="expires" placeholder="YYYY-MM-DD" size="10">
      <button>Create token</button>
    </form>
    ${lastToken ? `<p>New token (shown once): <code>${esc(lastToken)}</code> <button id="use-token">Connect Canvas with it</button></p>` : ""}
    ${testers ? `<table><tr><th>Name</th><th>Players</th><th>Allowed</th><th>State</th><th>Expires</th><th></th></tr>${testers}</table>` : '<p class="muted">No tester tokens. Canvas is using the mock admin token.</p>'}
    <h3>Server journal</h3>
    ${journal ? `<table><tr><th>Time</th><th>Id</th><th>Phase</th><th>Player</th><th>Operation</th><th>Change</th><th>Simulated client</th></tr>${journal}</table>` : '<p class="muted">Empty.</p>'}
    <h3>Recent mock events</h3>${events || '<p class="muted">None.</p>'}`;
  bindToken();
  $("mock-bridge").onsubmit = act(ev => {
    const f = ev.target;
    return api("POST", "/api/integration/mock/bridge", { mode: f.mode.value, allow_online_writes: f.allow_online_writes.checked });
  });
  $("mock-reset").onclick = act(() => { lastToken = ""; return api("POST", "/api/integration/mock/reset", {}); });
  document.querySelectorAll("[data-client]").forEach(b => b.onclick = act(() =>
    api("POST", "/api/integration/mock/client", { player_id: b.dataset.p, action: b.dataset.client, amount: 100 })));
  document.querySelectorAll("[data-behaviour]").forEach(s => s.onchange = act(() =>
    api("POST", "/api/integration/mock/client", { player_id: s.dataset.behaviour, action: "set_behaviour", behaviour: s.value })));
  document.querySelectorAll("[data-tester]").forEach(b => b.onclick = act(async () => {
    const r = await api("POST", "/api/integration/mock/testers", { action: b.dataset.tester, name: b.dataset.name });
    if (r.result.token) lastToken = r.result.token;
  }));
  $("mock-add-tester").onsubmit = act(async ev => {
    const f = ev.target;
    const body = { action: "add", name: f.name.value.trim(), players: f.players.value.split(",").map(x => x.trim()).filter(Boolean) };
    if (f.allow.value.trim()) body.allow = f.allow.value.split(",").map(x => x.trim()).filter(Boolean);
    if (f.max_resource_amount.value) body.limits = { max_resource_amount: Number(f.max_resource_amount.value) };
    if (f.expires.value.trim()) body.expires = f.expires.value.trim();
    lastToken = (await api("POST", "/api/integration/mock/testers", body)).result.token;
  });
  if ($("use-token")) $("use-token").onclick = act(() => api("POST", "/api/integration/mock/use_token", { token: lastToken }));
}

function bindToken() {
  $("mock-token").onsubmit = act(ev => api("POST", "/api/integration/mock/token", { token: ev.target.token.value.trim() }));
}

async function load() {
  try {
    diag = await api("GET", "/api/integration");
  } catch (e) {
    $("banner").textContent = "Canvas is not answering: " + e.message;
    return;
  }
  try { host = await api("GET", "/api/gamehost"); } catch (e) { host = null; }
  mock = null;
  mockError = "";
  if (diag.mock || (!diag.connected && diag.connection_type === "http_admin")) {
    try { mock = (await api("GET", "/api/integration/mock/state")).mock; }
    catch (e) { mockError = e.message; }
  }
  if (!diag.connected && mock) diag.mock = true;  // token revoked: keep the mock controls usable
  renderHost(); renderBanner(); renderWhere(); renderBridge(); renderChanges(); renderOps(); renderPlugins(); renderMock();
}

$("btn-refresh").onclick = load;
load();
setInterval(() => { if (!document.querySelector("input:focus, select:focus")) load(); }, 4000);
