/*
 * MOCK player database for the SPPD Modder integration simulator.
 *
 * Everything here is FICTIONAL: the accounts, the cards and the record layout were made up for
 * testing (see accounts.json). The layout is NOT the game's or SPPDPS's format: upstream SPPDPS
 * stores no player records, so nobody knows that format yet. The bridge reaches these records
 * through bridge.json, exactly as it would reach an operator's real records.
 *
 * It also simulates a game client per account, with one of three refresh behaviours. These are
 * models for testing Canvas's status reporting. They are NOT a description of how Phone
 * Destroyer behaves; that is unknown (docs/OPERATOR_QUESTIONS.md).
 *
 *   login          the client loads the record when the player logs in and never re-reads it
 *   per_request    the client re-reads the record on every request it makes (refresh)
 *   session_cache  the client loads at login, changes its own copy while playing, and writes
 *                  the whole copy back at logout (overwriting anything changed meanwhile)
 *
 * No network access of any kind happens here.
 */
import fs from "fs";
import type { JsonRecord, RecordBackend } from "../Source/Modules/CanvasBridge";
import { StoreError } from "../Source/Modules/CanvasStore";

export type Behaviour = "login" | "per_request" | "session_cache";
export const BEHAVIOURS: Behaviour[] = ["login", "per_request", "session_cache"];

export const BEHAVIOUR_TEXT: Record<Behaviour, string> = {
  login: "loads data at login only",
  per_request: "re-reads data on every request",
  session_cache: "caches data for the session and writes it back at logout",
};

export interface MockAccount {
  player_id: string;
  name: string;
  level: number;
  behaviour: Behaviour;
  coins: number;
  cash: number;
  tickets: number;
  energy: { current: number; max: number; regen_seconds: number };
  cards: Array<{ card_id: string; level: number; copies: number }>;
  decks: Array<{ deck_id: string; name: string; cards: string[] }>;
}

export interface AccountsFile {
  _mock: true;
  _notice: string;
  accounts: MockAccount[];
  bridge_players: string[];
}

interface Session {
  behaviour: Behaviour;
  since: string;
  /** What the simulated client shows. */
  view: JsonRecord;
  /** When the client last read storage. */
  read_at: string;
  requests: number;
  /** session_cache: the client changed its copy and will write it back at logout. */
  dirty: boolean;
}

export interface MockEvent { time: string; player_id: string; what: string; }

const clone = <T>(v: T): T => structuredClone(v);

export function readAccounts(file: string): AccountsFile {
  const data = JSON.parse(fs.readFileSync(file, "utf-8")) as AccountsFile;
  if (data?._mock !== true || !Array.isArray(data.accounts))
    throw new Error(`${file} is not a mock accounts file (it must say "_mock": true)`);
  for (const a of data.accounts) {
    if (!a.player_id.startsWith("mock-")) throw new Error(`mock account ids must start with 'mock-' (got '${a.player_id}')`);
    if (!BEHAVIOURS.includes(a.behaviour)) throw new Error(`${a.player_id}: unknown behaviour '${a.behaviour}'`);
  }
  return data;
}

/** Builds a record in the mock layout that bridge.json maps. */
export function toRecord(a: MockAccount): JsonRecord {
  return {
    _mock: true,
    account: { id: a.player_id, displayName: a.name, pvpLevel: a.level },
    wallet: { coins: a.coins, cash: a.cash, tickets: a.tickets },
    energyState: { current: a.energy.current, max: a.energy.max, regenSeconds: a.energy.regen_seconds },
    collection: a.cards.map(c => ({ cardId: c.card_id, lvl: c.level, count: c.copies })),
    decks: Object.fromEntries(a.decks.map(d => [d.deck_id, { title: d.name, cards: [...d.cards] }])),
  };
}

export class MockDatabase implements RecordBackend {
  private records = new Map<string, JsonRecord>();
  private behaviours = new Map<string, Behaviour>();
  private sessions = new Map<string, Session>();
  private queue = new Map<string, Promise<void>>();
  readonly events: MockEvent[] = [];

  constructor(private accounts: AccountsFile) {
    this.reset();
  }

  reset(): void {
    this.records.clear();
    this.sessions.clear();
    this.behaviours.clear();
    this.events.length = 0;
    for (const a of this.accounts.accounts) {
      this.records.set(a.player_id, toRecord(a));
      this.behaviours.set(a.player_id, a.behaviour);
    }
  }

  private event(playerId: string, what: string): void {
    this.events.push({ time: new Date().toISOString(), player_id: playerId, what });
    if (this.events.length > 200) this.events.splice(0, this.events.length - 200);
  }

  playerIds(): string[] {
    return [...this.records.keys()];
  }

  // --- RecordBackend (what the bridge uses) ---

  describe(): string {
    return "MOCK in-memory database (fictional accounts; not a game server)";
  }

  async load(playerId: string): Promise<JsonRecord | undefined> {
    const rec = this.records.get(playerId);
    return rec === undefined ? undefined : clone(rec);
  }

  async update(playerId: string, change: (record: JsonRecord) => void): Promise<void> {
    const prev = this.queue.get(playerId) ?? Promise.resolve();
    const run = prev.then(() => {
      const rec = this.records.get(playerId);
      if (rec === undefined) throw new StoreError("not_found", `no mock record '${playerId}'`);
      const copy = clone(rec);
      change(copy);
      if (copy._mock !== true) throw new StoreError("forbidden", "refusing to store a record without the _mock marker");
      this.records.set(playerId, copy);
      this.event(playerId, "storage updated through the bridge");
    });
    this.queue.set(playerId, run.catch(() => undefined));
    return run;
  }

  async isOnline(playerId: string): Promise<boolean> {
    return this.sessions.has(playerId);
  }

  // --- simulated client ---

  behaviour(playerId: string): Behaviour {
    const b = this.behaviours.get(playerId);
    if (!b) throw new StoreError("not_found", `no mock account '${playerId}'`);
    return b;
  }

  setBehaviour(playerId: string, behaviour: Behaviour): void {
    this.behaviour(playerId);
    if (!BEHAVIOURS.includes(behaviour)) throw new StoreError("bad_request", `behaviour must be one of ${BEHAVIOURS.join(", ")}`);
    if (this.sessions.has(playerId)) throw new StoreError("bad_request", "log the simulated client out before changing its behaviour");
    this.behaviours.set(playerId, behaviour);
    this.event(playerId, `client behaviour set to ${behaviour}`);
  }

  login(playerId: string): void {
    const behaviour = this.behaviour(playerId);
    if (this.sessions.has(playerId)) throw new StoreError("bad_request", `${playerId} is already logged in`);
    const now = new Date().toISOString();
    this.sessions.set(playerId, { behaviour, since: now, view: clone(this.records.get(playerId)!), read_at: now, requests: 0, dirty: false });
    this.event(playerId, `simulated client logged in (${behaviour})`);
  }

  logout(playerId: string): void {
    const s = this.session(playerId);
    if (s.behaviour === "session_cache" && s.dirty) {
      // The lost-update case: the whole cached copy replaces storage.
      this.records.set(playerId, clone(s.view));
      this.event(playerId, "simulated client logged out and wrote its cached copy back (overwrote storage)");
    } else {
      this.event(playerId, "simulated client logged out");
    }
    this.sessions.delete(playerId);
  }

  /** The client makes a request (opens a screen, plays, ...). */
  request(playerId: string): void {
    const s = this.session(playerId);
    s.requests += 1;
    if (s.behaviour === "per_request") {
      s.view = clone(this.records.get(playerId)!);
      s.read_at = new Date().toISOString();
      this.event(playerId, "simulated client request: re-read storage");
    } else {
      this.event(playerId, `simulated client request: used its ${s.behaviour === "login" ? "login" : "cached"} copy`);
    }
  }

  /** The player spends coins in the simulated client (a change the client makes itself). */
  spendCoins(playerId: string, amount: number): void {
    const s = this.session(playerId);
    if (!Number.isInteger(amount) || amount < 1) throw new StoreError("bad_request", "amount must be a whole number above 0");
    if (s.behaviour === "session_cache") {
      const wallet = s.view.wallet as Record<string, number>;
      if (wallet.coins < amount) throw new StoreError("bad_request", "not enough coins in the client's copy");
      wallet.coins -= amount;
      s.dirty = true;
      this.event(playerId, `client spent ${amount} coins in its cached copy (saved at logout)`);
      return;
    }
    const rec = this.records.get(playerId)!;
    const wallet = rec.wallet as Record<string, number>;
    if (wallet.coins < amount) throw new StoreError("bad_request", "not enough coins");
    wallet.coins -= amount;
    (s.view.wallet as Record<string, number>).coins = wallet.coins;
    this.event(playerId, `client spent ${amount} coins (saved to storage at once)`);
  }

  private session(playerId: string): Session {
    this.behaviour(playerId);
    const s = this.sessions.get(playerId);
    if (!s) throw new StoreError("bad_request", `${playerId} is not logged in`);
    return s;
  }

  /** Storage and client copies for the control API. */
  snapshot(playerId: string): { storage: JsonRecord; behaviour: Behaviour; online: boolean; client: null | Omit<Session, "behaviour"> } {
    const s = this.sessions.get(playerId);
    return {
      storage: clone(this.records.get(playerId)!),
      behaviour: this.behaviour(playerId),
      online: Boolean(s),
      client: s ? { since: s.since, view: clone(s.view), read_at: s.read_at, requests: s.requests, dirty: s.dirty } : null,
    };
  }

  /**
   * Whether a value stored at `path` reaches the simulated client, and why (or why not).
   * Paths are the bridge's journal paths (dot separated).
   */
  visibility(playerId: string, path: string, value: unknown): { state: string; text: string } {
    const getAt = (rec: JsonRecord) => path.split(".").reduce<unknown>(
      (o, k) => (o && typeof o === "object" ? (o as Record<string, unknown>)[k] : undefined), rec);
    const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
    const stored = this.records.get(playerId);
    if (!stored) return { state: "unknown", text: "no such mock account" };
    if (!same(getAt(stored), value)) return { state: "not_stored", text: "storage no longer holds this value (changed again or rolled back)" };
    const s = this.sessions.get(playerId);
    if (!s) return { state: "next_login", text: "player offline: the simulated client will see it at its next login" };
    if (same(getAt(s.view), value)) {
      if (s.behaviour === "session_cache" && s.dirty)
        return { state: "visible_at_risk", text: "visible, but the client's cached copy will be written back at logout" };
      return { state: "visible", text: "the simulated client shows this value" };
    }
    if (s.behaviour === "per_request") return { state: "next_request", text: "stored; the simulated client shows it after its next request" };
    if (s.behaviour === "login") return { state: "next_login", text: "stored; this client only reads at login, so the player must log in again" };
    return s.dirty
      ? { state: "will_be_overwritten", text: "stored, but the client's cached copy will overwrite it at logout" }
      : { state: "next_login", text: "stored; the client uses its session cache until it logs in again" };
  }
}
