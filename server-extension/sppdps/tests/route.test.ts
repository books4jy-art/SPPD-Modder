/*
 * The admin API route over HTTP, mounted the way upstream SPPDPS mounts it (Source/Handlers/Server.ts:
 * JSON body parser for all routes, then each Routes file at its DefaultAPI). Covers both data sources.
 */
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import fs from "fs";
import os from "os";
import path from "path";
import type { AddressInfo } from "net";
import type { Server } from "http";
import { bridge } from "./helpers";

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "canvas-route-"));
process.env.CANVAS_ADMIN_TOKEN = "admin-token-for-tests-0123456789";
process.env.CANVAS_TESTERS_FILE = path.join(tmp, "testers.json");
process.env.CANVAS_CHANGE_LOG = path.join(tmp, "changes.log");
process.env.CANVAS_DATA_FILE = path.join(tmp, "world.json");

/* eslint-disable @typescript-eslint/no-require-imports */
const express = require("express");
const access = require("../Source/Modules/CanvasAccess");
const adapter = require("../Source/Modules/CanvasAdapter");
const route = require("../Source/Routes/CanvasAdmin").default;

const TESTER = "cvt_tester-token-for-tests-0123456789";
access.writeTestersFile({ testers: [{
  name: "alice", token_sha256: access.hashToken(TESTER), players: ["test-player-1"], allow: ["resources", "profile", "cards"],
  limits: { resource_limits: { coins: 5000 } },
}] });

let server: Server;
let base = "";

before(async () => {
  const app = express().use(express.json({ limit: "10mb" }));
  app.use(route.DefaultAPI, route.App);
  await new Promise<void>(ok => { server = app.listen(0, "127.0.0.1", () => ok()); });
  base = `http://127.0.0.1:${(server.address() as AddressInfo).port}/admin/v1`;
});
after(() => server.close());

async function call(op: string, params: unknown, token = process.env.CANVAS_ADMIN_TOKEN!, raw?: string) {
  const res = await fetch(`${base}/op/${op}`, {
    method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: raw ?? JSON.stringify(params),
  });
  return { status: res.status, body: await res.json() as any };
}

async function caps(token = process.env.CANVAS_ADMIN_TOKEN!) {
  const res = await fetch(`${base}/capabilities`, { headers: { Authorization: `Bearer ${token}` } });
  return (await res.json() as any).result;
}

test("standalone (default): all operations, and server.info says the game does not read it", async () => {
  adapter.setAdapter(undefined);
  const c = await caps();
  assert.equal(c.server.data_source, "standalone");
  assert.ok(c.capabilities.includes("server.rules.set"));
  const r = await call("player.resources.set", { player_id: "test-player-1", resource: "coins", amount: 7 });
  assert.equal(r.status, 200);
  assert.equal(r.body.result.coins, 7);
});

test("bridge: capabilities follow the mapping and the token", async () => {
  const { b } = bridge(c => { c.mode = "read_only"; });
  adapter.setAdapter(b);
  const admin = await caps();
  assert.equal(admin.server.data_source, "bridge");
  assert.equal(admin.server.bridge_mode, "read_only");
  assert.ok(admin.capabilities.includes("player.resources.get"));
  assert.ok(!admin.capabilities.includes("player.resources.set"));
  assert.ok(!admin.capabilities.includes("player.create"));
  const r = await call("player.resources.set", { player_id: "test-player-1", resource: "coins", amount: 1 });
  assert.equal(r.status, 404);
  assert.equal(r.body.error.code, "unknown_op");
  const tester = await caps(TESTER);
  assert.deepEqual(tester.capabilities, ["cards.catalog", "player.cards.get", "player.get", "player.resources.get", "players.list", "server.info"]);
});

test("bridge in write mode: tester limits apply before the record is touched", async () => {
  const { b, record } = bridge();
  adapter.setAdapter(b);
  const over = await call("player.resources.set", { player_id: "test-player-1", resource: "coins", amount: 6000 }, TESTER);
  assert.equal(over.status, 403);
  assert.equal(record("test-player-1").wallet.coins, 1200);
  const other = await call("player.resources.get", { player_id: "test-player-2" }, TESTER);
  assert.equal(other.status, 403);
  const ok = await call("player.resources.set", { player_id: "test-player-1", resource: "coins", amount: 4000 }, TESTER);
  assert.equal(ok.status, 200);
  assert.deepEqual(ok.body.result, { coins: 4000, cash: 50 });
  assert.equal(record("test-player-1").wallet.coins, 4000);
  const j = b.journal.entries().find(e => e.phase === "applied")!;
  assert.equal(j.who, "alice");
  const notAllowed = await call("player.energy.set", { player_id: "test-player-1", max: 5 }, TESTER);
  assert.equal(notAllowed.status, 403);
});

test("bridge errors keep the admin API format", async () => {
  const { b } = bridge();
  adapter.setAdapter(b);
  const missing = await call("player.resources.get", { player_id: "broken-player" });
  assert.equal(missing.status, 400);
  assert.match(missing.body.error.message, /not a whole number/);
  const dry = bridge(c => { c.mode = "dry_run"; });
  adapter.setAdapter(dry.b);
  const d = await call("player.resources.set", { player_id: "test-player-1", resource: "coins", amount: 9 });
  assert.equal(d.status, 403);
  assert.match(d.body.error.message, /^Dry run/);
});

test("a malformed body is refused with 400 before the route runs (upstream behaviour)", async () => {
  const { b, record } = bridge();
  adapter.setAdapter(b);
  const res = await fetch(`${base}/op/player.resources.set`, {
    method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${process.env.CANVAS_ADMIN_TOKEN}` },
    body: '{"player_id": "test-player-1", "resource": "coins", "amount": 1',
  });
  assert.equal(res.status, 400);
  assert.equal(record("test-player-1").wallet.coins, 1200);
  assert.equal(b.journal.entries().length, 0);
});

test("wrong token: 401 and nothing changes", async () => {
  const { b, record } = bridge();
  adapter.setAdapter(b);
  const r = await call("player.resources.set", { player_id: "test-player-1", resource: "coins", amount: 1 }, "sbx_local-sandbox-token");
  assert.equal(r.status, 401);
  assert.equal(record("test-player-1").wallet.coins, 1200);
  adapter.setAdapter(undefined);
});
