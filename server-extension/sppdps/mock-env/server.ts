/*
 * SPPD Modder MOCK environment: a local server for trying the whole Canvas integration without a
 * real server, real accounts or an operator.
 *
 *   npm run mock-env                       (from server-extension/sppdps)
 *   MOCK_PORT=8790 MOCK_DATA_DIR=./mock-data npm run mock-env
 *
 * What it is:
 *  - the extension's real admin route (Source/Routes/CanvasAdmin.ts) at /admin, with the real
 *    token checks and tester limits, and the real bridge (Source/Modules/CanvasBridge.ts) in front
 *    of an in-memory database of FICTIONAL accounts (MockDatabase.ts);
 *  - a control API at /mock/v1 (MockControl.ts) to drive simulated game clients, switch bridge
 *    modes, manage tester tokens and roll back changes.
 *
 * What it is not: a game server. It cannot serve Phone Destroyer, it has no game endpoints, it
 * never contacts another server, and it only listens on 127.0.0.1. server.info says "mock".
 *
 * Prints "PORT <n>" and "TOKEN <token>" (the mock admin/control token) when ready.
 */
/* eslint-disable @typescript-eslint/no-require-imports */
import crypto from "crypto";
import fs from "fs";
import os from "os";
import path from "path";
import type { BridgeConfig } from "../Source/Modules/CanvasBridge";

const HERE = __dirname;
const dataDir = path.resolve(process.env.MOCK_DATA_DIR ?? fs.mkdtempSync(path.join(os.tmpdir(), "sppd-modder-mock-")));
fs.mkdirSync(dataDir, { recursive: true });
const token = process.env.MOCK_TOKEN ?? "mock_" + crypto.randomBytes(18).toString("base64url");
if (!token.startsWith("mock_")) throw new Error("MOCK_TOKEN must start with 'mock_' so it cannot be mistaken for a real token");

// The route reads these when it is loaded. Remote access is forced off.
process.env.CANVAS_ADMIN_TOKEN = token;
process.env.CANVAS_ADMIN_ALLOW_REMOTE = "false";
process.env.CANVAS_TESTERS_FILE = path.join(dataDir, "testers.json");
process.env.CANVAS_CHANGE_LOG = path.join(dataDir, "changes.log");
process.env.CANVAS_GAME_VERSION = "none (mock)";
process.env.ENVIRONMENT = "mock";
delete process.env.CANVAS_BRIDGE_CONFIG;

const express = require("express");
const { BridgeAdapter, checkBridgeConfig } = require("../Source/Modules/CanvasBridge") as typeof import("../Source/Modules/CanvasBridge");
const { setAdapter } = require("../Source/Modules/CanvasAdapter");
const { MockDatabase, readAccounts } = require("./MockDatabase");
const { MOCK_NOTICE, makeControlRouter } = require("./MockControl");

const accounts = readAccounts(path.join(HERE, "accounts.json"));
const db = new MockDatabase(accounts);

const raw = JSON.parse(fs.readFileSync(path.join(HERE, "bridge.json"), "utf-8"));
raw.players = [...accounts.bridge_players];
raw.backend = { type: "module", path: "(in-memory mock database)" };
raw.catalog_file = path.join(HERE, raw.catalog_file);
raw.journal_file = path.join(dataDir, "bridge-journal.jsonl");
const config: BridgeConfig = checkBridgeConfig(raw);

/** The real bridge, labelled as a mock everywhere Canvas shows server information. */
class MockBridgeAdapter extends BridgeAdapter {
  info(): Record<string, unknown> {
    return {
      ...super.info(),
      name: "SPPD Modder MOCK environment (not a game server)",
      version: "mock",
      environment: "mock",
      game_version: "none (mock)",
      mock: true,
      mock_notice: MOCK_NOTICE,
    };
  }
}

const adapter = new MockBridgeAdapter(config, db);
setAdapter(adapter);
const route = require("../Source/Routes/CanvasAdmin").default;

const app = express().use(express.json({ limit: "1mb" }));
app.use(route.DefaultAPI, route.App);
app.use("/mock/v1", makeControlRouter({
  db, adapter, controlToken: token,
  testersFile: process.env.CANVAS_TESTERS_FILE, changeLogFile: process.env.CANVAS_CHANGE_LOG,
  bridgePlayers: [...accounts.bridge_players],
}));
app.use((_req: unknown, res: { status: (n: number) => { json: (b: unknown) => void } }) =>
  res.status(404).json({ ok: false, error: { code: "not_found", message: "the mock environment has no such path (it has no game endpoints)" } }));

fs.writeFileSync(path.join(dataDir, "mock-token.txt"), token + "\n", { mode: 0o600 });
const server = app.listen(Number(process.env.MOCK_PORT ?? 0), "127.0.0.1", () => {
  console.log(MOCK_NOTICE);
  console.log(`DATA ${dataDir}`);
  console.log(`PORT ${server.address().port}`);
  console.log(`TOKEN ${token}`);
});
