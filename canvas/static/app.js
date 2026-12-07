// Phone Destroyer Canvas web interface. Plain JavaScript, no build step.
"use strict";

const SECRET = document.querySelector('meta[name="canvas-secret"]').content;
let state = null;
let selected = localStorage.getItem("canvas.selected") || null;

// Deep links for any host (browser, Android app, overlay, a future in-game host):
//   #plugin=<id>  opens that plugin's page     #compact=1  layout for small windows
function readHash() {
  const params = new URLSearchParams(location.hash.slice(1));
  if (params.get("plugin")) selected = params.get("plugin");
  document.body.classList.toggle("compact", params.get("compact") === "1");
  // A small host window opened on one plugin shows only that plugin.
  document.body.classList.toggle("one-plugin", params.get("compact") === "1" && !!params.get("plugin"));
}
readHash();
window.addEventListener("hashchange", () => { readHash(); refresh(); });

// ---------- helpers ----------
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v === true) node.setAttribute(k, "");
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (method === "POST") {
    opts.headers["Content-Type"] = "application/json";
    opts.headers["X-Canvas-Secret"] = SECRET;
    opts.body = JSON.stringify(body || {});
  }
  let res;
  try { res = await fetch(path, opts); }
  catch (e) { throw new Error("Canvas is not running (start it again with python canvas.py)"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}

function toast(text, ms = 3500) {
  let t = document.getElementById("toast");
  if (!t) { t = el("div", { id: "toast", role: "status" }); document.body.append(t); }
  t.textContent = text; t.hidden = false;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => (t.hidden = true), ms);
}

// ---------- loading ----------
async function refresh() {
  try { state = await api("GET", "/api/state"); }
  catch (e) { document.getElementById("conn-summary").textContent = e.message; return; }
  renderHeader(); renderList(); await renderDetail(); await renderErrors();
}

// Optional server.info fields from the SPPDPS extension: where the server keeps what plugins change.
function dataSourceNote(server) {
  if (server.data_source === "standalone") return " · server data: standalone file (the game does not see changes)";
  if (server.data_source === "bridge") return ` · server data: real player records (bridge, ${String(server.bridge_mode || "").replace("_", " ")})`;
  return "";
}

function renderHeader() {
  const c = state.connection;
  const box = document.getElementById("conn-summary");
  box.replaceChildren(
    el("span", { class: "dot " + (c.ok ? "ok" : "bad") }),
    c.ok ? `Connected: ${c.description}` : `Not connected${c.error ? " — " + c.error : ""}`,
    c.settings.player_id ? ` · player ${c.settings.player_id}` : "",
    c.ok && c.access && c.access.role === "tester"
      ? ` · tester token "${c.access.name}" (${(c.access.players || []).join(", ") || "no players"})` : "",
    c.ok && c.access && c.access.role === "admin" ? " · admin token" : "",
    c.ok ? dataSourceNote(c.server || {}) : ""
  );
  document.getElementById("game-summary").textContent =
    `Game ${c.game.version || "?"}${c.game.files_dir ? " · files set" : ""}`;
  document.getElementById("version").textContent =
    `Canvas ${state.framework.version} · plugin API ${state.framework.plugin_api_version} · admin API ${state.framework.admin_api_version}`;
  document.getElementById("error-count").textContent = state.error_count;
}

const STATE_LABEL = { enabled: "on", disabled: "off", incompatible: "incompatible", error: "error", invalid: "invalid" };

function renderList() {
  const nav = document.getElementById("plugin-list");
  if (!state.plugins.length) {
    nav.replaceChildren(el("p", { class: "muted", style: "padding:14px" }, "No plugins found in the plugins folder."));
    return;
  }
  if (!state.plugins.some(p => p.id === selected)) selected = state.plugins[0].id;
  nav.replaceChildren(...state.plugins.map(p => {
    const toggle = el("input", {
      type: "checkbox", checked: p.state === "enabled",
      disabled: p.state === "invalid" || p.state === "incompatible",
      "aria-label": `Switch ${p.name} on or off`,
      onclick: ev => ev.stopPropagation(),
      onchange: ev => setEnabled(p.id, ev.target.checked),
    });
    return el("div", {
      class: "plugin-item" + (p.id === selected ? " selected" : ""),
      onclick: () => { selected = p.id; localStorage.setItem("canvas.selected", p.id); renderList(); renderDetail(); },
    },
      // The click must not reach the row: the row re-draws the list, which would detach
      // the checkbox before the browser toggles it.
      el("label", { class: "switch", onclick: ev => ev.stopPropagation() }, toggle, el("span")),
      el("span", { class: "name" }, p.name),
      el("span", { class: "badge " + p.state }, STATE_LABEL[p.state] || p.state));
  }));
}

async function setEnabled(id, on) {
  try { await api("POST", `/api/plugins/${encodeURIComponent(id)}/${on ? "enable" : "disable"}`); }
  catch (e) { toast(e.message, 6000); }
  await refresh();
}

// ---------- plugin page ----------
async function renderDetail() {
  const box = document.getElementById("detail");
  const p = state.plugins.find(x => x.id === selected);
  if (!p) { box.replaceChildren(el("p", { class: "muted" }, "Choose a plugin on the left.")); return; }
  const caps = state.connection.capabilities;
  const capList = (list) => list.length
    ? list.map(op => el("code", { class: caps.includes(op) ? "" : "missing", title: caps.includes(op) ? "provided by the server" : "not provided by the server" }, op))
    : [el("span", { class: "muted" }, "none")];

  const parts = [
    el("h2", {}, p.name, " ", el("span", { class: "muted" }, "v" + p.version)),
    p.author ? el("p", { class: "muted" }, "by " + p.author) : null,
    el("p", {}, p.description),
  ];
  if (p.problems.length) parts.push(el("div", { class: "notice " + (p.state === "incompatible" ? "warning" : "error") },
    el("strong", {}, p.state === "incompatible" ? "Not compatible: " : "Cannot load: "), p.problems.join("; ")));
  if (p.last_error) parts.push(el("div", { class: "notice error" }, el("strong", {}, "Last error: "), p.last_error));
  if (p.wanted && p.state === "incompatible") parts.push(el("div", { class: "notice" }, "This plugin is set to switch on automatically once it becomes compatible."));

  parts.push(el("div", { class: "card caps" },
    el("h3", {}, "Server operations"),
    el("div", {}, "Requires: ", ...capList(p.requires_capabilities)),
    el("div", {}, "Optional: ", ...capList(p.optional_capabilities)),
    p.game_versions.length ? el("div", {}, "Game versions: ", ...p.game_versions.map(v => el("code", {}, v))) : null));

  if (p.settings_schema.length) parts.push(settingsCard(p));
  parts.push(el("div", { class: "row", style: "justify-content:flex-start" },
    el("button", { onclick: () => reload(p.id), title: "Re-read the plugin's files after editing them" }, "Reload plugin")));

  const pageBox = el("div");
  parts.push(pageBox);
  box.replaceChildren(...parts);

  if (p.state === "enabled") {
    try {
      const page = await api("GET", `/api/plugins/${encodeURIComponent(p.id)}/page`);
      pageBox.replaceChildren(...renderBlocks(page.panel), ...page.actions.map(a => actionCard(p, a)));
    } catch (e) { pageBox.replaceChildren(el("div", { class: "notice error" }, e.message)); }
  } else if (p.state === "disabled") {
    pageBox.replaceChildren(el("p", { class: "muted" }, "Switch the plugin on to use it. "),
      el("button", { onclick: () => setEnabled(p.id, true) }, "Switch on"));
  }
}

async function reload(id) {
  try { await api("POST", `/api/plugins/${encodeURIComponent(id)}/reload`); toast("Plugin reloaded"); }
  catch (e) { toast(e.message, 6000); }
  await refresh();
}

function fieldInput(f, value) {
  const name = f.key;
  if (f.type === "bool") return el("input", { type: "checkbox", name, checked: !!value });
  if (f.type === "choice") return el("select", { name }, ...f.choices.map(c => el("option", { value: c, selected: c === value }, c)));
  if (f.type === "int" || f.type === "float") return el("input", { type: "number", name, value, min: f.min, max: f.max, step: f.type === "int" ? 1 : "any" });
  return el("input", { type: "text", name, value: value ?? "", maxlength: f.max_length });
}

function fieldRow(f, value) {
  const input = fieldInput(f, value);
  if (f.type === "bool") return el("label", { class: "inline" }, input, f.label || f.key, f.help ? el("span", { class: "help" }, " — " + f.help) : null);
  return el("label", {}, el("span", {}, f.label || f.key), input, f.help ? el("div", { class: "help" }, f.help) : null);
}

function readForm(form, fields) {
  const out = {};
  for (const f of fields) {
    const input = form.elements[f.key];
    if (f.type === "bool") out[f.key] = input.checked;
    else if (f.type === "int") out[f.key] = input.value === "" ? 0 : Number(input.value);
    else if (f.type === "float") out[f.key] = input.value === "" ? 0 : Number(input.value);
    else out[f.key] = input.value;
  }
  return out;
}

function settingsCard(p) {
  const form = el("form", { class: "fields" }, ...p.settings_schema.map(f => fieldRow(f, p.settings[f.key])));
  form.append(el("div", { class: "row", style: "justify-content:flex-start" }, el("button", { class: "primary" }, "Save settings")));
  form.addEventListener("submit", async ev => {
    ev.preventDefault();
    try {
      await api("POST", `/api/plugins/${encodeURIComponent(p.id)}/settings`, { values: readForm(form, p.settings_schema) });
      toast("Settings saved");
      await refresh();
    } catch (e) { toast(e.message, 6000); }
  });
  return el("div", { class: "card" }, el("h3", {}, "Settings"), form);
}

function actionCard(p, a) {
  const params = a.params || [];
  const result = el("div");
  const form = el("form", { class: "fields" }, ...params.map(f => fieldRow(f, f.default)));
  form.append(el("div", { class: "row", style: "justify-content:flex-start" }, el("button", { class: "primary" }, a.label || a.id)));
  form.addEventListener("submit", async ev => {
    ev.preventDefault();
    if (a.confirm && !confirm(a.confirm)) return;
    const button = form.querySelector("button");
    button.disabled = true;
    try {
      const data = await api("POST", `/api/plugins/${encodeURIComponent(p.id)}/actions/${encodeURIComponent(a.id)}`, { params: readForm(form, params) });
      result.replaceChildren(...renderResult(data.result), ...changeStatus(data.changes));
    } catch (e) {
      result.replaceChildren(el("div", { class: "notice error" }, e.message));
    } finally { button.disabled = false; renderErrors(); }
  });
  return el("div", { class: "card" }, el("h3", {}, a.label || a.id), a.description ? el("p", { class: "muted" }, a.description) : null, form, result);
}

// What happened to the changes an action made (see the Diagnostics page for details).
function changeStatus(changes) {
  if (!changes || !changes.length) return [];
  const counts = {};
  for (const c of changes) counts[c.status] = (counts[c.status] || 0) + 1;
  const summary = Object.entries(counts).map(([k, n]) => `${n} ${k}`).join(", ");
  const level = counts.failed || counts.mismatch ? "error" : counts.confirmed && Object.keys(counts).length === 1 ? "info" : "warning";
  const first = changes[changes.length - 1];
  return [el("div", { class: "notice " + level }, `Change status: ${summary}. ${first.detail || ""} `,
    el("a", { href: "/integration" }, "Details"))];
}

function isBlocks(v) { return Array.isArray(v) && v.length > 0 && v.every(b => b && typeof b === "object" && typeof b.type === "string"); }
function renderResult(v) {
  if (v === null || v === undefined) return [el("div", { class: "notice" }, "Done.")];
  return isBlocks(v) ? renderBlocks(v) : [el("pre", {}, JSON.stringify(v, null, 2))];
}

function renderBlocks(blocks) {
  return (blocks || []).map(b => {
    const title = b.title ? el("h3", {}, b.title) : null;
    switch (b.type) {
      case "text": return el("p", {}, b.text);
      case "notice": return el("div", { class: "notice " + (b.level || "info") }, b.text);
      case "kv": return el("div", { class: "card" }, title, el("table", {}, ...Object.entries(b.items || {}).map(([k, v]) =>
        el("tr", {}, el("th", {}, k), el("td", {}, typeof v === "object" ? JSON.stringify(v) : String(v))))));
      case "table": return el("div", { class: "card" }, title, el("table", {},
        el("tr", {}, ...(b.columns || []).map(c => el("th", {}, c))),
        ...(b.rows || []).map(r => el("tr", {}, ...r.map(c => el("td", {}, typeof c === "object" ? JSON.stringify(c) : String(c)))))));
      case "json": return el("div", { class: "card" }, title, el("pre", {}, JSON.stringify(b.value, null, 2)));
      default: return el("pre", {}, JSON.stringify(b, null, 2));
    }
  });
}

// ---------- errors ----------
async function renderErrors() {
  try {
    const data = await api("GET", "/api/errors");
    document.getElementById("error-count").textContent = data.errors.length;
    document.getElementById("errors").replaceChildren(...data.errors.slice().reverse().map(e =>
      el("div", { class: "err " + e.level },
        el("span", { class: "lvl" }, e.level.toUpperCase()), ` ${e.time} [${e.source}] ${e.message}`,
        e.details ? el("details", {}, el("summary", {}, "details"), el("pre", {}, e.details)) : null)));
  } catch (e) { /* shown in header */ }
}

// ---------- connection dialog ----------
function openConnection() {
  const d = document.getElementById("conn-dialog");
  const f = document.getElementById("conn-form");
  const s = state.connection.settings;
  f.elements.type.value = s.type; f.elements.base_url.value = s.base_url || "";
  f.elements.player_id.value = s.player_id || ""; f.elements.timeout_seconds.value = s.timeout_seconds || 10;
  f.elements.token.value = ""; f.elements.clear_token.checked = false;
  f.elements.extra_header.value = ""; f.elements.clear_extra_header.checked = false;
  f.elements.token.placeholder = s.token_set ? "a token is saved; type to replace it" : "no token saved";
  d.showModal();
}

document.getElementById("conn-form").addEventListener("submit", async ev => {
  if (ev.submitter && ev.submitter.value !== "save") return;
  const f = ev.target;
  const body = {
    type: f.elements.type.value, base_url: f.elements.base_url.value, player_id: f.elements.player_id.value,
    timeout_seconds: Number(f.elements.timeout_seconds.value || 10), clear_token: f.elements.clear_token.checked,
  };
  if (f.elements.token.value) body.token = f.elements.token.value;
  if (f.elements.extra_header.value) body.extra_header = f.elements.extra_header.value;
  if (f.elements.clear_extra_header.checked) body.extra_header = "";
  try {
    const c = await api("POST", "/api/connection", body);
    toast(c.ok ? "Connected" : "Saved, but could not connect: " + c.error, 6000);
  } catch (e) { toast(e.message, 6000); }
  await refresh();
});

function openGame() {
  const f = document.getElementById("game-form");
  f.elements.version.value = state.connection.game.version || "";
  f.elements.files_dir.value = state.connection.game.files_dir || "";
  document.getElementById("game-dialog").showModal();
}

document.getElementById("game-form").addEventListener("submit", async ev => {
  if (ev.submitter && ev.submitter.value !== "save") return;
  const f = ev.target;
  try {
    await api("POST", "/api/game", { version: f.elements.version.value.trim(), files_dir: f.elements.files_dir.value.trim() });
    toast("Game settings saved");
  } catch (e) { toast(e.message, 6000); }
  await refresh();
});

document.getElementById("btn-game").addEventListener("click", openGame);
document.getElementById("btn-conn").addEventListener("click", openConnection);
document.getElementById("btn-rescan").addEventListener("click", async () => {
  try { const r = await api("POST", "/api/rescan"); toast(`Found ${r.plugins} plugin(s)`); } catch (e) { toast(e.message); }
  await refresh();
});
document.getElementById("btn-clear-errors").addEventListener("click", async () => {
  await api("POST", "/api/errors/clear").catch(() => {}); await refresh();
});

refresh();
