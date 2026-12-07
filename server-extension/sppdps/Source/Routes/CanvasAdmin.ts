/*
 * Canvas admin API, version 1 (see PhoneDestroyerCanvas/docs/ADMIN_API.md).
 *
 * SPPDPS loads this file automatically from Source/Routes and mounts it at /admin.
 * It is OFF unless the environment variable CANVAS_ADMIN_TOKEN is set (in .env).
 * By default it only answers requests from this computer; set CANVAS_ADMIN_ALLOW_REMOTE=true
 * to allow other machines (then use HTTPS or a private network).
 */
import e, { NextFunction, Request, Response } from "express";
import crypto from "crypto";
import { getPlayerStore, Player, StoreError } from "../Modules/CanvasStore";

const ADMIN_API_VERSION = 1;
const TOKEN = process.env.CANVAS_ADMIN_TOKEN ?? "";
const ALLOW_REMOTE = (process.env.CANVAS_ADMIN_ALLOW_REMOTE ?? "false") === "true";
const GAME_VERSION = process.env.CANVAS_GAME_VERSION ?? "5.4.2";

type Params = Record<string, unknown>;
type Op = (p: Params) => unknown;

function fail(message: string): never {
  throw new StoreError("bad_request", message);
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

const store = getPlayerStore();
const player = (p: Params): Player => store.player(str(p, "player_id"));

const ops: Record<string, Op> = {
  "server.info": () => ({ name: "SPPDPS", version: "dev", environment: process.env.ENVIRONMENT ?? "develop", game_version: GAME_VERSION }),
  "players.list": () => Object.values(store.world().players).map(pl => pl.profile),
  "player.get": p => player(p).profile,
  "player.create": p => store.createPlayer(str(p, "player_id"), typeof p.name === "string" ? p.name : "Test Player").profile,
  "cards.catalog": () => store.world().card_catalog,

  "player.cards.get": p => player(p).cards,
  "player.cards.set": p => {
    const pl = player(p);
    const cardId = str(p, "card_id");
    const def = store.world().card_catalog.find(c => c.card_id === cardId);
    if (!def) throw new StoreError("not_found", `no card '${cardId}' in the catalogue`);
    let entry = pl.cards.find(c => c.card_id === cardId);
    if (p.remove === true) {
      pl.cards = pl.cards.filter(c => c.card_id !== cardId);
      store.save();
      return { card_id: cardId, removed: true };
    }
    if (!entry) {
      entry = { card_id: cardId, level: 1, copies: 0 };
      pl.cards.push(entry);
    }
    if ("level" in p) {
      const level = int(p, "level", 1);
      if (level > def.max_level) fail(`level must be between 1 and ${def.max_level}`);
      entry.level = level;
    }
    if ("copies" in p) entry.copies = int(p, "copies");
    store.save();
    return entry;
  },

  "player.decks.get": p => player(p).decks,
  "player.decks.set": p => {
    const pl = player(p);
    const deckId = str(p, "deck_id");
    const ids = p.card_ids;
    if (!Array.isArray(ids) || !ids.every(x => typeof x === "string")) fail("card_ids must be a list of card IDs");
    const known = new Set(store.world().card_catalog.map(c => c.card_id));
    const unknown = ids.filter(id => !known.has(id));
    if (unknown.length) fail(`unknown card ids: ${unknown.join(", ")}`);
    if (!store.world().rules.allow_any_card_in_decks) {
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

  "player.resources.get": p => {
    const pl = player(p);
    for (const r of store.world().resource_types) pl.resources[r] ??= 0;
    return pl.resources;
  },
  "player.resources.set": p => {
    const pl = player(p);
    const resource = str(p, "resource");
    if (!store.world().resource_types.includes(resource)) fail(`unknown resource '${resource}'`);
    pl.resources[resource] = int(p, "amount");
    store.save();
    return pl.resources;
  },

  "player.energy.get": p => player(p).energy,
  "player.energy.set": p => {
    const energy = player(p).energy;
    for (const key of ["current", "max", "regen_seconds"] as const) {
      if (key in p) energy[key] = int(p, key);
    }
    store.save();
    return energy;
  },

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

function reply(res: Response, status: number, code: string, message: string) {
  res.status(status).json({ ok: false, error: { code, message } });
}

function guard(req: Request, res: Response, next: NextFunction) {
  if (!TOKEN) return reply(res, 404, "not_found", "the admin API is switched off (set CANVAS_ADMIN_TOKEN)");
  const ip = req.socket.remoteAddress ?? "";
  if (!ALLOW_REMOTE && !["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(ip))
    return reply(res, 403, "unauthorized", "the admin API only accepts requests from this computer");
  const sent = Buffer.from(req.header("authorization") ?? "");
  const want = Buffer.from("Bearer " + TOKEN);
  if (sent.length !== want.length || !crypto.timingSafeEqual(sent, want))
    return reply(res, 401, "unauthorized", "missing or wrong admin token");
  next();
}

const App = e.Router();
App.use(guard);

App.get("/v1/capabilities", (_req, res) => {
  res.json({
    ok: true,
    result: { admin_api_version: ADMIN_API_VERSION, server: ops["server.info"]({}), capabilities: Object.keys(ops).sort() },
  });
});

App.post("/v1/op/:op", (req, res) => {
  const name = String(req.params.op);
  const op = Object.prototype.hasOwnProperty.call(ops, name) ? ops[name] : undefined;
  if (!op) return reply(res, 404, "unknown_op", `operation '${name}' is not supported`);
  const params: Params = req.body && typeof req.body === "object" && !Array.isArray(req.body) ? req.body : {};
  try {
    res.json({ ok: true, result: op(params) });
  } catch (err) {
    if (err instanceof StoreError) return reply(res, err.code === "not_found" ? 404 : 400, err.code, err.message);
    console.error(err);
    reply(res, 500, "server_error", "internal error; see the server log");
  }
});

export default { App, DefaultAPI: "/admin" };
