/* The mock database and its simulated clients (mock-env/MockDatabase.ts), and journal ids. */
import assert from "node:assert/strict";
import path from "node:path";
import { test } from "node:test";
import { BridgeAdapter, checkBridgeConfig, journalIds } from "../Source/Modules/CanvasBridge";
import { MockDatabase, readAccounts } from "../mock-env/MockDatabase";
import { OPERATOR, rejectsWith } from "./helpers";
import fs from "node:fs";
import os from "node:os";

const ENV = path.join(__dirname, "..", "mock-env");

function setup() {
  const db = new MockDatabase(readAccounts(path.join(ENV, "accounts.json")));
  const raw = JSON.parse(fs.readFileSync(path.join(ENV, "bridge.json"), "utf-8"));
  raw.players = ["mock-alice", "mock-bob", "mock-carol"];
  raw.backend = { type: "module", path: "(memory)" };
  raw.catalog_file = path.join(ENV, raw.catalog_file);
  raw.journal_file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "mock-env-")), "journal.jsonl");
  const b = new BridgeAdapter(checkBridgeConfig(raw), db);
  return { db, b };
}

test("accounts are fictional and marked as mock", async () => {
  const { db } = setup();
  for (const id of db.playerIds()) {
    assert.ok(id.startsWith("mock-"));
    assert.equal((await db.load(id))!._mock, true);
  }
  await rejectsWith(db.update("mock-alice", r => { delete r._mock; }), "forbidden", /_mock marker/);
});

test("the bridge reads and writes the mock layout, and returns journal ids", async () => {
  const { db, b } = setup();
  assert.deepEqual(await b.resources("mock-alice"), { coins: 1200, cash: 50, pvp_tickets: 4 });
  const ids: string[] = [];
  await journalIds.run(ids, () => b.setResource("mock-alice", "coins", 1300, OPERATOR));
  assert.equal(ids.length, 1);
  assert.equal(((await db.load("mock-alice"))!.wallet as Record<string, number>).coins, 1300);
  assert.deepEqual(b.journal.entries().filter(e => e.phase === "applied").map(e => e.id), ids);
  await rejectsWith(b.resources("mock-dave"), "not_found", /players list/);
});

test("writes are refused while a simulated client is logged in, unless allowed", async () => {
  const { db, b } = setup();
  db.login("mock-bob");
  await rejectsWith(b.setResource("mock-bob", "coins", 1, OPERATOR), "forbidden", /game session/);
  b.config.allow_online_writes = true;
  await b.setResource("mock-bob", "coins", 1, OPERATOR);
});

test("client behaviours decide when a stored change becomes visible", async () => {
  const { db, b } = setup();
  b.config.allow_online_writes = true;

  db.login("mock-alice"); // per_request
  await b.setResource("mock-alice", "coins", 1500, OPERATOR);
  assert.equal(db.visibility("mock-alice", "wallet.coins", 1500).state, "next_request");
  db.request("mock-alice");
  assert.equal(db.visibility("mock-alice", "wallet.coins", 1500).state, "visible");

  db.login("mock-bob"); // login
  await b.setResource("mock-bob", "coins", 500, OPERATOR);
  db.request("mock-bob");
  assert.equal(db.visibility("mock-bob", "wallet.coins", 500).state, "next_login");
  db.logout("mock-bob");
  assert.equal(db.visibility("mock-bob", "wallet.coins", 500).state, "next_login");
  db.login("mock-bob");
  assert.equal(db.visibility("mock-bob", "wallet.coins", 500).state, "visible");

  db.login("mock-carol"); // session_cache: the lost update
  db.spendCoins("mock-carol", 100);
  await b.setResource("mock-carol", "coins", 20000, OPERATOR);
  assert.equal(db.visibility("mock-carol", "wallet.coins", 20000).state, "will_be_overwritten");
  db.logout("mock-carol");
  assert.equal(((await db.load("mock-carol"))!.wallet as Record<string, number>).coins, 8900);
  assert.equal(db.visibility("mock-carol", "wallet.coins", 20000).state, "not_stored");
});

test("reset puts the accounts back and logs clients out", async () => {
  const { db, b } = setup();
  await b.setResource("mock-alice", "coins", 1, OPERATOR);
  db.login("mock-alice");
  db.reset();
  assert.equal(await db.isOnline("mock-alice"), false);
  assert.equal(((await db.load("mock-alice"))!.wallet as Record<string, number>).coins, 1200);
});
