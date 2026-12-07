/*
 * Control API of the MOCK environment, mounted at /mock/v1 next to the real admin route.
 * It exists only in the mock server (mock-env/server.ts), never in the SPPDPS extension.
 *
 * It needs the mock control token (printed by the server, written to <data dir>/mock-token.txt)
 * and only answers this computer. Tester tokens for the admin API are NOT accepted here.
 *
 *   GET  /mock/v1/state      accounts (storage and simulated client), bridge settings,
 *                            journal with client visibility, tester tokens, recent events
 *   POST /mock/v1/client     {player_id, action: login|logout|request|spend_coins|set_behaviour, amount?, behaviour?}
 *   POST /mock/v1/bridge     {mode?: read_only|dry_run|write, allow_online_writes?: boolean}
 *   POST /mock/v1/rollback   {change_id, force?}
 *   POST /mock/v1/testers    {action: add, name, players, allow?, limits?, expires?}  -> token (shown once)
 *                            {action: disable|enable|expire|remove|new_token, name}
 *   POST /mock/v1/reset      back to accounts.json; journal, change log and testers emptied
 */
import crypto from "crypto";
import fs from "fs";
import e, { NextFunction, Request, Response } from "express";
import { BRIDGE_MODES, BridgeAdapter, BridgeMode, JournalEntry, getAt, parsePath } from "../Source/Modules/CanvasBridge";
import {
  TESTER_GROUPS, TesterEntry, TesterLimits, hashToken, readTestersFile, writeTestersFile,
} from "../Source/Modules/CanvasAccess";
import { StoreError } from "../Source/Modules/CanvasStore";
import { BEHAVIOURS, BEHAVIOUR_TEXT, Behaviour, MockDatabase } from "./MockDatabase";

export const MOCK_NOTICE =
  "MOCK environment: fictional accounts in memory on this computer. Not a game server, not SPPDPS, " +
  "not connected to anything; nothing here reaches Phone Destroyer.";

export function mockTesterToken(): string {
  return "cvt_MOCK_" + crypto.randomBytes(18).toString("base64url");
}

export interface MockContext {
  db: MockDatabase;
  adapter: BridgeAdapter;
  controlToken: string;
  testersFile: string;
  changeLogFile: string;
  bridgePlayers: string[];
}

const OPERATOR = { name: "mock operator (control API)", role: "admin" };

function fail(message: string): never {
  throw new StoreError("bad_request", message);
}

function text(body: Record<string, unknown>, key: string): string {
  const v = body[key];
  if (typeof v !== "string" || !v) fail(`'${key}' must be non-empty text`);
  return v;
}

export function makeControlRouter(ctx: MockContext): e.Router {
  const router = e.Router();

  router.use((req: Request, res: Response, next: NextFunction) => {
    const ip = req.socket.remoteAddress ?? "";
    if (!["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(ip))
      return res.status(403).json({ ok: false, error: { code: "unauthorized", message: "the mock control API only answers this computer" } });
    const m = /^Bearer (.+)$/.exec(req.header("authorization") ?? "");
    const sent = Buffer.from(m ? m[1] : "");
    const want = Buffer.from(ctx.controlToken);
    if (sent.length !== want.length || !crypto.timingSafeEqual(sent, want))
      return res.status(401).json({ ok: false, error: { code: "unauthorized", message: "the mock control token is missing or wrong" } });
    next();
  });

  const handle = (fn: (body: Record<string, unknown>) => unknown | Promise<unknown>) =>
    async (req: Request, res: Response) => {
      const body = req.body && typeof req.body === "object" && !Array.isArray(req.body) ? req.body as Record<string, unknown> : {};
      try {
        res.json({ ok: true, result: await fn(body) });
      } catch (err) {
        if (err instanceof StoreError) {
          const status = err.code === "not_found" ? 404 : err.code === "forbidden" ? 403 : 400;
          return res.status(status).json({ ok: false, error: { code: err.code, message: err.message } });
        }
        console.error(err);
        res.status(500).json({ ok: false, error: { code: "server_error", message: String(err) } });
      }
    };

  const testers = (): TesterEntry[] => readTestersFile(ctx.testersFile).testers;
  const saveTesters = (list: TesterEntry[]) => writeTestersFile({ testers: list }, ctx.testersFile);
  const findTester = (list: TesterEntry[], name: string) => {
    const t = list.find(x => x.name === name);
    if (!t) throw new StoreError("not_found", `no tester '${name}'`);
    return t;
  };

  const journalView = (entries: JournalEntry[]) => {
    const rolledBack = new Set(entries.filter(x => x.phase === "rollback").map(x => x.rolls_back));
    // An "intent" line is only interesting if nothing followed it (the server stopped mid-change).
    const finished = new Set(entries.filter(x => x.phase !== "intent").map(x => x.id));
    return entries.filter(x => x.phase !== "intent" || !finished.has(x.id)).slice(-50).reverse().map(entry => ({
      ...entry,
      rolled_back: entry.phase === "applied" && rolledBack.has(entry.id),
      client: entry.phase === "applied" || entry.phase === "rollback"
        ? entry.changes.map(c => ({ path: c.path, ...ctx.db.visibility(entry.player_id, c.path, c.after) }))
        : [],
    }));
  };

  router.get("/state", handle(() => ({
    mock: true,
    notice: MOCK_NOTICE,
    disclaimer: "The three client behaviours are test models, not confirmed Phone Destroyer behaviour.",
    behaviours: BEHAVIOURS.map(b => ({ id: b, text: BEHAVIOUR_TEXT[b] })),
    bridge: {
      mode: ctx.adapter.config.mode,
      allow_online_writes: Boolean(ctx.adapter.config.allow_online_writes),
      players: ctx.bridgePlayers,
      backend: ctx.adapter.backend.describe(),
    },
    accounts: ctx.db.playerIds().map(id => ({
      player_id: id,
      in_bridge: ctx.bridgePlayers.includes(id),
      ...ctx.db.snapshot(id),
    })),
    journal: journalView(ctx.adapter.journal.entries()),
    testers: testers().map(t => ({
      name: t.name, players: t.players, allow: t.allow, enabled: t.enabled !== false,
      expires: t.expires ?? null, limits: t.limits ?? {},
    })),
    events: ctx.db.events.slice(-40).reverse(),
  })));

  router.post("/client", handle(body => {
    const id = text(body, "player_id");
    const action = text(body, "action");
    if (action === "login") ctx.db.login(id);
    else if (action === "logout") ctx.db.logout(id);
    else if (action === "request") ctx.db.request(id);
    else if (action === "spend_coins") ctx.db.spendCoins(id, body.amount as number);
    else if (action === "set_behaviour") ctx.db.setBehaviour(id, text(body, "behaviour") as Behaviour);
    else fail("action must be login, logout, request, spend_coins or set_behaviour");
    return ctx.db.snapshot(id);
  }));

  router.post("/bridge", handle(body => {
    if (body.mode !== undefined) {
      if (!BRIDGE_MODES.includes(body.mode as BridgeMode)) fail(`mode must be one of ${BRIDGE_MODES.join(", ")}`);
      ctx.adapter.config.mode = body.mode as BridgeMode;
    }
    if (body.allow_online_writes !== undefined) {
      if (typeof body.allow_online_writes !== "boolean") fail("allow_online_writes must be true or false");
      ctx.adapter.config.allow_online_writes = body.allow_online_writes;
    }
    return { mode: ctx.adapter.config.mode, allow_online_writes: Boolean(ctx.adapter.config.allow_online_writes) };
  }));

  router.post("/rollback", handle(async body => {
    const entry = await ctx.adapter.rollback(text(body, "change_id"), OPERATOR, body.force === true);
    return { ...entry, storage_now: Object.fromEntries(await Promise.all(entry.changes.map(async c =>
      [c.path, getAt(await ctx.db.load(entry.player_id), parsePath(c.path, "path"))]))) };
  }));

  router.post("/testers", handle(body => {
    const action = text(body, "action");
    const list = testers();
    const name = text(body, "name");
    if (action === "add") {
      if (list.some(t => t.name === name)) fail(`tester '${name}' already exists`);
      const players = body.players;
      if (!Array.isArray(players) || !players.length || !players.every(p => typeof p === "string")) fail("players must list player ids");
      const allow = body.allow === undefined ? Object.keys(TESTER_GROUPS) : body.allow;
      if (!Array.isArray(allow) || !allow.every(x => typeof x === "string")) fail("allow must be a list of groups or operations");
      if (body.expires !== undefined && (typeof body.expires !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(body.expires)))
        fail("expires must be YYYY-MM-DD");
      const token = mockTesterToken();
      list.push({
        name, token_sha256: hashToken(token), players: players as string[], allow: allow as string[],
        limits: (body.limits ?? {}) as TesterLimits, enabled: true,
        ...(body.expires ? { expires: body.expires as string } : {}), note: "mock environment",
      });
      saveTesters(list);
      return { name, token, notice: "shown once; this token only works with the mock server" };
    }
    const t = findTester(list, name);
    let token: string | undefined;
    if (action === "disable") t.enabled = false;
    else if (action === "enable") t.enabled = true;
    else if (action === "expire") t.expires = new Date(Date.now() - 2 * 86400_000).toISOString().slice(0, 10);
    else if (action === "new_token") { token = mockTesterToken(); t.token_sha256 = hashToken(token); }
    else if (action === "remove") list.splice(list.indexOf(t), 1);
    else fail("action must be add, disable, enable, expire, new_token or remove");
    saveTesters(list);
    return { name, action, ...(token ? { token } : {}) };
  }));

  router.post("/reset", handle(() => {
    ctx.db.reset();
    for (const f of [ctx.adapter.journal.file, ctx.changeLogFile]) fs.rmSync(f, { force: true });
    saveTesters([]);
    ctx.adapter.config.mode = "write";
    ctx.adapter.config.allow_online_writes = false;
    return { reset: true };
  }));

  return router;
}
