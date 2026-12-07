/* The player-data bridge on mock records: reading, modes, safety checks, journal, rollback. */
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "fs";
import path from "path";
import { checkBridgeConfig, JsonRecord, RecordBackend } from "../Source/Modules/CanvasBridge";
import { check } from "../Source/Tools/CanvasBridgeTool";
import { bridge, OPERATOR, rejectsWith } from "./helpers";

const P1 = "test-player-1";

const strip = (rec: any) => { const r = structuredClone(rec); return r; };

test("config: refuses unsafe or incomplete mappings", () => {
  const base = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "mock", "canvas-bridge.mock.json"), "utf-8"));
  const bad = (edit: (c: any) => void, msg: RegExp) => {
    const c = structuredClone(base); edit(c);
    assert.throws(() => checkBridgeConfig(c), msg);
  };
  checkBridgeConfig(base);
  bad(c => { c.players = []; }, /at least one test account/);
  bad(c => { c.players = ["../etc"]; }, /not allowed/);
  bad(c => { c.mode = "yolo"; }, /mode must be/);
  bad(c => { c.fields.resources.coins.path = "wallet.__proto__"; }, /not a usable path/);
  bad(c => { c.fields.resources.coins.path = "wallet..coins"; }, /not a usable path/);
  bad(c => { delete c.fields.energy.max; }, /energy.max is missing/);
  bad(c => { c.fields.cards.shape = "tree"; }, /shape must be list or map/);
  bad(c => { c.backend = { type: "http" }; }, /backend.type/);
  bad(c => { c.bridge_version = 2; }, /bridge_version/);
});

test("reads the mapped fields of a nested record", async () => {
  const { b } = bridge();
  assert.deepEqual(await b.resources(P1), { coins: 1200, cash: 50 });
  assert.deepEqual(await b.energy(P1), { current: 8, max: 10, regen_seconds: 3 });
  assert.deepEqual((await b.cards(P1)).map(c => [c.card_id, c.level, c.copies]),
    [["c_stan", 2, 5], ["c_kyle", 1, 1], ["c_fireball", 3, 9]]);
  assert.deepEqual(await b.decks(P1), [{ deck_id: "main", name: "Main deck", card_ids: ["c_stan", "c_kyle"] }]);
  const prof = await b.profile(P1);
  assert.equal(prof.name, "Mock Tester");
  assert.equal(prof.level, 3);
  assert.equal((await b.catalog()).length, 4);
});

test("only listed test accounts are visible", async () => {
  const { b, record } = bridge();
  const before = record("test-player-2");
  await rejectsWith(b.resources("test-player-2"), "not_found", /not available through the bridge/);
  await rejectsWith(b.setResource("test-player-2", "coins", 1, OPERATOR), "not_found");
  assert.deepEqual(record("test-player-2"), before);
  assert.deepEqual((await b.listProfiles()).map(p => p.player_id), [P1, "broken-player"]);
});

test("never guesses: missing fields and wrong types are errors", async () => {
  const { b, record } = bridge();
  await rejectsWith(b.resources("broken-player"), "bad_request", /not a whole number/);
  await rejectsWith(b.energy("broken-player"), "bad_request", /no field 'energyState.max'/);
  const before = record("broken-player");
  await rejectsWith(b.setResource("broken-player", "coins", 5, OPERATOR), "bad_request");
  assert.deepEqual(record("broken-player"), before, "nothing written, no field created");
});

test("read_only: only read operations are offered and writes are refused", async () => {
  const { b, record } = bridge(c => { c.mode = "read_only"; });
  const ops = b.supportedOps();
  assert.ok(ops.has("player.resources.get") && ops.has("player.cards.get"));
  for (const op of ["player.resources.set", "player.energy.set", "player.cards.set", "player.decks.set", "player.create",
    "player.rules.set", "server.rules.set"]) assert.ok(!ops.has(op), op);
  const before = record(P1);
  await rejectsWith(b.setResource(P1, "coins", 5, OPERATOR), "forbidden", /read-only/);
  assert.deepEqual(record(P1), before);
});

test("dry_run: says what would change, changes nothing, journals it", async () => {
  const { b, record } = bridge(c => { c.mode = "dry_run"; });
  const before = record(P1);
  await rejectsWith(b.setResource(P1, "coins", 1500, OPERATOR), "forbidden", /Dry run.*wallet\.coins: 1200 → 1500/);
  assert.deepEqual(record(P1), before);
  const j = b.journal.entries();
  assert.equal(j.length, 1);
  assert.equal(j[0].phase, "dry_run");
});

test("write: changes exactly one value and journals before/after", async () => {
  const { b, record } = bridge();
  const before = record(P1);
  assert.deepEqual(await b.setResource(P1, "coins", 1500, OPERATOR), { coins: 1500, cash: 50 });
  const after = record(P1);
  assert.equal(after.wallet.coins, 1500);
  const expected = strip(before); expected.wallet.coins = 1500;
  assert.deepEqual(after, expected, "every other field is untouched");
  const j = b.journal.entries();
  assert.deepEqual(j.map(e => e.phase), ["intent", "applied"]);
  assert.deepEqual(j[1].changes, [{ path: "wallet.coins", before: 1200, after: 1500 }]);
  assert.equal(j[1].who, "test");
});

test("limits from the mapping and read-only fields", async () => {
  const { b, record } = bridge();
  await rejectsWith(b.setResource(P1, "coins", 2_000_000, OPERATOR), "bad_request", /above 1000000/);
  await rejectsWith(b.setResource(P1, "cash", 10, OPERATOR), "forbidden", /read-only/);
  await rejectsWith(b.setResource(P1, "gems", 10, OPERATOR), "bad_request", /unknown resource/);
  await rejectsWith(b.setEnergy(P1, { max: 50 }, OPERATOR), "bad_request", /above 20/);
  assert.equal(record(P1).wallet.coins, 1200);
});

test("energy, cards and decks: change existing entries only", async () => {
  const { b, record } = bridge();
  assert.deepEqual(await b.setEnergy(P1, { max: 12, regen_seconds: 2 }, OPERATOR), { current: 8, max: 12, regen_seconds: 2 });
  assert.deepEqual(await b.setCard(P1, { card_id: "c_kyle", level: 4 }, OPERATOR), { card_id: "c_kyle", level: 4, copies: 1 });
  assert.equal(record(P1).collection[1].obtainedAt, "2026-01-03", "other card fields are kept");
  await rejectsWith(b.setCard(P1, { card_id: "c_fireball", level: 6 }, OPERATOR), "bad_request", /between 1 and 5/);
  await rejectsWith(b.setCard(P1, { card_id: "c_unowned", level: 2 }, OPERATOR), "forbidden", /adding cards is off/);
  await rejectsWith(b.setCard(P1, { card_id: "c_stan", remove: true }, OPERATOR), "forbidden");
  await rejectsWith(b.setCard(P1, { card_id: "nope", level: 2 }, OPERATOR), "not_found");
  const deck = await b.setDeck(P1, { deck_id: "main", card_ids: ["c_fireball", "c_stan"] }, OPERATOR);
  assert.deepEqual(deck.card_ids, ["c_fireball", "c_stan"]);
  assert.equal(record(P1).decks.main.favorite, true);
  await rejectsWith(b.setDeck(P1, { deck_id: "main", card_ids: ["c_unowned"] }, OPERATOR), "bad_request", /does not own/);
  await rejectsWith(b.setDeck(P1, { deck_id: "new", card_ids: ["c_stan"] }, OPERATOR), "forbidden", /adding decks is off/);
});

test("never creates accounts and does not offer development rules", async () => {
  const { b } = bridge();
  await rejectsWith(b.createPlayer(), "forbidden");
  await rejectsWith(b.serverRules(), "not_found");
});

test("rollback restores, refuses twice, and detects later changes", async () => {
  const { b, record } = bridge();
  await b.setResource(P1, "coins", 1500, OPERATOR);
  const first = b.journal.entries().find(e => e.phase === "applied")!;
  await b.setResource(P1, "coins", 1600, OPERATOR);
  // The value changed again after the first change: refuse unless forced.
  await rejectsWith(b.rollback(first.id, OPERATOR), "bad_request", /changed since/);
  assert.equal(record(P1).wallet.coins, 1600);
  const second = b.journal.entries().filter(e => e.phase === "applied")[1];
  await b.rollback(second.id, OPERATOR);
  assert.equal(record(P1).wallet.coins, 1500);
  await rejectsWith(b.rollback(second.id, OPERATOR), "bad_request", /already rolled back/);
  await b.rollback(first.id, OPERATOR);
  assert.equal(record(P1).wallet.coins, 1200);
  const phases = b.journal.entries().map(e => e.phase);
  assert.ok(phases.includes("rollback_failed") && phases.filter(p => p === "rollback").length === 2);
});

test("rollback of a card change restores the whole entry", async () => {
  const { b, record } = bridge();
  const before = record(P1);
  await b.setCard(P1, { card_id: "c_stan", level: 6, copies: 1 }, OPERATOR);
  const id = b.journal.entries().find(e => e.phase === "applied")!.id;
  await b.rollback(id, OPERATOR);
  assert.deepEqual(record(P1), before);
});

class FakeBackend implements RecordBackend {
  online = false;
  failNextUpdate = false;
  constructor(public records: Record<string, JsonRecord>) {}
  describe() { return "in-memory fake"; }
  async load(id: string) { return this.records[id] ? structuredClone(this.records[id]) : undefined; }
  async update(id: string, change: (r: JsonRecord) => void) {
    const copy = structuredClone(this.records[id]);
    change(copy);
    if (this.failNextUpdate) { this.failNextUpdate = false; throw new Error("database is down"); }
    this.records[id] = copy;
  }
  async isOnline() { return this.online; }
}

test("a custom backend: online players and failed saves", async () => {
  const { b: fromFile, dir } = bridge();
  const fake = new FakeBackend({ [P1]: JSON.parse(fs.readFileSync(path.join(dir, "records", P1 + ".json"), "utf-8")) });
  const { BridgeAdapter } = await import("../Source/Modules/CanvasBridge");
  const b = new BridgeAdapter(fromFile.config, fake);
  fake.online = true;
  await rejectsWith(b.setResource(P1, "coins", 5, OPERATOR), "forbidden", /game session/);
  fake.online = false;
  fake.failNextUpdate = true;
  await assert.rejects(b.setResource(P1, "coins", 5, OPERATOR), /database is down/);
  assert.equal((fake.records[P1] as any).wallet.coins, 1200);
  assert.deepEqual(b.journal.entries().map(e => e.phase), ["intent", "failed"]);
  await b.setResource(P1, "coins", 5, OPERATOR);
  assert.equal((fake.records[P1] as any).wallet.coins, 5);
});

test("the check tool reports missing fields without writing", async () => {
  const { b, record } = bridge();
  const before = [record(P1), record("broken-player")];
  const lines: string[] = [];
  const ok = await check(b, l => lines.push(l));
  assert.equal(ok, false);
  const text = lines.join("\n");
  assert.match(text, /MISSING resources.cash/);
  assert.match(text, /PROBLEM resources: .*not a whole number/);
  assert.deepEqual([record(P1), record("broken-player")], before);
  const { b: good } = bridge(c => { c.players = [P1]; });
  assert.equal(await check(good, () => undefined), true);
});
