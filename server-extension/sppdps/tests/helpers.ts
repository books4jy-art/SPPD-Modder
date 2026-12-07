/* Test helpers: every test works on a fresh temporary copy of the mock records. */
import fs from "fs";
import os from "os";
import path from "path";
import { BridgeAdapter, BridgeConfig, loadBridgeConfig } from "../Source/Modules/CanvasBridge";

export const MOCK_DIR = path.join(__dirname, "..", "mock");

export function tempMock(): string {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "canvas-bridge-"));
  fs.cpSync(MOCK_DIR, dir, { recursive: true });
  return dir;
}

/** A bridge on a temporary copy, with optional changes to the mock config. */
export function bridge(edit?: (c: BridgeConfig) => void): { b: BridgeAdapter; dir: string; record: (id: string) => any } {
  const dir = tempMock();
  const file = path.join(dir, "canvas-bridge.mock.json");
  if (edit) {
    const raw = JSON.parse(fs.readFileSync(file, "utf-8"));
    edit(raw);
    fs.writeFileSync(file, JSON.stringify(raw));
  }
  const b = new BridgeAdapter(loadBridgeConfig(file));
  const record = (id: string) => JSON.parse(fs.readFileSync(path.join(dir, "records", id + ".json"), "utf-8"));
  return { b, dir, record };
}

export const OPERATOR = { name: "test", role: "admin" };

/** Like assert.rejects, but also checks the StoreError code. */
export async function rejectsWith(p: Promise<unknown>, code: string, text?: RegExp): Promise<Error> {
  try {
    await p;
  } catch (err) {
    const e = err as Error & { code?: string };
    if (e.code !== code) throw new Error(`expected code ${code}, got ${e.code}: ${e.message}`);
    if (text && !text.test(e.message)) throw new Error(`message '${e.message}' does not match ${text}`);
    return e;
  }
  throw new Error(`expected a ${code} error`);
}
