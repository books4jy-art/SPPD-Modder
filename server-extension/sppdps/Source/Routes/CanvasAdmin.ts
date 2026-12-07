/*
 * Canvas admin API, version 1 (see docs/ADMIN_API.md).
 *
 * SPPDPS (Source/Handlers/Server.ts) loads every file in Source/Routes (bin/Routes when built)
 * and mounts this one at /admin. Upstream SPPDPS has no Source/Routes folder: create it.
 * It is OFF unless CANVAS_ADMIN_TOKEN is set in .env or the testers file lists a tester.
 * By default it only answers requests from this computer; set CANVAS_ADMIN_ALLOW_REMOTE=true
 * to allow other machines (then use HTTPS or a private network).
 *
 * Tester tokens (Modules/CanvasAccess.ts) only reach their own player accounts and the
 * operations and amounts the operator chose. Every change request is written to the change log.
 */
import e, { NextFunction, Request, Response } from "express";
import { AccessControl, Access, ChangeLog, DEFAULT_LIMITS, describeAccess } from "../Modules/CanvasAccess";
import { getAdapter } from "../Modules/CanvasAdapter";
import { journalIds } from "../Modules/CanvasBridge";
import { DevRules, Energy, RULE_NAMES, StoreError } from "../Modules/CanvasStore";

const ADMIN_API_VERSION = 1;
const ALLOW_REMOTE = (process.env.CANVAS_ADMIN_ALLOW_REMOTE ?? "false") === "true";
const GAME_VERSION = process.env.CANVAS_GAME_VERSION ?? "5.4.2";

type Params = Record<string, unknown>;
type Op = (p: Params, access: Access) => unknown | Promise<unknown>;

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

const access = new AccessControl(process.env.CANVAS_ADMIN_TOKEN ?? "");
const changeLog = new ChangeLog();

/** The player id, after checking a tester token may use it. */
function playerId(p: Params, a: Access): string {
  const id = str(p, "player_id");
  if (a.role === "tester" && !a.players.has(id)) forbid(`this tester token cannot use player '${id}'`);
  return id;
}

const actor = (a: Access) => ({ name: a.name, role: a.role });

function rule(p: Params): keyof DevRules {
  const name = str(p, "rule");
  if (!(RULE_NAMES as readonly string[]).includes(name)) fail(`unknown rule '${name}'`);
  if (typeof p.value !== "boolean") fail("value must be true or false");
  return name as keyof DevRules;
}

// Parameter checks and tester limits are here; where the data lives is the adapter's business
// (Modules/CanvasAdapter.ts: standalone file or bridge to the server's own records).
const ops: Record<string, Op> = {
  "server.info": () => ({
    name: "SPPDPS", version: "dev", environment: process.env.ENVIRONMENT ?? "develop", game_version: GAME_VERSION,
    ...getAdapter().info(),
  }),
  "players.list": async (_p, a) =>
    (await getAdapter().listProfiles()).filter(pl => a.role === "admin" || a.players.has(pl.player_id)),
  "player.get": (p, a) => getAdapter().profile(playerId(p, a)),
  "player.create": p => getAdapter().createPlayer(str(p, "player_id"), typeof p.name === "string" ? p.name : "Test Player"),
  "cards.catalog": () => getAdapter().catalog(),

  "player.cards.get": (p, a) => getAdapter().cards(playerId(p, a)),
  "player.cards.set": (p, a) => {
    const id = playerId(p, a);
    const cardId = str(p, "card_id");
    if (p.remove === true) return getAdapter().setCard(id, { card_id: cardId, remove: true }, actor(a));
    // Check everything before changing anything.
    let level: number | undefined;
    let copies: number | undefined;
    if ("level" in p) level = atMost(int(p, "level", 1), limit(a, "max_card_level"), "card level");
    if ("copies" in p) copies = atMost(int(p, "copies"), limit(a, "max_card_copies"), "card copies");
    return getAdapter().setCard(id, { card_id: cardId, level, copies }, actor(a));
  },

  "player.decks.get": (p, a) => getAdapter().decks(playerId(p, a)),
  "player.decks.set": (p, a) => {
    const id = playerId(p, a);
    const deckId = str(p, "deck_id");
    const ids = p.card_ids;
    if (!Array.isArray(ids) || !ids.every(x => typeof x === "string")) fail("card_ids must be a list of card IDs");
    return getAdapter().setDeck(id, { deck_id: deckId, name: typeof p.name === "string" ? p.name : undefined, card_ids: ids as string[] }, actor(a));
  },

  "player.resources.get": (p, a) => getAdapter().resources(playerId(p, a)),
  "player.resources.set": async (p, a) => {
    const id = playerId(p, a);
    const resource = str(p, "resource");
    if (!(await getAdapter().resourceTypes()).includes(resource)) fail(`unknown resource '${resource}'`);
    let amount = int(p, "amount");
    if (a.role === "tester") {
      const own = a.limits.resource_limits?.[resource];
      amount = atMost(amount, own ?? limit(a, "max_resource_amount"), `'${resource}'`);
    }
    return getAdapter().setResource(id, resource, amount, actor(a));
  },

  "player.energy.get": (p, a) => getAdapter().energy(playerId(p, a)),
  "player.energy.set": async (p, a) => {
    const id = playerId(p, a);
    const current = await getAdapter().energy(id);
    const next: Partial<Energy> = {};
    for (const key of ["current", "max", "regen_seconds"] as const) {
      if (key in p) next[key] = int(p, key);
    }
    const merged = { ...current, ...next };
    atMost(merged.max, limit(a, "max_energy"), "maximum energy");
    atMost(merged.current, limit(a, "max_energy"), "current energy");
    if ("regen_seconds" in p && a.role === "tester") {
      const min = limit(a, "min_regen_seconds") ?? 0;
      if (merged.regen_seconds < min) forbid(`regeneration time cannot be below ${min} seconds for this tester token`);
      atMost(merged.regen_seconds, limit(a, "max_regen_seconds"), "regeneration time");
    }
    return getAdapter().setEnergy(id, next, actor(a));
  },

  // Development rules for one account only. Rules shown are the ones that apply to that player.
  "player.rules.get": (p, a) => getAdapter().playerRules(playerId(p, a)),
  "player.rules.set": (p, a) => getAdapter().setPlayerRule(playerId(p, a), rule(p), p.value as boolean, actor(a)),

  // Server-wide rules: admin token only.
  "server.rules.get": () => getAdapter().serverRules(),
  "server.rules.set": (p, a) => getAdapter().setServerRule(rule(p), p.value as boolean, actor(a)),
};

function allowedOps(a: Access): string[] {
  const supported = getAdapter().supportedOps();
  const names = Object.keys(ops).filter(n => supported.has(n));
  return (a.role === "admin" ? names : names.filter(n => a.ops.has(n))).sort();
}

function reply(res: Response, status: number, code: string, message: string, journal?: string[]) {
  res.status(status).json({ ok: false, error: { code, message }, ...(journal?.length ? { journal } : {}) });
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

App.get("/v1/capabilities", async (_req, res) => {
  const a = res.locals.access as Access;
  res.json({
    ok: true,
    result: {
      admin_api_version: ADMIN_API_VERSION,
      server: await ops["server.info"]({}, a),
      capabilities: allowedOps(a),
      access: describeAccess(a),
    },
  });
});

App.post("/v1/op/:op", async (req, res) => {
  const a = res.locals.access as Access;
  const name = String(req.params.op);
  const op = Object.prototype.hasOwnProperty.call(ops, name) && getAdapter().supportedOps().has(name) ? ops[name] : undefined;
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
  // Bridge journal ids of the changes this request made (or would have made, in a dry run).
  const journal: string[] = [];
  try {
    const result = await journalIds.run(journal, () => op(params, a));
    log(true);
    res.json({ ok: true, result, ...(journal.length ? { journal } : {}) });
  } catch (err) {
    if (err instanceof StoreError) {
      log(false, err.message);
      const status = err.code === "not_found" ? 404 : err.code === "forbidden" ? 403 : 400;
      return reply(res, status, err.code, err.message, journal);
    }
    log(false, "internal error");
    console.error(err);
    reply(res, 500, "server_error", "internal error; see the server log");
  }
});

// Note: SPPDPS parses JSON bodies for all routes before this router runs. A malformed body is
// answered by Express itself (HTTP 400, an HTML page; with a stack trace unless
// NODE_ENV=production). Express 5 does not pass that error into a mounted router, so this file
// cannot change it; Canvas never sends malformed bodies. See docs/COMPATIBILITY.md.

export default { App, DefaultAPI: "/admin" };
