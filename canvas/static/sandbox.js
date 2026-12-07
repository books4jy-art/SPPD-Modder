// SPPD Sandbox page. Plain JavaScript, no build step.
// It only talks to /api/sandbox/*, which always uses the local sandbox files.
"use strict";

const SECRET = document.querySelector('meta[name="canvas-secret"]').content;
const S = {
  catalog: [], byId: {}, source: "", view: null, revision: -1,
  tab: "collection", player: localStorage.getItem("sandbox.player") || "test-player-1",
  filter: { theme: "", rarity: "", owned: "all", text: "" },
  draft: null, // deck being edited: {deck_id, name, card_ids}
};

// ---------- helpers ----------
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "style" && typeof v === "object") Object.assign(node.style, v);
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
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || "HTTP " + res.status);
  return data;
}

function toast(text, ms = 3500) {
  let t = document.getElementById("toast");
  if (!t) { t = el("div", { id: "toast", role: "status" }); document.body.append(t); }
  t.textContent = text; t.hidden = false;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => (t.hidden = true), ms);
}

const P = () => S.view && S.view.player;
const owned = id => (P() ? P().cards.find(c => c.card_id === id && c.copies > 0) : null);
const themeColor = t => (S.view ? S.view.theme_colors[t] : "#888") || "#888";
const label = r => (S.view && S.view.resource_labels[r]) || r;
const fmt = n => Number(n).toLocaleString();

// ---------- loading ----------
async function loadState() {
  S.view = await api("GET", "/api/sandbox/state?player=" + encodeURIComponent(S.player));
  S.revision = S.view.revision;
  if (!S.view.player && S.view.players.length) { S.player = S.view.players[0].player_id; return loadState(); }
  render();
}

async function act(action, params = {}, okText) {
  try {
    const view = await api("POST", "/api/sandbox/action", { action, params: { player_id: S.player, ...params } });
    S.view = { ...S.view, ...view }; S.revision = view.revision;
    if (okText) toast(okText);
    render();
    return true;
  } catch (e) { toast(e.message, 6000); return false; }
}

async function poll() {
  try {
    const r = await api("GET", "/api/sandbox/revision");
    const typing = document.activeElement && document.getElementById("view").contains(document.activeElement)
      && /INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName);
    // A plugin (or another page) changed something. Wait while the user is typing in a form.
    if (r.revision !== S.revision && !typing) await loadState();
  } catch (e) { /* Canvas stopped; keep trying */ }
  setTimeout(poll, 1000);
}

// ---------- page frame ----------
function render() {
  const v = S.view;
  const sel = document.getElementById("player-select");
  sel.replaceChildren(...v.players.map(p => el("option", { value: p.player_id, selected: p.player_id === S.player }, `${p.name} (${p.player_id})`)));
  const link = document.getElementById("plugin-link");
  link.textContent = v.plugins_use_sandbox
    ? `Plugins connected here${v.plugin_player ? " · test player " + v.plugin_player : ""}`
    : "Plugins are connected to a private server, not this sandbox";
  document.querySelectorAll("#tabs button").forEach(b => b.setAttribute("aria-selected", b.dataset.tab === S.tab));
  document.getElementById("source").textContent = "Card data: " + (S.source || v.server.card_source);
  renderWallet();
  const view = document.getElementById("view");
  if (!P()) { view.replaceChildren(el("div", { class: "panel" }, "No player. Create one under Sandbox settings.")); return; }
  const tabs = { collection: viewCollection, decks: viewDecks, battle: viewBattle, energy: viewEnergy, settings: viewSettings, access: viewAccess, data: viewData };
  const notices = (v.notices || []).length
    ? el("div", { class: "notice" }, v.notices.map(n => el("p", {}, n)),
        el("button", { onclick: () => act("notices.clear", {}) }, "Dismiss"))
    : null;
  view.replaceChildren(...[notices, ...[].concat((tabs[S.tab] || viewCollection)())].filter(Boolean));
}

function renderWallet() {
  const w = document.getElementById("wallet");
  if (!P()) { w.replaceChildren(); return; }
  const res = P().resources;
  const caps = S.view.settings.resource_caps || {};
  const coin = (r, color) => el("span", { class: "coin", title: label(r) + (caps[r] ? ` (limit ${fmt(caps[r])})` : "") },
    el("span", { class: "ico", style: { background: color } }), `${label(r)}: ${fmt(res[r] || 0)}`,
    el("button", { onclick: () => adjust(r, -step(r)), "aria-label": "less " + label(r) }, "−"),
    el("button", { onclick: () => adjust(r, step(r)), "aria-label": "more " + label(r) }, "+"));
  const themes = Object.keys(S.view.theme_colors);
  const key = t => t.toLowerCase().replace(/[^a-z0-9]+/g, "_");
  const mats = el("details", {}, el("summary", {}, "Upgrade materials"),
    el("div", { class: "mats" }, el("b", {}, "Theme"), el("b", {}, "Bronze"), el("b", {}, "Silver"), el("b", {}, "Gold"),
      themes.flatMap(t => [el("span", { style: { color: themeColor(t) } }, t),
        ...["bronze", "silver", "gold"].map(tier => {
          const r = `${key(t)}_${tier}`;
          return el("span", {}, fmt(res[r] || 0), " ",
            el("button", { onclick: () => adjust(r, 10), title: "+10" }, "+"));
        })])));
  w.replaceChildren(coin("coins", "#f0c419"), coin("cash", "#3fae49"), coin("pvp_tickets", "#d94f4f"), mats);
}
const step = r => (r === "coins" ? 500 : r === "cash" ? 50 : 10);
function adjust(resource, delta) {
  const now = P().resources[resource] || 0;
  return act("wallet.adjust", { resource, delta: Math.max(delta, -now) });
}

// ---------- card tile ----------
function cardTile(card, opts = {}) {
  const own = owned(card.card_id);
  const cls = ["card"];
  if (!own && !opts.ignoreLock) cls.push("locked");
  if (opts.inDeck) cls.push("in-deck");
  if (opts.disabled) cls.push("disabled");
  if (card.collectible === false) cls.push("summon");
  const unsure = card.uncertain || [];
  return el("button", { class: cls.join(" "), onclick: opts.onclick || (() => openCard(card)), title: card.effect || card.name },
    el("span", { class: "band", style: { background: themeColor(card.theme) } }),
    el("span", { class: "cost" }, card.cost ?? "?"),
    el("span", { class: "gem " + card.rarity, title: card.rarity }),
    unsure.length ? el("span", { class: "unsure", title: "Unconfirmed on the wiki: " + unsure.join(", ") }, "?") : null,
    el("span", { class: "name" }, card.name),
    el("span", { class: "meta" }, `${card.class || "?"} · ${card.theme}`),
    el("span", { class: "lvl" }, el("span", {}, card.collectible === false ? "Summon" : own ? `Lv ${own.level}/${card.max_level}` : "Locked"),
      own ? el("span", { title: "copies" }, `×${own.copies}`) : null));
}

// ---------- collection ----------
function filteredCards() {
  const f = S.filter;
  return S.catalog.filter(c =>
    (!f.theme || c.theme === f.theme) && (!f.rarity || c.rarity === f.rarity) &&
    (f.owned === "summons" ? c.collectible === false
      : c.collectible !== false && (f.owned === "all" || (f.owned === "owned") === !!owned(c.card_id))) &&
    (!f.unsure || (c.uncertain || []).length > 0) &&
    (!f.text || c.name.toLowerCase().includes(f.text.toLowerCase())));
}

function filterBar(onchange) {
  const f = S.filter;
  const themes = Object.keys(S.view.theme_colors);
  return el("div", { class: "toolbar" },
    el("button", { class: "chip", "aria-pressed": !f.theme, onclick: () => { f.theme = ""; onchange(); } }, "All themes"),
    themes.map(t => el("button", { class: "chip", "aria-pressed": f.theme === t, style: { background: themeColor(t), color: "#fff" },
      onclick: () => { f.theme = f.theme === t ? "" : t; onchange(); } }, t)),
    el("select", { onchange: e => { f.rarity = e.target.value; onchange(); } },
      ["", "Common", "Rare", "Epic", "Legendary"].map(r => el("option", { value: r, selected: f.rarity === r }, r || "Any rarity"))),
    el("select", { onchange: e => { f.owned = e.target.value; onchange(); } },
      [["all", "All cards"], ["owned", "Unlocked"], ["locked", "Locked"], ["summons", "Summoned units"]].map(([v, t]) => el("option", { value: v, selected: f.owned === v }, t))),
    el("label", { class: "chip", title: "Cards with fields the wiki leaves empty or TBA" },
      el("input", { type: "checkbox", checked: !!f.unsure, onchange: e => { f.unsure = e.target.checked; onchange(); } }), " Unconfirmed only"),
    el("input", { type: "search", placeholder: "Search", value: f.text, oninput: e => { f.text = e.target.value; onchange(true); } }));
}

function viewCollection() {
  const unlocked = P().cards.filter(c => c.copies > 0).length;
  const grid = el("div", { class: "grid" });
  const fill = () => grid.replaceChildren(...filteredCards().map(c => cardTile(c)));
  fill();
  const collectible = S.catalog.filter(c => c.collectible !== false).length;
  return el("div", { class: "panel" }, el("h2", {}, `Collection · ${unlocked}/${collectible} unlocked`),
    filterBar(soft => (soft ? fill() : render())), grid);
}

function openCard(card) {
  const own = owned(card.card_id);
  const cost = P().upgrade_costs[card.card_id] || {};
  const free = P().effective_rules.ignore_resource_costs;
  const d = document.getElementById("card-dialog");
  const level = el("input", { type: "number", min: 1, max: card.max_level, value: own ? own.level : 1, style: { width: "60px" } });
  const copies = el("input", { type: "number", min: 0, value: own ? own.copies : 1, style: { width: "70px" } });
  const after = async (p) => { if (await p) { d.close(); } };
  const unsure = new Set(card.uncertain || []);
  const fact = (field, value) => unsure.has(field)
    ? el("dd", {}, value ?? "unknown", " ", el("span", { class: "unsure-text" }, "(unconfirmed)")) : el("dd", {}, value ?? "unknown");
  document.getElementById("card-detail").replaceChildren(
    el("div", { class: "panel" },
      el("h2", { style: { background: themeColor(card.theme) } }, card.name),
      el("dl", { class: "facts" },
        el("dt", {}, "Theme"), el("dd", {}, card.theme), el("dt", {}, "Class"), fact("class", card.class || null),
        el("dt", {}, "Rarity"), fact("rarity", card.rarity), el("dt", {}, "Energy cost"), fact("cost", card.cost),
        el("dt", {}, "Unlocked at rank"), fact("unlocked_at_rank", card.unlocked_at_rank),
        el("dt", {}, "Max level"), el("dd", {}, card.max_level, " ", el("span", { class: "muted" }, "(sandbox setting, assumed)")),
        el("dt", {}, "Effect"), el("dd", {}, card.effect || "—"),
        el("dt", {}, "Source"), el("dd", {}, el("a", { href: card.source, target: "_blank", rel: "noopener" }, "fan wiki"))),
      card.collectible === false
        ? el("p", { class: "notice" }, "A summoned unit: other cards create it during a battle. It cannot be collected or put in a deck.")
        : own
        ? [el("div", { class: "row" }, "Level", level, "Copies", copies,
              el("button", { class: "primary", onclick: () => after(act("card.set", { card_id: card.card_id, level: +level.value, copies: +copies.value }, "Saved")) }, "Save")),
           el("div", { class: "row" },
              el("button", { disabled: own.level >= card.max_level, onclick: () => after(act("card.upgrade", { card_id: card.card_id }, "Upgraded")) },
                own.level >= card.max_level ? "Maximum level" : "Upgrade"),
              el("span", { class: "muted" }, free ? "free (ignore_resource_costs is on)"
                : Object.entries(cost).map(([r, n]) => `${fmt(n)} ${label(r)}`).join(", ")),
              el("button", { onclick: () => after(act("card.remove", { card_id: card.card_id }, "Removed")) }, "Remove card"))]
        : el("div", { class: "row" }, "Copies", copies,
            el("button", { class: "primary", onclick: () => after(act("card.unlock", { card_id: card.card_id, copies: Math.max(1, +copies.value) }, "Unlocked")) }, "Unlock")),
      el("div", { class: "row" }, el("button", { onclick: () => d.close() }, "Close"))));
  d.showModal();
}

// ---------- decks ----------
function viewDecks() {
  const decks = P().decks;
  const anyCard = P().effective_rules.allow_any_card_in_decks;
  const s = S.view.settings;
  if (!S.draft) S.draft = { deck_id: "", name: "New deck", card_ids: [] };
  const draft = S.draft;
  const themes = [...new Set(draft.card_ids.map(id => S.byId[id].theme).filter(t => t !== "Neutral"))];
  const avg = draft.card_ids.length ? (draft.card_ids.reduce((a, id) => a + (S.byId[id].cost || 0), 0) / draft.card_ids.length).toFixed(1) : "–";
  const toggle = id => {
    const i = draft.card_ids.indexOf(id);
    if (i >= 0) draft.card_ids.splice(i, 1);
    else if (draft.card_ids.length >= s.deck_size) return toast(`A deck holds ${s.deck_size} cards`);
    else draft.card_ids.push(id);
    render();
  };
  const slots = el("div", { class: "slots" }, Array.from({ length: s.deck_size }, (_, i) => {
    const id = draft.card_ids[i];
    return id ? el("div", { class: "slot filled", style: { borderColor: themeColor(S.byId[id].theme) }, onclick: () => toggle(id) },
      `${S.byId[id].name} (${S.byId[id].cost ?? "?"})`) : el("div", { class: "slot" }, "empty");
  }));
  const nameIn = el("input", { value: draft.name, oninput: e => (draft.name = e.target.value) });
  const pickable = filteredCards().filter(c => anyCard || owned(c.card_id));
  const grid = el("div", { class: "grid" }, pickable.map(c => cardTile(c, {
    ignoreLock: anyCard, inDeck: draft.card_ids.includes(c.card_id), onclick: () => toggle(c.card_id) })));
  return [
    el("div", { class: "panel" }, el("h2", {}, "Your decks"),
      decks.length ? el("ul", { class: "deck-list" }, decks.map(d => el("li", {},
        el("b", {}, d.name), ` · ${d.card_ids.length}/${s.deck_size} cards `,
        el("button", { onclick: () => { S.draft = { deck_id: d.deck_id, name: d.name, card_ids: [...d.card_ids] }; render(); } }, "Edit"), " ",
        el("button", { onclick: () => { S.tab = "battle"; S.battleDeck = d.deck_id; render(); } }, "Battle"), " ",
        el("button", { onclick: () => act("deck.delete", { deck_id: d.deck_id }, "Deck deleted") }, "Delete"),
        (d.warnings || []).length ? el("span", { class: "muted" }, " — " + d.warnings.join("; ")) : null)))
      : el("p", { class: "muted" }, "No decks yet. Build one below, or with Card Lab's \"Save test deck\".")),
    el("div", { class: "panel" }, el("h2", {}, draft.deck_id ? "Edit deck" : "Build a deck"),
      el("div", { class: "row" }, "Name", nameIn,
        el("span", {}, `${draft.card_ids.length}/${s.deck_size} cards · themes: ${themes.join(", ") || "–"} (max ${s.max_themes} + Neutral) · average cost ${avg}`)),
      slots,
      el("div", { class: "row" },
        el("button", { class: "primary", onclick: saveDraft }, "Save deck"),
        el("button", { onclick: () => { S.draft = { deck_id: "", name: "New deck", card_ids: [] }; render(); } }, "New / clear")),
      anyCard ? el("p", { class: "notice" }, "allow_any_card_in_decks is on: locked cards can be used.") : el("p", { class: "muted" }, "Only unlocked cards are shown. Switch on allow_any_card_in_decks to test any card."),
      filterBar(() => render()), grid)];
}

async function saveDraft() {
  const d = S.draft;
  const deck_id = d.deck_id || (d.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "deck") + "-" + Date.now().toString(36);
  if (await act("deck.save", { deck_id, name: d.name, card_ids: d.card_ids }, "Deck saved")) d.deck_id = deck_id;
}

// ---------- battle ----------
let energyTimer = null;
function viewBattle() {
  const b = P().battle;
  if (!b) {
    const decks = P().decks;
    const pick = el("select", {}, decks.map(d => el("option", { value: d.deck_id, selected: d.deck_id === S.battleDeck }, `${d.name} (${d.card_ids.length})`)));
    const e = P().energy;
    return el("div", { class: "panel" }, el("h2", {}, "Battle simulator"),
      el("p", {}, "Play cards from a deck and watch energy being spent and regenerated. Uses this player's energy settings (Energy Lab): ",
        el("b", {}, `start ${e.current}, capacity ${e.max}, one point every ${e.regen_seconds} s`), "."),
      decks.length ? el("div", { class: "row" }, "Deck", pick,
        el("button", { class: "primary", onclick: () => act("battle.start", { deck_id: pick.value }, "Battle started") }, "Start battle"))
        : el("p", { class: "muted" }, "Build a deck first."),
      el("p", { class: "muted" }, "Rules from the fan wiki: hand of 5, spells return to the deck at once, characters when they die, energy doubles in overtime. The regeneration speed is an assumption; set it in Energy Lab or under Energy & rules."));
  }
  const free = P().effective_rules.ignore_energy_costs;
  const pips = el("div", { class: "energy-bar" }, Array.from({ length: b.max }, () => el("span", { class: "pip" }, el("i"))));
  const num = el("span", { class: "energy-num" });
  const hand = el("div", { class: "hand" });
  const clientStart = Date.now() / 1000;
  const energyNow = () => {
    const elapsed = Date.now() / 1000 - clientStart;
    return Math.min(b.max, b.energy + elapsed / b.regen_seconds * (b.overtime ? 2 : 1));
  };
  const paint = () => {
    const e = energyNow();
    num.textContent = `${Math.floor(e)} / ${b.max}`;
    [...pips.children].forEach((p, i) => (p.firstChild.style.width = Math.max(0, Math.min(1, e - i)) * 100 + "%"));
    [...hand.children].forEach(n => n.classList.toggle("disabled", !free && (S.byId[n.dataset.id].cost || 0) > e + 1e-9));
  };
  hand.replaceChildren(...b.hand.map(id => {
    const t = cardTile(S.byId[id], { ignoreLock: true, onclick: () => act("battle.play", { card_id: id }) });
    t.dataset.id = id;
    return t;
  }));
  clearInterval(energyTimer);
  energyTimer = setInterval(() => (document.body.contains(num) ? paint() : clearInterval(energyTimer)), 100);
  setTimeout(paint);
  const next = b.queue[0] ? S.byId[b.queue[0]] : null;
  return [
    el("div", { class: "panel" }, el("h2", {}, "Energy"),
      el("div", { class: "row" }, num, b.overtime ? el("span", { class: "badge-local" }, "Overtime ×2") : null,
        free ? el("span", { class: "notice" }, "ignore_energy_costs is on: cards are free") : null),
      pips,
      el("div", { class: "row" },
        el("button", { onclick: () => act("battle.refill", {}, "Energy refilled") }, "Refill"),
        el("button", { onclick: () => act("battle.overtime", { value: !b.overtime }) }, b.overtime ? "End overtime" : "Overtime (double energy)"),
        el("button", { onclick: () => act("battle.end", {}, "Battle ended") }, "End battle"),
        el("span", { class: "muted" }, `one point every ${b.regen_seconds} s · played ${b.played} · energy spent ${b.energy_spent}`))),
    el("div", { class: "panel" }, el("h2", {}, "Hand"), hand,
      el("p", { class: "muted" }, next ? `Next card: ${next.name} (${next.cost ?? "?"})` : "Deck is empty")),
    el("div", { class: "panel" }, el("h2", {}, "On the field"),
      b.field.length ? el("div", { class: "field" }, b.field.map(u => el("button", { class: "unit", title: "Defeated: send back to the deck",
        onclick: () => act("battle.defeat", { uid: u.uid }) }, `${S.byId[u.card_id].name} ✕`))) : el("p", { class: "muted" }, "No units. Characters you play appear here; tap one when it is defeated."),
      el("div", { class: "log" }, (b.log || []).slice().reverse().map(l => el("div", {}, l))))];
}

// ---------- energy & rules ----------
function viewEnergy() {
  const e = P().energy;
  const inputs = Object.fromEntries(["current", "max", "regen_seconds"].map(k => [k, el("input", { type: "number", min: k === "regen_seconds" ? 1 : 0, value: e[k] })]));
  const rules = P().effective_rules, own = P().rules || {}, server = S.view.server_rules;
  const toggle = (scope, rule, value) => act(scope === "account" ? "rules.player" : "rules.server", { rule, value });
  return [
    el("div", { class: "panel" }, el("h2", {}, "Energy settings"),
      el("p", { class: "muted" }, "The same values Energy Lab changes. In the sandbox they are battle energy: what a battle starts with, the capacity, and seconds per energy point. A running battle changes at once."),
      el("div", { class: "form-grid" },
        el("label", {}, el("span", {}, "Starting energy ", tag("energy_start")), inputs.current),
        el("label", {}, el("span", {}, "Capacity ", tag("energy_max")), inputs.max),
        el("label", {}, el("span", {}, "Seconds per point ", tag("energy_regen")), inputs.regen_seconds)),
      el("div", { class: "row" }, el("button", { class: "primary", onclick: () => act("energy.set",
        { current: +inputs.current.value, max: +inputs.max.value, regen_seconds: +inputs.regen_seconds.value }, "Energy saved") }, "Save energy"))),
    el("div", { class: "panel" }, el("h2", {}, "Development rules"),
      el("table", { class: "simple" }, el("tr", {}, el("th", {}, "Rule"), el("th", {}, "This account"), el("th", {}, "Whole sandbox"), el("th", {}, "In effect")),
        Object.keys(rules).map(r => el("tr", {}, el("td", {}, r),
          el("td", {}, el("input", { type: "checkbox", checked: !!own[r], onchange: ev => toggle("account", r, ev.target.checked) })),
          el("td", {}, el("input", { type: "checkbox", checked: !!server[r], onchange: ev => toggle("server", r, ev.target.checked) })),
          el("td", { class: rules[r] ? "ok-text" : "" }, rules[r] ? "on" : "off")))),
      el("p", { class: "muted" }, "ignore_resource_costs: upgrades are free. ignore_energy_costs: battle cards cost nothing. allow_any_card_in_decks: decks may use locked cards."))];
}

// ---------- settings ----------
function viewSettings() {
  const s = S.view.settings;
  const types = S.view.resource_types;
  const num = (v, min = 0) => el("input", { type: "number", min, value: v ?? 0 });
  const general = {
    max_card_level: num(s.max_card_level, 1), deck_size: num(s.deck_size, 1), max_themes: num(s.max_themes, 1), hand_size: num(s.hand_size, 1),
  };
  const enforce = el("input", { type: "checkbox", checked: s.enforce_deck_rules });
  const start = Object.fromEntries(types.map(r => [r, num(s.starting_resources[r])]));
  const caps = Object.fromEntries(types.map(r => [r, num(s.resource_caps[r])]));
  const costs = Object.fromEntries(Object.entries(s.upgrade_costs).map(([rar, row]) => [rar, Object.fromEntries(Object.entries(row).map(([k, v]) => [k, num(v)]))]));
  const newId = el("input", { placeholder: "player id" });
  const save = () => act("settings.set", { values: {
    ...Object.fromEntries(Object.entries(general).map(([k, i]) => [k, +i.value])),
    enforce_deck_rules: enforce.checked,
    starting_resources: Object.fromEntries(types.map(r => [r, +start[r].value])),
    resource_caps: Object.fromEntries(types.map(r => [r, +caps[r].value]).filter(([, v]) => v > 0)),
    upgrade_costs: Object.fromEntries(Object.entries(costs).map(([rar, row]) => [rar, Object.fromEntries(Object.entries(row).map(([k, i]) => [k, +i.value]))])),
  } }, "Sandbox settings saved");
  return [
    el("div", { class: "panel" }, el("h2", {}, "Game rules"),
      el("div", { class: "form-grid" },
        el("label", {}, el("span", {}, "Maximum card level ", tag("max_level")), general.max_card_level),
        el("label", {}, el("span", {}, "Cards per deck ", tag("deck_size")), general.deck_size),
        el("label", {}, el("span", {}, "Themes per deck (+ Neutral) ", tag("deck_themes")), general.max_themes),
        el("label", {}, el("span", {}, "Cards in hand ", tag("hand_size")), general.hand_size),
        el("label", {}, "Check deck rules", enforce))),
    el("div", { class: "panel" }, el("h2", {}, "Currencies"), " ", tag("starting_balances"),
      el("p", { class: "muted" }, "Starting balances apply to new or reset players. A limit refuses any balance above it (0 = no limit), including changes from Test Resources."),
      el("table", { class: "simple" }, el("tr", {}, el("th", {}, "Resource"), el("th", {}, "Starting balance"), el("th", {}, "Limit")),
        types.map(r => el("tr", {}, el("td", {}, label(r)), el("td", {}, start[r]), el("td", {}, caps[r]))))),
    el("div", { class: "panel" }, el("h2", {}, "Upgrade costs (placeholders)"), " ", tag("upgrade_costs"),
      el("p", { class: "muted" }, "Per level: cost × the card's current level. Materials are taken from the card's theme. The real game's costs are not known."),
      el("table", { class: "simple" }, el("tr", {}, el("th", {}, "Rarity"), ["coins", "bronze", "silver", "gold"].map(k => el("th", {}, k))),
        Object.entries(costs).map(([rar, row]) => el("tr", {}, el("td", {}, rar), ["coins", "bronze", "silver", "gold"].map(k => el("td", {}, row[k])))))),
    el("div", { class: "row" }, el("button", { class: "primary", onclick: save }, "Save sandbox settings")),
    el("div", { class: "panel" }, el("h2", {}, "Players"),
      el("div", { class: "row" }, newId, el("button", { onclick: async () => { if (newId.value.trim() && await act("player.create", { player_id: newId.value.trim(), name: newId.value.trim() }, "Player created")) { S.player = newId.value.trim(); localStorage.setItem("sandbox.player", S.player); loadState(); } } }, "Create player")),
      el("div", { class: "row" },
        el("button", { onclick: () => confirm(`Reset ${S.player} to the starting balances, with no cards or decks?`) && act("player.reset", {}, "Player reset") }, "Reset this player"),
        el("button", { onclick: () => confirm("Delete ALL sandbox players and settings and start again?") && act("world.reset", {}, "Sandbox reset").then(loadState) }, "Reset whole sandbox")))];
}

// ---------- access (local tokens) ----------
function viewAccess() {
  const a = S.view.authority;
  if (a.error) return el("div", { class: "panel" }, el("h2", {}, "Access"), el("p", { class: "notice" }, a.error));
  const limits = a.default_limits;
  const name = el("input", { value: "local-tester" });
  const players = el("input", { value: S.player });
  const groups = Object.fromEntries(a.groups.map(g => [g, el("input", { type: "checkbox", checked: true })]));
  const lim = Object.fromEntries(Object.keys(limits).map(k => [k, el("input", { type: "number", min: 0, value: limits[k] })]));
  const expires = el("input", { type: "date" });
  const auth = async (body, ok) => {
    try { S.view.authority = await api("POST", "/api/sandbox/authority", body); toast(ok); await loadState(); }
    catch (e) { toast(e.message, 6000); }
  };
  return [
    el("div", { class: "panel" }, el("h2", {}, "Sandbox tokens"),
      el("p", {}, "The sandbox is its own token authority. Plugins connected to the sandbox use the token marked ", el("b", {}, "in use"),
        ", with exactly the permissions and limits below, just as with an operator's tester token on a real server. ",
        el("b", {}, "These tokens only work for this local sandbox"), ": no other server knows them, and they are never sent anywhere."),
      el("table", { class: "simple" }, el("tr", {}, ["Tester", "Status", "Players", "Allowed", "Limits", ""].map(h => el("th", {}, h))),
        a.testers.map(t => el("tr", {},
          el("td", {}, el("b", {}, t.name), t.in_use ? el("div", { class: "ok-text" }, "in use") : null),
          el("td", {}, t.enabled ? (t.expires ? "until " + t.expires : "active") : el("span", { class: "bad-text" }, "revoked")),
          el("td", {}, t.players.join(", ")), el("td", {}, t.allow.join(", ")),
          el("td", {}, Object.entries(t.limits || {}).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ") || "defaults"),
          el("td", {},
            el("button", { onclick: () => auth({ action: "regenerate", name: t.name }, "New token issued and in use") }, t.enabled ? "Regenerate" : "Re-issue"), " ",
            t.enabled ? el("button", { onclick: () => auth({ action: "revoke", name: t.name }, "Token revoked") }, "Revoke") : null, " ",
            el("button", { onclick: () => confirm(`Remove ${t.name}?`) && auth({ action: "remove", name: t.name }, "Removed") }, "Remove"))))),
      a.current ? null : el("p", { class: "notice" }, "No token in use: plugins cannot use the sandbox until you issue or regenerate one.")),
    el("div", { class: "panel" }, el("h2", {}, "Issue a token"),
      el("p", { class: "muted" }, "Creates (or replaces) a tester identity and connects the plugins with it."),
      el("div", { class: "form-grid" }, el("label", {}, "Name", name), el("label", {}, "Players (comma separated)", players), el("label", {}, "Expires (optional)", expires)),
      el("p", {}, "Allowed: ", a.groups.map(g => el("label", { style: { marginRight: "12px" } }, groups[g], " ", g))),
      el("div", { class: "form-grid" }, Object.keys(limits).map(k => el("label", {}, k, lim[k]))),
      el("div", { class: "row" }, el("button", { class: "primary", onclick: () => auth({
        action: "issue", name: name.value, players: players.value, expires: expires.value,
        allow: a.groups.filter(g => groups[g].checked),
        limits: Object.fromEntries(Object.keys(limits).map(k => [k, +lim[k].value])),
      }, "Token issued and in use") }, "Issue token"))),
    el("div", { class: "panel" }, el("h2", {}, "Change log"),
      S.view.change_log.length ? el("table", { class: "simple" }, el("tr", {}, ["Time", "Who", "Operation", "Result"].map(h => el("th", {}, h))),
        S.view.change_log.map(e => el("tr", {}, el("td", {}, e.time), el("td", {}, e.who), el("td", {}, e.op),
          el("td", { class: e.ok ? "ok-text" : "bad-text" }, e.ok ? "ok" : e.error || "refused"))))
        : el("p", { class: "muted" }, "No changes from plugins yet."))];
}

// Small marker saying whether a value is documented on the wiki or assumed (see About the data).
function tag(factId) {
  const f = (S.facts || []).find(x => x.id === factId);
  if (!f) return null;
  return el("span", { class: "fact-tag " + f.status, title: f.text }, f.status === "documented" ? "wiki" : "assumed");
}

// ---------- about the data ----------
const STATUS_LABEL = { documented: "Documented (fan wiki)", assumption: "Assumption (not documented)", not_simulated: "Not simulated" };
function viewData() {
  const facts = S.facts || [];
  const unsure = S.catalog.filter(c => (c.uncertain || []).length);
  const groups = ["documented", "assumption", "not_simulated"].map(st => el("div", { class: "panel" },
    el("h2", {}, STATUS_LABEL[st]),
    el("table", { class: "simple" }, el("tr", {}, el("th", {}, "Topic"), el("th", {}, "Mechanic"), el("th", {}, "Change it")),
      facts.filter(f => f.status === st).map(f => el("tr", {},
        el("td", {}, f.topic),
        el("td", {}, f.text, f.source ? [" ", el("a", { href: f.source, target: "_blank", rel: "noopener" }, "source")] : null),
        el("td", {}, f.configurable || "—"))))));
  return [el("div", { class: "panel" }, el("h2", {}, "About the sandbox data"),
      el("p", {}, "The sandbox follows the game as the community fan wiki documents it. Nothing here was read from the game, ",
        "and the wiki may differ from version 5.4.2. Values marked as assumptions were chosen so the sandbox works; change them under Sandbox settings."),
      el("p", {}, `${S.catalog.length} catalogue entries: ${S.catalog.filter(c => c.collectible !== false).length} collectible cards and `,
        `${S.catalog.filter(c => c.collectible === false).length} summoned units. ${unsure.length} cards have unconfirmed fields (marked "?"): `,
        unsure.map(c => `${c.name} (${c.uncertain.join(", ")})`).join("; "), ".")),
    ...groups];
}

// ---------- start ----------
document.querySelectorAll("#tabs button").forEach(b => b.addEventListener("click", () => {
  S.tab = b.dataset.tab; history.replaceState(null, "", "#tab=" + S.tab); render();
}));
document.getElementById("player-select").addEventListener("change", e => {
  S.player = e.target.value; localStorage.setItem("sandbox.player", S.player); S.draft = null; loadState();
});

window.addEventListener("hashchange", () => {
  const m = /tab=(\w+)/.exec(location.hash);
  if (m && m[1] !== S.tab) { S.tab = m[1]; render(); }
});

(async function start() {
  const m = /tab=(\w+)/.exec(location.hash);
  if (m) S.tab = m[1];
  try {
    const cat = await api("GET", "/api/sandbox/catalog");
    S.catalog = cat.cards; S.source = cat.source; S.facts = cat.facts || [];
    S.byId = Object.fromEntries(S.catalog.map(c => [c.card_id, c]));
    await loadState();
  } catch (e) { document.getElementById("view").textContent = "Could not load the sandbox: " + e.message; return; }
  poll();
})();
