/*
 * Player data store used by the Canvas admin API (Routes/CanvasAdmin.ts).
 *
 * SPPDPS does not yet store players, cards, currencies or energy, so this module provides a
 * simple store kept in one JSON file. When the server's game routes are written, they should
 * read and write player data through the same PlayerStore interface, so that what Canvas
 * changes is what the game sees. To use a database instead, write another class that
 * implements PlayerStore and return it from getPlayerStore().
 *
 * The card catalogue starts with PLACEHOLDER entries. Replace them in the data file with the
 * cards your server really serves.
 */
import fs from "fs";
import path from "path";

export interface CardDefinition {
  card_id: string;
  name: string;
  rarity: string;
  theme: string;
  cost: number;
  max_level: number;
  [extra: string]: unknown;
}

export interface OwnedCard { card_id: string; level: number; copies: number; }
export interface Deck { deck_id: string; name: string; card_ids: string[]; }
export interface Energy { current: number; max: number; regen_seconds: number; }

export interface Player {
  profile: { player_id: string; name: string; level: number; [extra: string]: unknown };
  cards: OwnedCard[];
  decks: Deck[];
  resources: Record<string, number>;
  energy: Energy;
  /** Development rules for this account only (on top of the server-wide rules). */
  rules?: Partial<DevRules>;
}

export interface DevRules {
  ignore_resource_costs: boolean;
  ignore_energy_costs: boolean;
  allow_any_card_in_decks: boolean;
}

export interface World {
  card_catalog: CardDefinition[];
  resource_types: string[];
  rules: DevRules;
  players: Record<string, Player>;
}

export const RULE_NAMES = ["ignore_resource_costs", "ignore_energy_costs", "allow_any_card_in_decks"] as const;

/**
 * The rules that apply to one player: a rule is on if it is on server-wide OR for this account.
 * Game routes should use this when they check costs, energy and deck ownership.
 */
export function effectiveRules(world: World, player: Player): DevRules {
  const out = { ...world.rules };
  for (const name of RULE_NAMES) out[name] = Boolean(world.rules[name] || player.rules?.[name]);
  return out;
}

/** An error whose message is safe to show to the admin user. */
export class StoreError extends Error {
  constructor(public code: "bad_request" | "not_found" | "forbidden", message: string) {
    super(message);
  }
}

export interface PlayerStore {
  world(): World;
  player(playerId: string): Player;
  createPlayer(playerId: string, name: string): Player;
  save(): void;
}

const DEFAULT_WORLD: World = {
  card_catalog: [
    { card_id: "sample_tank", name: "Sample Tank (placeholder)", rarity: "common", theme: "gen", cost: 4, max_level: 7 },
    { card_id: "sample_ranged", name: "Sample Ranged (placeholder)", rarity: "rare", theme: "gen", cost: 3, max_level: 7 },
    { card_id: "sample_spell", name: "Sample Spell (placeholder)", rarity: "epic", theme: "gen", cost: 2, max_level: 7 },
    { card_id: "sample_legend", name: "Sample Legend (placeholder)", rarity: "legendary", theme: "gen", cost: 6, max_level: 7 },
  ],
  resource_types: ["coins", "cash", "upgrade_material"],
  rules: { ignore_resource_costs: false, ignore_energy_costs: false, allow_any_card_in_decks: false },
  players: {},
};

export class JsonPlayerStore implements PlayerStore {
  private data: World;

  constructor(private file: string) {
    if (fs.existsSync(file)) {
      this.data = JSON.parse(fs.readFileSync(file, "utf-8")) as World;
      this.data.rules = { ...DEFAULT_WORLD.rules, ...(this.data.rules ?? {}) };
    } else {
      this.data = structuredClone(DEFAULT_WORLD);
      this.createPlayer("test-player-1", "Test Player");
    }
  }

  world(): World {
    return this.data;
  }

  player(playerId: string): Player {
    const player = this.data.players[playerId];
    if (!player) throw new StoreError("not_found", `no player '${playerId}'`);
    return player;
  }

  createPlayer(playerId: string, name: string): Player {
    if (this.data.players[playerId]) throw new StoreError("bad_request", `player '${playerId}' already exists`);
    const resources: Record<string, number> = {};
    for (const r of this.data.resource_types) resources[r] = 0;
    const player: Player = {
      profile: { player_id: playerId, name, level: 1 },
      cards: [],
      decks: [],
      resources,
      energy: { current: 3, max: 3, regen_seconds: 3600 },
    };
    this.data.players[playerId] = player;
    this.save();
    return player;
  }

  save(): void {
    fs.mkdirSync(path.dirname(this.file), { recursive: true });
    const tmp = this.file + ".tmp";
    fs.writeFileSync(tmp, JSON.stringify(this.data, null, 2), "utf-8");
    fs.renameSync(tmp, this.file); // atomic replace: no half-written files
  }
}

let shared: PlayerStore | undefined;

export function getPlayerStore(): PlayerStore {
  if (!shared) shared = new JsonPlayerStore(process.env.CANVAS_DATA_FILE ?? path.join("canvas-data", "world.json"));
  return shared;
}
