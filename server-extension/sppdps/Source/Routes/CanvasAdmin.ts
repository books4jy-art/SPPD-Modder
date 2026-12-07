/*
 * Canvas admin API, version 1 (see docs/ADMIN_API.md).
 *
 * SPPDPS loads this file automatically from Source/Routes and mounts it at /admin.
 * It is OFF unless CANVAS_ADMIN_TOKEN is set in .env or the testers file lists a tester.
 * By default it only answers requests from this computer; set CANVAS_ADMIN_ALLOW_REMOTE=true
 * to allow other machines (then use HTTPS or a private network).
 *
 * Tester tokens (Modules/CanvasAccess.ts) only reach their own player accounts and the
 * operations and amounts the operator chose. Every change request is written to the change log.
 */
import e, { NextFunction, Request, Response } from "express";
import { AccessControl, Access, ChangeLog, DEFAULT_LIMITS, describeAccess } from "../Modules/CanvasAccess";
import { effectiveRules, getPlayerStore, Player, RULE_NAMES, StoreError } from "../Modules/CanvasStore";

const ADMIN_API_VERSION = 1;
const ALLOW_REMOTE = (process.env.CANVAS_ADMIN_ALLOW_REMOTE ?? "false") === "true";
const GAME_VERSION = process.env.CANVAS_GAME_VERSION ?? "5.4.2";

type Params = Record<string, unknown>;
type Op = (p: Params, access: Access) => unknown;

const READ_ONLY_OPS = new Set([
  "server.info", "players.list", "player.get", "cards.catalog", "player.cards.get", "player.decks.get",
  "player.resources.get", "player.energy.get", "player.rules.get", "server.rules.get",
]);

function fail(message: string): never {
  throw new StoreError("bad_request", message);
}

function forbid(message: string): never {
  throw new StoreError("forbidden", message);
}

function str(p: Params, key: string): string {
  const v = p[key];
  if (typeof v !== "string" || !v) fail(`parameter '${key}' must be non-empty text`);
  return v;
}

function int(p: Params, key: string, min = 0): number {
  const v = p[key];
  if (typeof v !== "number" || !Number.isInteger(v)) fail(`parameter '${key}' must be a whole number`);
  if (v < min) fail(`parameter '${key}' cannot be below ${min}`);
  return v;
}

/** A limit from the tester's settings; admins have none. */
function limit(access: Access, key: keyof typeof DEFAULT_LIMITS): number | undefined {
  return access.role === "tester" ? access.limits[key] ?? DEFAULT_LIMITS[key] : undefined;
}

function atMost(value: number, max: number | undefined, what: string): number {
  if (max !== undefined && value > max) forbid(`${what} cannot be above ${max} for this tester token`);
  return value;
}

const store = getPlayerStore();
const access = new AccessControl(process.env.CANVAS_ADMIN_TOKEN ?? "");
const changeLog = new ChangeLog();

function player(p: Params, a: Access): Player {
  const id = str(p, "player_id");
  if (a.role === "tester" && !a.players.has(id)) forbid(`this tester token cannot use player '${id}'`);
  return store.player(id);
}

const ops: Record<string, Op> = {
  "server.info": () => ({ name: "SPPDPS", version: "dev", environment: process.env.ENVIRONMENT ?? "develop", game_version: GAME_VERSION }),
  "players.list": (_p, a) =>
    Object.values(store.world().players)
      .filter(pl => a.role === "admin" || a.players.has(pl.profile.player_id))
      .map(pl => pl.profile),
  "player.get": (p, a) => player(p, a).profile,
  "player.create": p => store.createPlayer(str(p, "player_id"), typeof p.name === "string" ? p.name : "Test Player").profile,
  "cards.catalog": () => store.world().card_catalog,

  "player.cards.get": (p, a) => player(p, a).cards,
  "player.cards.set": (p, a) => {
    const pl = player(p, a);
    const cardId = str(p, "card_id");
    const def = store.world().card_catalog.find(c => c.card_id === cardId);
    if (!def) throw new StoreError("not_found", `no card '${cardId}' in the catalogue`);
    if (p.remove === true) {
      pl.cards = pl.cards.filter(c => c.card_id !== cardId);
      store.save();
      return { card_id: cardId, removed: true };
    }
    // Check everything before changing anything.
    let level: number | undefined;
    let copies: number | undefined;
    if ("level" in p) {
      level = int(p, "level", 1);
      if (level > def.max_level) fail(`level must be between 1 and ${def.max_level}`);
      atMost(level, limit(a, "max_card_level"), "card level");
    }
    if ("copies" in p) copies = atMost(int(p, "copies"), limit(a, "max_card_copies"), "card copies");
    let entry = pl.cards.find(c => c.card_id === cardId);
    if (!entry) {
      entry = { card_id: cardId, level: 1, copies: 0 };
      pl.cards.push(entry);
    }
    if (level !== undefined) entry.level = level;
    if (copies !== undefined) entry.copies = copies;
    store.save();
    return entry;
  },

  "player.decks.get": (p, a) => player(p, a).decks,
  "player.decks.set": (p, a) => {
    const pl = player(p, a);
    const deckId = str(p, "deck_id");
    const ids = p.card_ids;
    if (!Array.isArray(ids) || !ids.every(x => typeof x === "string")) fail("card_ids must be a list of card IDs");
    const known = new Set(store.world().card_catalog.map(c => c.card_id));
    const unknown = ids.filter(id => !known.has(id));
    if (unknown.length) fail(`unknown card ids: ${unknown.join(", ")}`);
    if (!effectiveRules(store.world(), pl).allow_any_card_in_decks) {
      const owned = new Set(pl.cards.filter(c => c.copies > 0).map(c => c.card_id));
      const missing = ids.filter(id => !owned.has(id));
      if (missing.length) fail(`the player does not own: ${missing.join(", ")} (turn on the rule allow_any_card_in_decks to skip this check)`);
    }
    let deck = pl.decks.find(d => d.deck_id === deckId);
    if (!deck) {
      deck = { deck_id: deckId, name: deckId, card_ids: [] };
      pl.decks.push(deck);
    }
    if (typeof p.name === "string") deck.name = p.name;
    deck.card_ids = [...ids];
    store.save();
    return deck;
  },

  "player.resources.get": (p, a) => {
    const pl = player(p, a);
    for (const r of store.world().resource_types) pl.resources[r] ??= 0;
    return pl.resources;
  },
  "player.resources.set": (p, a) => {
    const pl = player(p, a);
    const resource = str(p, "resource");
    if (!store.world().resource_types.includes(resource)) fail(`unknown resource '${resource}'`);
    let amount = int(p, "amount");
    if (a.role === "tester") {
      const own = a.limits.resource_limits?.[resource];
      amount = atMost(amount, own ?? limit(a, "max_resource_amount"), `'${resource}'`);
    }
    pl.resources[resource] = amount;
    store.save();
    return pl.resources;
  },

  "player.energy.get": (p, a) => player(p, a).energy,
  "player.energy.set": (p, a) => {
    const energy = player(p, a).energy;
    const next = { ...energy };
    for (const key of ["current", "max", "regen_seconds"] as const) {
      if (key in p) next[key] = int(p, key);
    }
    atMost(next.max, limit(a, "max_energy"), "maximum energy");
    atMost(next.current, limit(a, "max_energy"), "current energy");
    if ("regen_seconds" in p && a.role === "tester") {
      const min = limit(a, "min_regen_seconds") ?? 0;
      if (next.regen_seconds < min) forbid(`regeneration time cannot be below ${min} seconds for this tester token`);
      atMost(next.regen_seconds, limit(a, "max_regen_seconds"), "regeneration time");
    }
    Object.assign(energy, next);
    store.save();
    return energy;
  },

  // Development rules for one account only. Rules shown are the ones that apply to that player.
  "player.rules.get": (p, a) => {
    const pl = player(p, a);
    return { ...effectiveRules(store.world(), pl), account_only: { ...(pl.rules ?? {}) } };
  },
  "player.rules.set": (p, a) => {
    const pl = player(p, a);
    const rule = str(p, "rule");
    if (!(RULE_NAMES as readonly string[]).includes(rule)) fail(`unknown rule '${rule}'`);
    if (typeof p.value !== "boolean") fail("value must be true or false");
    pl.rules = { ...(pl.rules ?? {}), [rule]: p.value };
    store.save();
    return { ...effectiveRules(store.world(), pl), account_only: { ...pl.rules } };
  },

  // Server-wide rules: admin token only.
  "server.rules.get": () => store.world().rules,
  "server.rules.set": p => {
    const rules = store.world().rules;
    const rule = str(p, "rule");
    if (!(rule in rules)) fail(`unknown rule '${rule}'`);
    if (typeof p.value !== "boolean") fail("value must be true or false");
    rules[rule as keyof typeof rules] = p.value;
    store.save();
    return rules;
  },
};

function allowedOps(a: Access): string[] {
  const names = Object.keys(ops);
  return (a.role === "admin" ? names : names.filter(n => a.ops.has(n))).sort();
}

function reply(res: Response, status: number, code: string, message: string) {
  res.status(status).json({ ok: false, error: { code, message } });
}

function guard(req: Request, res: Response, next: NextFunction) {
  if (!access.enabled()) return reply(res, 404, "not_found", "the admin API is switched off (set CANVAS_ADMIN_TOKEN or add a tester)");
  const ip = req.socket.remoteAddress ?? "";
  if (!ALLOW_REMOTE && !["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(ip))
    return reply(res, 403, "unauthorized", "the admin API only accepts requests from this computer");
  const who = access.identify(req.header("authorization"));
  if (!who) return reply(res, 401, "unauthorized", "missing, wrong, disabled or expired token");
  res.locals.access = who;
  next();
}

const App = e.Router();
App.use(guard);

App.get("/v1/capabilities", (_req, res) => {
  const a = res.locals.access as Access;
  res.json({
    ok: true,
    result: {
      admin_api_version: ADMIN_API_VERSION,
      server: ops["server.info"]({}, a),
      capabilities: allowedOps(a),
      access: describeAccess(a),
    },
  });
});

App.post("/v1/op/:op", (req, res) => {
  const a = res.locals.access as Access;
  const name = String(req.params.op);
  const op = Object.prototype.hasOwnProperty.call(ops, name) ? ops[name] : undefined;
  if (!op) return reply(res, 404, "unknown_op", `operation '${name}' is not supported`);
  const params: Params = req.body && typeof req.body === "object" && !Array.isArray(req.body) ? req.body : {};
  const logged = !READ_ONLY_OPS.has(name);
  const log = (ok: boolean, error?: string) => {
    if (logged) changeLog.write({ who: a.name, role: a.role, op: name, params, ok, error });
  };
  if (a.role === "tester" && !a.ops.has(name)) {
    log(false, "operation not allowed for this tester");
    return reply(res, 403, "forbidden", `this tester token may not use '${name}'`);
  }
  try {
    const result = op(params, a);
    log(true);
    res.json({ ok: true, result });
  } catch (err) {
    if (err instanceof StoreError) {
      log(false, err.message);
      const status = err.code === "not_found" ? 404 : err.code === "forbidden" ? 403 : 400;
      return reply(res, status, err.code, err.message);
    }
    log(false, "internal error");
    console.error(err);
    reply(res, 500, "server_error", "internal error; see the server log");
  }
});

export default { App, DefaultAPI: "/admin" };
