/*
 * The player-data bridge: lets the Canvas admin API read and change the server's OWN player
 * records, so a change made with a Canvas plugin is what the game receives.
 *
 * Upstream SPPDPS (checked at commit 137fae9) stores no player records, so there is nothing
 * to bridge to yet. This module therefore does not guess a record format. The operator
 * describes their records in a mapping file (canvas-bridge.json) and gives a RecordBackend
 * that loads and saves one player's record. The bridge then:
 *
 *  - offers only the admin API operations whose fields are mapped (capabilities shrink to match);
 *  - touches only the mapped fields, and only for the player accounts listed in the config;
 *  - starts read-only; "dry_run" shows what would change; "write" changes records;
 *  - refuses to invent fields: a mapped field missing from a record is an error, not created;
 *  - writes every change to a journal (before and after values), which
 *    Tools/CanvasBridgeTool.ts can roll back.
 *
 * Kept separate from game logic and UI: it knows only records, paths and values.
 */
import fs from "fs";
import path from "path";
import crypto from "crypto";
import { AsyncLocalStorage } from "async_hooks";
import type { Actor, CardChange, DeckChange, PlayerDataAdapter, Profile } from "./CanvasAdapter";
import { CardDefinition, Deck, DevRules, Energy, OwnedCard, StoreError } from "./CanvasStore";

// ---------------------------------------------------------------------------------------------
// What the operator provides

export type JsonRecord = Record<string, unknown>;

/** Loads and saves one player's record in the server's own storage. Written by the operator. */
export interface RecordBackend {
  /** Shown in server.info and logs, e.g. "json files in ./mock-records". */
  describe(): string;
  /** The player's record as stored, as a fresh copy (the bridge may change it), or undefined. */
  load(playerId: string): Promise<JsonRecord | undefined>;
  /**
   * Load the record, let `change` edit it in place, then store it, as one atomic step
   * (a transaction, or a lock). If `change` throws, nothing may be stored. If the server keeps
   * players in memory while they play, this must update that copy too, or refuse.
   */
  update(playerId: string, change: (record: JsonRecord) => void): Promise<void>;
  /** Optional: true while the player is in a game session. */
  isOnline?(playerId: string): Promise<boolean>;
}

export type BridgeMode = "read_only" | "dry_run" | "write";
export const BRIDGE_MODES: BridgeMode[] = ["read_only", "dry_run", "write"];

export interface FieldRef { path: string; writable?: boolean; min?: number; max?: number; }

export interface BridgeConfig {
  bridge_version: 1;
  mode: BridgeMode;
  /** The only player accounts the bridge will read or change (the test accounts). */
  players: string[];
  backend: { type: "json_directory"; dir: string; file?: string } | { type: "module"; path: string; options?: unknown };
  /** The server's real card list (CardDefinition[]); needed for cards.catalog, cards and deck changes. */
  catalog_file?: string;
  journal_file?: string;
  /** Allow writes while the backend reports the player online. Default false. */
  allow_online_writes?: boolean;
  /** Reserved: adding card or deck entries. Refused until the operator confirms the entry format. */
  allow_new_entries?: boolean;
  fields: {
    profile?: { name?: FieldRef; level?: FieldRef };
    resources?: Record<string, FieldRef>;
    energy?: { current: FieldRef; max: FieldRef; regen_seconds: FieldRef; writable?: boolean };
    cards?: { path: string; shape: "list" | "map"; id?: string; level: string; copies: string; writable?: boolean; max_level?: number };
    decks?: { path: string; shape: "list" | "map"; id?: string; name?: string; cards: string; writable?: boolean };
  };
}

// ---------------------------------------------------------------------------------------------
// Paths inside a record: "wallet.coins", "inventory.cards", "slots.0.cards"

const FORBIDDEN_KEYS = new Set(["__proto__", "prototype", "constructor"]);

export function parsePath(p: string, what: string): string[] {
  if (typeof p !== "string" || !p.trim()) throw new Error(`${what}: path must be non-empty text`);
  const parts = p.split(".");
  for (const part of parts) {
    if (!part || FORBIDDEN_KEYS.has(part)) throw new Error(`${what}: '${p}' is not a usable path`);
  }
  return parts;
}

const isObject = (v: unknown): v is JsonRecord => typeof v === "object" && v !== null;

export function getAt(record: unknown, parts: string[]): unknown {
  let cur: unknown = record;
  for (const part of parts) {
    if (!isObject(cur) || !Object.prototype.hasOwnProperty.call(cur, part)) return undefined;
    cur = (cur as JsonRecord)[part];
  }
  return cur;
}

/** Sets an EXISTING field; never creates missing parents. */
export function setAt(record: unknown, parts: string[], value: unknown): void {
  const parent = getAt(record, parts.slice(0, -1));
  const last = parts[parts.length - 1];
  if (!isObject(parent) || !Object.prototype.hasOwnProperty.call(parent, last))
    throw new StoreError("bad_request", `the record has no field '${parts.join(".")}'; the bridge does not create fields`);
  (parent as JsonRecord)[last] = value;
}

export function sameValue(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

// ---------------------------------------------------------------------------------------------
// Configuration

const PLAYER_ID_RE = /^[A-Za-z0-9_.:@-]{1,64}$/;

export function checkBridgeConfig(raw: unknown): BridgeConfig {
  const fail = (m: string): never => { throw new Error(`bridge config: ${m}`); };
  if (!isObject(raw)) fail("must be a JSON object");
  const c = raw as unknown as BridgeConfig;
  if (c.bridge_version !== 1) fail("bridge_version must be 1");
  if (!BRIDGE_MODES.includes(c.mode)) fail(`mode must be one of ${BRIDGE_MODES.join(", ")}`);
  if (!Array.isArray(c.players) || !c.players.length) fail("players must list at least one test account");
  for (const id of c.players) if (typeof id !== "string" || !PLAYER_ID_RE.test(id)) fail(`player id '${id}' is not allowed`);
  if (!isObject(c.backend)) fail("backend is missing");
  if (c.backend.type === "json_directory") {
    if (typeof c.backend.dir !== "string" || !c.backend.dir) fail("backend.dir is missing");
  } else if (c.backend.type === "module") {
    if (typeof c.backend.path !== "string" || !c.backend.path) fail("backend.path is missing");
  } else fail("backend.type must be json_directory or module");
  if (c.allow_new_entries === true) fail("allow_new_entries is not supported yet: the format of a new card or deck entry must be confirmed first");
  if (!isObject(c.fields)) fail("fields is missing");
  const f = c.fields;
  const ref = (r: FieldRef | undefined, what: string) => {
    if (r === undefined) return;
    if (!isObject(r)) fail(`${what} must be an object with a path`);
    parsePath(r.path, what);
    for (const k of ["min", "max"] as const)
      if (r[k] !== undefined && (typeof r[k] !== "number" || !Number.isInteger(r[k]))) fail(`${what}.${k} must be a whole number`);
  };
  if (f.profile) { ref(f.profile.name, "fields.profile.name"); ref(f.profile.level, "fields.profile.level"); }
  for (const [name, r] of Object.entries(f.resources ?? {})) {
    if (!/^[a-z0-9_]{1,40}$/.test(name)) fail(`resource name '${name}' must be lower-case letters, digits or _`);
    ref(r, `fields.resources.${name}`);
  }
  if (f.energy) for (const k of ["current", "max", "regen_seconds"] as const) {
    if (!f.energy[k]) fail(`fields.energy.${k} is missing (map all three or none)`);
    ref(f.energy[k], `fields.energy.${k}`);
  }
  for (const key of ["cards", "decks"] as const) {
    const m = f[key];
    if (!m) continue;
    parsePath(m.path, `fields.${key}.path`);
    if (m.shape !== "list" && m.shape !== "map") fail(`fields.${key}.shape must be list or map`);
    if (m.shape === "list") parsePath(m.id ?? "", `fields.${key}.id`);
    const subs = key === "cards" ? [(m as NonNullable<typeof f.cards>).level, (m as NonNullable<typeof f.cards>).copies]
      : [(m as NonNullable<typeof f.decks>).cards];
    for (const s of subs) parsePath(s, `fields.${key}`);
  }
  return c;
}

export function loadBridgeConfig(file: string): BridgeConfig {
  if (!fs.existsSync(file)) throw new Error(`bridge config ${file} not found (copy canvas-bridge.example.json and fill it in)`);
  const config = checkBridgeConfig(JSON.parse(fs.readFileSync(file, "utf-8")));
  const base = path.dirname(path.resolve(file));
  const rel = (p: string | undefined) => (p === undefined ? undefined : path.resolve(base, p));
  if (config.backend.type === "json_directory") config.backend.dir = rel(config.backend.dir)!;
  else config.backend.path = rel(config.backend.path)!;
  config.catalog_file = rel(config.catalog_file);
  config.journal_file = rel(config.journal_file ?? path.join("canvas-data", "bridge-journal.jsonl"));
  return config;
}

// ---------------------------------------------------------------------------------------------
// Backends

/** One JSON file per player in a folder. For the mock records and for file-based servers. */
export class JsonDirectoryBackend implements RecordBackend {
  private queue = new Map<string, Promise<void>>();

  constructor(private dir: string, private pattern = "{player_id}.json") {}

  describe(): string { return `json files in ${this.dir}`; }

  private file(playerId: string): string {
    if (!PLAYER_ID_RE.test(playerId) || playerId.startsWith(".")) throw new StoreError("bad_request", "bad player id");
    return path.join(this.dir, this.pattern.replace("{player_id}", playerId));
  }

  async load(playerId: string): Promise<JsonRecord | undefined> {
    const f = this.file(playerId);
    if (!fs.existsSync(f)) return undefined;
    const data = JSON.parse(fs.readFileSync(f, "utf-8"));
    if (!isObject(data)) throw new StoreError("bad_request", `${path.basename(f)} is not a JSON object`);
    return data;
  }

  async update(playerId: string, change: (record: JsonRecord) => void): Promise<void> {
    // One change at a time per file (in this process).
    const before = this.queue.get(playerId) ?? Promise.resolve();
    const run = before.catch(() => undefined).then(async () => {
      const record = await this.load(playerId);
      if (!record) throw new StoreError("not_found", `no record for player '${playerId}'`);
      change(record);
      const f = this.file(playerId);
      const tmp = f + ".tmp";
      fs.writeFileSync(tmp, JSON.stringify(record, null, 2), "utf-8");
      fs.renameSync(tmp, f);
    });
    this.queue.set(playerId, run);
    return run;
  }
}

export function makeBackend(config: BridgeConfig): RecordBackend {
  const b = config.backend;
  if (b.type === "json_directory") return new JsonDirectoryBackend(b.dir, b.file);
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const mod = require(b.path);
  const factory = mod.createBackend ?? mod.default?.createBackend;
  if (typeof factory !== "function") throw new Error(`${b.path} must export createBackend(options)`);
  return factory(b.options) as RecordBackend;
}

// ---------------------------------------------------------------------------------------------
// Journal: every change with before and after values

export interface Change { path: string; before?: unknown; after: unknown; }

export interface JournalEntry {
  id: string;
  time: string;
  phase: "intent" | "applied" | "failed" | "dry_run" | "rollback" | "rollback_failed";
  who: string;
  role: string;
  player_id: string;
  op: string;
  changes: Change[];
  error?: string;
  rolls_back?: string;
}

export class Journal {
  constructor(readonly file: string) {}

  write(entry: Omit<JournalEntry, "time">): void {
    fs.mkdirSync(path.dirname(this.file), { recursive: true });
    fs.appendFileSync(this.file, JSON.stringify({ ...entry, time: new Date().toISOString() }) + "\n", "utf-8");
  }

  entries(): JournalEntry[] {
    if (!fs.existsSync(this.file)) return [];
    return fs.readFileSync(this.file, "utf-8").split("\n").filter(Boolean).map(l => JSON.parse(l) as JournalEntry);
  }
}

/**
 * The journal ids of the changes made while handling one admin API request. The route runs each
 * operation inside journalIds.run([...]) and returns the ids, so Canvas can show a change's
 * journal entry and offer to roll it back.
 */
export const journalIds = new AsyncLocalStorage<string[]>();

export function newChangeId(): string {
  return `${Date.now().toString(36)}-${crypto.randomBytes(4).toString("hex")}`;
}

// ---------------------------------------------------------------------------------------------
// The adapter

const NO_RULES = "development rules are Canvas settings, not game data; the bridge does not offer them";

export class BridgeAdapter implements PlayerDataAdapter {
  readonly source = "bridge" as const;
  readonly backend: RecordBackend;
  readonly journal: Journal;
  private catalogCache?: CardDefinition[];

  constructor(readonly config: BridgeConfig, backend?: RecordBackend) {
    this.backend = backend ?? makeBackend(config);
    this.journal = new Journal(config.journal_file ?? path.join("canvas-data", "bridge-journal.jsonl"));
  }

  // --- what is offered ---

  private writable(flag: boolean | undefined): boolean {
    return this.config.mode !== "read_only" && flag === true;
  }

  supportedOps(): Set<string> {
    const f = this.config.fields;
    const ops = new Set(["server.info", "players.list", "player.get"]);
    if (this.config.catalog_file) ops.add("cards.catalog");
    if (f.cards) {
      ops.add("player.cards.get");
      if (this.writable(f.cards.writable) && this.config.catalog_file) ops.add("player.cards.set");
    }
    if (f.decks) {
      ops.add("player.decks.get");
      if (this.writable(f.decks.writable) && this.config.catalog_file) ops.add("player.decks.set");
    }
    const res = Object.values(f.resources ?? {});
    if (res.length) {
      ops.add("player.resources.get");
      if (res.some(r => this.writable(r.writable))) ops.add("player.resources.set");
    }
    if (f.energy) {
      ops.add("player.energy.get");
      if (this.writable(f.energy.writable)) ops.add("player.energy.set");
    }
    return ops;
  }

  info(): Record<string, unknown> {
    const f = this.config.fields;
    return {
      data_source: "bridge",
      bridge_mode: this.config.mode,
      bridge_backend: this.backend.describe(),
      bridge_fields: {
        profile: Object.keys(f.profile ?? {}),
        resources: Object.entries(f.resources ?? {}).map(([k, r]) => (this.writable(r.writable) ? k : `${k} (read only)`)),
        energy: f.energy ? (this.writable(f.energy.writable) ? "read/write" : "read only") : "not mapped",
        cards: f.cards ? (this.writable(f.cards.writable) ? "read/write" : "read only") : "not mapped",
        decks: f.decks ? (this.writable(f.decks.writable) ? "read/write" : "read only") : "not mapped",
      },
    };
  }

  // --- reading ---

  private allowed(playerId: string): void {
    if (!this.config.players.includes(playerId))
      throw new StoreError("not_found", `player '${playerId}' is not available through the bridge (not in its players list)`);
  }

  async record(playerId: string): Promise<JsonRecord> {
    this.allowed(playerId);
    const rec = await this.backend.load(playerId);
    if (!rec) throw new StoreError("not_found", `the server has no record for player '${playerId}'`);
    return rec;
  }

  private field(rec: JsonRecord, ref: FieldRef, what: string): unknown {
    const v = getAt(rec, parsePath(ref.path, what));
    if (v === undefined) throw new StoreError("bad_request", `the record has no field '${ref.path}' (mapped as ${what})`);
    return v;
  }

  private wholeNumber(rec: JsonRecord, ref: FieldRef, what: string): number {
    const v = this.field(rec, ref, what);
    if (typeof v !== "number" || !Number.isInteger(v))
      throw new StoreError("bad_request", `the record field '${ref.path}' (${what}) is not a whole number; the bridge will not guess`);
    return v;
  }

  async listProfiles(): Promise<Profile[]> {
    const out: Profile[] = [];
    for (const id of this.config.players) {
      const rec = await this.backend.load(id);
      if (rec) out.push(this.makeProfile(id, rec));
    }
    return out;
  }

  private makeProfile(id: string, rec: JsonRecord): Profile {
    const p = this.config.fields.profile ?? {};
    const name = p.name ? getAt(rec, parsePath(p.name.path, "profile.name")) : undefined;
    const level = p.level ? getAt(rec, parsePath(p.level.path, "profile.level")) : undefined;
    const out: Profile = { player_id: id, name: typeof name === "string" ? name : id, level: typeof level === "number" ? level : 0 };
    if (typeof level !== "number") out.level_unknown = true;
    return out;
  }

  async profile(playerId: string): Promise<Profile> {
    return this.makeProfile(playerId, await this.record(playerId));
  }

  async createPlayer(): Promise<Profile> {
    throw new StoreError("forbidden", "the bridge never creates player accounts");
  }

  async catalog(): Promise<CardDefinition[]> {
    if (!this.config.catalog_file) throw new StoreError("not_found", "no catalog_file in the bridge config");
    if (!this.catalogCache) {
      const data = JSON.parse(fs.readFileSync(this.config.catalog_file, "utf-8"));
      if (!Array.isArray(data) || !data.every(c => isObject(c) && typeof c.card_id === "string" && Number.isInteger(c.max_level)))
        throw new StoreError("bad_request", "catalog_file must be a list of cards with card_id and max_level");
      this.catalogCache = data as CardDefinition[];
    }
    return this.catalogCache;
  }

  private items(rec: JsonRecord, key: "cards" | "decks"): Array<{ id: string; item: JsonRecord }> {
    const m = this.config.fields[key]!;
    const container = getAt(rec, parsePath(m.path, `${key}.path`));
    if (container === undefined) throw new StoreError("bad_request", `the record has no field '${m.path}' (mapped as ${key})`);
    if (m.shape === "list") {
      if (!Array.isArray(container)) throw new StoreError("bad_request", `'${m.path}' is not a list`);
      return container.filter(isObject).map(item => ({ id: String(getAt(item, parsePath(m.id!, `${key}.id`))), item }));
    }
    if (!isObject(container) || Array.isArray(container)) throw new StoreError("bad_request", `'${m.path}' is not an object`);
    return Object.entries(container).filter(([, v]) => isObject(v)).map(([id, item]) => ({ id, item: item as JsonRecord }));
  }

  private toCard(id: string, item: JsonRecord): OwnedCard {
    const m = this.config.fields.cards!;
    const level = getAt(item, parsePath(m.level, "cards.level"));
    const copies = getAt(item, parsePath(m.copies, "cards.copies"));
    if (typeof level !== "number" || typeof copies !== "number")
      throw new StoreError("bad_request", `card '${id}' in the record has no numeric level/copies at '${m.level}'/'${m.copies}'`);
    return { card_id: id, level, copies };
  }

  async cards(playerId: string): Promise<OwnedCard[]> {
    if (!this.config.fields.cards) throw new StoreError("not_found", "cards are not mapped");
    return this.items(await this.record(playerId), "cards").map(x => this.toCard(x.id, x.item));
  }

  private toDeck(id: string, item: JsonRecord): Deck {
    const m = this.config.fields.decks!;
    const ids = getAt(item, parsePath(m.cards, "decks.cards"));
    const name = m.name ? getAt(item, parsePath(m.name, "decks.name")) : undefined;
    if (!Array.isArray(ids)) throw new StoreError("bad_request", `deck '${id}' has no card list at '${m.cards}'`);
    return { deck_id: id, name: typeof name === "string" ? name : id, card_ids: ids.map(String) };
  }

  async decks(playerId: string): Promise<Deck[]> {
    if (!this.config.fields.decks) throw new StoreError("not_found", "decks are not mapped");
    return this.items(await this.record(playerId), "decks").map(x => this.toDeck(x.id, x.item));
  }

  async resourceTypes(): Promise<string[]> {
    return Object.keys(this.config.fields.resources ?? {});
  }

  async resources(playerId: string): Promise<Record<string, number>> {
    const rec = await this.record(playerId);
    const out: Record<string, number> = {};
    for (const [name, ref] of Object.entries(this.config.fields.resources ?? {}))
      out[name] = this.wholeNumber(rec, ref, `resources.${name}`);
    return out;
  }

  async energy(playerId: string): Promise<Energy> {
    const e = this.config.fields.energy;
    if (!e) throw new StoreError("not_found", "energy is not mapped");
    const rec = await this.record(playerId);
    return {
      current: this.wholeNumber(rec, e.current, "energy.current"),
      max: this.wholeNumber(rec, e.max, "energy.max"),
      regen_seconds: this.wholeNumber(rec, e.regen_seconds, "energy.regen_seconds"),
    };
  }

  // --- changing ---

  /**
   * Applies `plan` (which edits a record and returns the changes it made) according to the mode:
   * dry_run computes it on a copy and refuses; write journals the intent, applies it atomically
   * through the backend, and journals the result.
   */
  private async change(playerId: string, op: string, by: Actor, plan: (rec: JsonRecord) => Change[]): Promise<void> {
    this.allowed(playerId);
    if (this.config.mode === "read_only") throw new StoreError("forbidden", "the bridge is read-only (mode read_only)");
    if (this.backend.isOnline && !this.config.allow_online_writes && await this.backend.isOnline(playerId))
      throw new StoreError("forbidden", `player '${playerId}' is in a game session; changes could be overwritten. Try again when they are offline.`);
    const id = newChangeId();
    journalIds.getStore()?.push(id);
    const base = { id, who: by.name, role: by.role, player_id: playerId, op };
    if (this.config.mode === "dry_run") {
      const copy = await this.record(playerId);
      const changes = plan(copy);
      this.journal.write({ ...base, phase: "dry_run", changes });
      const text = changes.map(c => `${c.path}: ${JSON.stringify(c.before)} → ${JSON.stringify(c.after)}`).join("; ") || "no change";
      throw new StoreError("forbidden", `Dry run (nothing was changed): would set ${text} for ${playerId}.`);
    }
    await this.record(playerId); // exists and allowed
    this.journal.write({ ...base, phase: "intent", changes: [] });
    let applied: Change[] = [];
    try {
      await this.backend.update(playerId, rec => { applied = plan(rec); });
    } catch (err) {
      this.journal.write({ ...base, phase: "failed", changes: [], error: err instanceof Error ? err.message : String(err) });
      throw err;
    }
    this.journal.write({ ...base, phase: "applied", changes: applied });
  }

  private checkRange(value: number, ref: FieldRef, what: string): void {
    if (ref.min !== undefined && value < ref.min) throw new StoreError("bad_request", `${what} cannot be below ${ref.min} on this server`);
    if (ref.max !== undefined && value > ref.max) throw new StoreError("bad_request", `${what} cannot be above ${ref.max} on this server`);
  }

  async setResource(playerId: string, resource: string, amount: number, by: Actor): Promise<Record<string, number>> {
    const ref = (this.config.fields.resources ?? {})[resource];
    if (!ref) throw new StoreError("bad_request", `unknown resource '${resource}'`);
    if (!ref.writable) throw new StoreError("forbidden", `'${resource}' is read-only through the bridge`);
    this.checkRange(amount, ref, resource);
    await this.change(playerId, "player.resources.set", by, rec => {
      const before = this.wholeNumber(rec, ref, `resources.${resource}`);
      setAt(rec, parsePath(ref.path, resource), amount);
      return [{ path: ref.path, before, after: amount }];
    });
    return this.resources(playerId);
  }

  async setEnergy(playerId: string, next: Partial<Energy>, by: Actor): Promise<Energy> {
    const e = this.config.fields.energy;
    if (!e || !e.writable) throw new StoreError("forbidden", "energy is read-only through the bridge");
    for (const k of ["current", "max", "regen_seconds"] as const) if (next[k] !== undefined) this.checkRange(next[k]!, e[k], `energy ${k}`);
    await this.change(playerId, "player.energy.set", by, rec => {
      const out: Change[] = [];
      for (const k of ["current", "max", "regen_seconds"] as const) {
        if (next[k] === undefined) continue;
        const before = this.wholeNumber(rec, e[k], `energy.${k}`);
        setAt(rec, parsePath(e[k].path, `energy.${k}`), next[k]);
        out.push({ path: e[k].path, before, after: next[k] });
      }
      return out;
    });
    return this.energy(playerId);
  }

  async setCard(playerId: string, change: CardChange, by: Actor): Promise<unknown> {
    const m = this.config.fields.cards;
    if (!m || !m.writable) throw new StoreError("forbidden", "cards are read-only through the bridge");
    const def = (await this.catalog()).find(c => c.card_id === change.card_id);
    if (!def) throw new StoreError("not_found", `no card '${change.card_id}' in the server's catalogue`);
    if (change.remove) throw new StoreError("forbidden", "the bridge does not remove cards from records");
    const maxLevel = Math.min(def.max_level, m.max_level ?? def.max_level);
    if (change.level !== undefined && change.level > maxLevel) throw new StoreError("bad_request", `level must be between 1 and ${maxLevel}`);
    await this.change(playerId, "player.cards.set", by, rec => {
      const found = this.items(rec, "cards").find(x => x.id === change.card_id);
      if (!found) {
        throw new StoreError("forbidden", `${change.card_id} is not in this player's record; adding cards is off ` +
          "(the record format for a new card has to be confirmed by the operator first)");
      }
      const container = parsePath(m.path, "cards.path");
      const index = m.shape === "list"
        ? (getAt(rec, container) as unknown[]).indexOf(found.item)
        : change.card_id;
      const before = structuredClone(found.item);
      if (change.level !== undefined) setAt(found.item, parsePath(m.level, "cards.level"), change.level);
      if (change.copies !== undefined) setAt(found.item, parsePath(m.copies, "cards.copies"), change.copies);
      return [{ path: [...container, String(index)].join("."), before, after: structuredClone(found.item) }];
    });
    return (await this.cards(playerId)).find(c => c.card_id === change.card_id);
  }

  async setDeck(playerId: string, change: DeckChange, by: Actor): Promise<Deck> {
    const m = this.config.fields.decks;
    if (!m || !m.writable) throw new StoreError("forbidden", "decks are read-only through the bridge");
    const known = new Set((await this.catalog()).map(c => c.card_id));
    const unknown = change.card_ids.filter(id => !known.has(id));
    if (unknown.length) throw new StoreError("bad_request", `unknown card ids: ${unknown.join(", ")}`);
    if (this.config.fields.cards) {
      const owned = new Set((await this.cards(playerId)).filter(c => c.copies > 0).map(c => c.card_id));
      const missing = change.card_ids.filter(id => !owned.has(id));
      if (missing.length) throw new StoreError("bad_request", `the player does not own: ${missing.join(", ")}`);
    }
    await this.change(playerId, "player.decks.set", by, rec => {
      const found = this.items(rec, "decks").find(x => x.id === change.deck_id);
      if (!found) throw new StoreError("forbidden", `deck '${change.deck_id}' is not in this player's record; adding decks is off`);
      const container = parsePath(m.path, "decks.path");
      const index = m.shape === "list" ? (getAt(rec, container) as unknown[]).indexOf(found.item) : change.deck_id;
      const before = structuredClone(found.item);
      setAt(found.item, parsePath(m.cards, "decks.cards"), [...change.card_ids]);
      if (change.name !== undefined && m.name) setAt(found.item, parsePath(m.name, "decks.name"), change.name);
      return [{ path: [...container, String(index)].join("."), before, after: structuredClone(found.item) }];
    });
    return (await this.decks(playerId)).find(d => d.deck_id === change.deck_id)!;
  }

  async playerRules(): Promise<DevRules & { account_only: Partial<DevRules> }> { throw new StoreError("not_found", NO_RULES); }
  async setPlayerRule(): Promise<DevRules & { account_only: Partial<DevRules> }> { throw new StoreError("not_found", NO_RULES); }
  async serverRules(): Promise<DevRules> { throw new StoreError("not_found", NO_RULES); }
  async setServerRule(): Promise<DevRules> { throw new StoreError("not_found", NO_RULES); }

  // --- undo ---

  /**
   * Puts back the "before" values of one applied change. Refuses if a value has changed since
   * (someone or the game changed it again), unless force is true.
   */
  async rollback(changeId: string, by: Actor, force = false): Promise<JournalEntry> {
    const entries = this.journal.entries();
    const entry = entries.find(e => e.id === changeId && e.phase === "applied");
    if (!entry) throw new StoreError("not_found", `no applied change '${changeId}' in the journal`);
    if (entries.some(e => e.phase === "rollback" && e.rolls_back === changeId))
      throw new StoreError("bad_request", `change '${changeId}' was already rolled back`);
    const id = newChangeId();
    const base = { id, who: by.name, role: by.role, player_id: entry.player_id, op: "rollback", rolls_back: changeId };
    try {
      await this.backend.update(entry.player_id, rec => {
        for (const c of entry.changes) {
          const cur = getAt(rec, parsePath(c.path, "journal path"));
          if (!force && !sameValue(cur, c.after))
            throw new StoreError("bad_request", `'${c.path}' changed since (now ${JSON.stringify(cur)}, expected ${JSON.stringify(c.after)}); use --force to overwrite`);
        }
        for (const c of [...entry.changes].reverse()) setAt(rec, parsePath(c.path, "journal path"), c.before);
      });
    } catch (err) {
      this.journal.write({ ...base, phase: "rollback_failed", changes: [], error: err instanceof Error ? err.message : String(err) });
      throw err;
    }
    const done: JournalEntry = { ...base, phase: "rollback", changes: entry.changes.map(c => ({ path: c.path, before: c.after, after: c.before })), time: "" };
    this.journal.write(done);
    return done;
  }
}
