/*
 * Who may use the Canvas admin API, and what they may do (used by Routes/CanvasAdmin.ts).
 *
 * Two kinds of token:
 *  - The ADMIN token (CANVAS_ADMIN_TOKEN in .env): everything, for the server's operator.
 *  - TESTER tokens (testers file, default canvas-data/testers.json): limited to the player
 *    accounts, operations and amounts the operator chose. Create them with
 *    `npx ts-node Source/Tools/CanvasTesters.ts add ...` (see the README).
 *
 * The testers file stores only a SHA-256 hash of each token, never the token itself. It is
 * re-read whenever it changes, so removing or disabling a tester takes effect at once.
 * Every change request (allowed or refused) is written to the change log.
 */
import crypto from "crypto";
import fs from "fs";
import path from "path";

/** Operation groups a tester can be given. server.info is always allowed. */
export const TESTER_GROUPS: Record<string, string[]> = {
  profile: ["players.list", "player.get"],
  cards: ["cards.catalog", "player.cards.get", "player.cards.set"],
  decks: ["cards.catalog", "player.decks.get", "player.decks.set"],
  resources: ["player.resources.get", "player.resources.set"],
  energy: ["player.energy.get", "player.energy.set"],
  rules: ["player.rules.get", "player.rules.set"],
};

/** Operations a tester can never have, whatever the testers file says. */
export const ADMIN_ONLY_OPS = new Set(["player.create", "server.rules.get", "server.rules.set"]);

export interface TesterLimits {
  max_resource_amount?: number;
  resource_limits?: Record<string, number>;
  max_card_level?: number;
  max_card_copies?: number;
  max_energy?: number;
  min_regen_seconds?: number;
  max_regen_seconds?: number;
}

export interface TesterEntry {
  name: string;
  token_sha256: string;
  players: string[];
  allow: string[];
  limits?: TesterLimits;
  enabled?: boolean;
  expires?: string; // YYYY-MM-DD, last day the token works
  note?: string;
}

export interface TestersFile { testers: TesterEntry[]; }

export type Access =
  | { role: "admin"; name: "admin" }
  | { role: "tester"; name: string; players: Set<string>; ops: Set<string>; limits: TesterLimits };

export const DEFAULT_LIMITS: Required<Omit<TesterLimits, "resource_limits">> = {
  max_resource_amount: 1_000_000,
  max_card_level: 99,
  max_card_copies: 10_000,
  max_energy: 99,
  min_regen_seconds: 1,
  max_regen_seconds: 7 * 24 * 3600,
};

export function hashToken(token: string): string {
  return crypto.createHash("sha256").update(token, "utf-8").digest("hex");
}

export function newToken(): string {
  return "cvt_" + crypto.randomBytes(24).toString("base64url");
}

function sameHash(a: string, b: string): boolean {
  const x = Buffer.from(a, "hex");
  const y = Buffer.from(b, "hex");
  return x.length === 32 && y.length === 32 && crypto.timingSafeEqual(x, y);
}

/** Expands group names ("cards") and plain operation names into the allowed operation set. */
export function expandAllow(allow: string[]): Set<string> {
  const ops = new Set<string>(["server.info"]);
  for (const item of allow) {
    for (const op of TESTER_GROUPS[item] ?? [item]) {
      if (!ADMIN_ONLY_OPS.has(op)) ops.add(op);
    }
  }
  return ops;
}

export function testersFilePath(): string {
  return process.env.CANVAS_TESTERS_FILE ?? path.join("canvas-data", "testers.json");
}

export function readTestersFile(file = testersFilePath()): TestersFile {
  if (!fs.existsSync(file)) return { testers: [] };
  const data = JSON.parse(fs.readFileSync(file, "utf-8")) as TestersFile;
  if (!data || !Array.isArray(data.testers)) throw new Error(`${file}: expected {"testers": [...]}`);
  return data;
}

export function writeTestersFile(data: TestersFile, file = testersFilePath()): void {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = file + ".tmp";
  fs.writeFileSync(tmp, JSON.stringify(data, null, 2), { encoding: "utf-8", mode: 0o600 });
  fs.renameSync(tmp, file);
}

function expired(entry: TesterEntry, now: Date): boolean {
  if (!entry.expires) return false;
  const end = new Date(entry.expires + "T23:59:59.999Z");
  return Number.isNaN(end.getTime()) || now > end;
}

export class AccessControl {
  private cache: { mtimeMs: number; testers: TesterEntry[] } = { mtimeMs: -1, testers: [] };

  constructor(private adminToken: string, private file = testersFilePath()) {}

  /** True if any token could work at all (otherwise the API stays switched off). */
  enabled(): boolean {
    return Boolean(this.adminToken) || this.testers().length > 0;
  }

  private testers(): TesterEntry[] {
    let mtimeMs = 0;
    try {
      mtimeMs = fs.statSync(this.file).mtimeMs;
    } catch {
      this.cache = { mtimeMs: 0, testers: [] };
      return [];
    }
    if (mtimeMs !== this.cache.mtimeMs) {
      try {
        this.cache = { mtimeMs, testers: readTestersFile(this.file).testers };
      } catch (err) {
        console.error("[CanvasAdmin] cannot read testers file; tester tokens are refused:", err);
        this.cache = { mtimeMs, testers: [] };
      }
    }
    return this.cache.testers;
  }

  /** Returns who the bearer token belongs to, or undefined if it is not valid now. */
  identify(authorization: string | undefined, now = new Date()): Access | undefined {
    const match = /^Bearer (.+)$/.exec(authorization ?? "");
    if (!match) return undefined;
    const token = match[1];
    if (this.adminToken) {
      const sent = Buffer.from(token);
      const want = Buffer.from(this.adminToken);
      if (sent.length === want.length && crypto.timingSafeEqual(sent, want)) return { role: "admin", name: "admin" };
    }
    const hash = hashToken(token);
    for (const t of this.testers()) {
      if (typeof t.token_sha256 !== "string" || !sameHash(hash, t.token_sha256)) continue;
      if (t.enabled === false || expired(t, now)) return undefined;
      return {
        role: "tester",
        name: String(t.name),
        players: new Set(Array.isArray(t.players) ? t.players.map(String) : []),
        ops: expandAllow(Array.isArray(t.allow) ? t.allow.map(String) : []),
        limits: { ...DEFAULT_LIMITS, ...(t.limits ?? {}) },
      };
    }
    return undefined;
  }
}

/** Describes a token's access for Canvas (shown in the Connection area). */
export function describeAccess(access: Access): Record<string, unknown> {
  if (access.role === "admin") return { role: "admin", name: "admin" };
  return {
    role: "tester",
    name: access.name,
    players: [...access.players].sort(),
    limits: access.limits,
  };
}

/** Appends one line per change request to the change log (JSON lines). */
export class ChangeLog {
  constructor(private file = process.env.CANVAS_CHANGE_LOG ?? path.join("canvas-data", "changes.log")) {}

  write(entry: { who: string; role: string; op: string; params: Record<string, unknown>; ok: boolean; error?: string }) {
    try {
      fs.mkdirSync(path.dirname(this.file), { recursive: true });
      fs.appendFileSync(this.file, JSON.stringify({ time: new Date().toISOString(), ...entry }) + "\n", "utf-8");
    } catch (err) {
      console.error("[CanvasAdmin] cannot write change log:", err);
    }
  }
}
