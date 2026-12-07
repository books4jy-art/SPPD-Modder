/*
 * Player data store used by the Canvas admin API (Routes/CanvasAdmin.ts).
 *
 * Upstream SPPDPS (checked at commit 137fae9, June 2025) has no game routes and stores no
 * players, cards, currencies or energy. This module is the "standalone" data source
 * (CANVAS_DATA_SOURCE=standalone, the default): Canvas keeps its own JSON file, and THE GAME
 * DOES NOT READ IT. To work on the server's real player records instead, use the bridge
 * (CanvasBridge.ts, CANVAS_DATA_SOURCE=bridge).
 *
 * The card catalogue starts with PLACEHOLDER entries. Replace them in the data file with the
 * cards your server really serves.
 */
import fs from "fs";
import path from "path";
import type { Actor, CardChange, DeckChange, PlayerDataAdapter, Profile } from "./CanvasAdapter";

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

/** The standalone data source for the admin API (see CanvasAdapter.ts). */
export class StandaloneAdapter implements PlayerDataAdapter {
  readonly source = "standalone" as const;

  constructor(private store: PlayerStore) {}

  supportedOps(): Set<string> {
    return new Set([
      "server.info", "players.list", "player.get", "player.create", "cards.catalog",
      "player.cards.get", "player.cards.set", "player.decks.get", "player.decks.set",
      "player.resources.get", "player.resources.set", "player.energy.get", "player.energy.set",
      "player.rules.get", "player.rules.set", "server.rules.get", "server.rules.set",
    ]);
  }

  info(): Record<string, unknown> {
    return {
      data_source: "standalone",
      data_source_note: "Canvas keeps its own player file on this server; the game does not read it.",
    };
  }

  async listProfiles(): Promise<Profile[]> {
    return Object.values(this.store.world().players).map(p => p.profile);
  }

  async profile(playerId: string): Promise<Profile> {
    return this.store.player(playerId).profile;
  }

  async createPlayer(playerId: string, name: string): Promise<Profile> {
    return this.store.createPlayer(playerId, name).profile;
  }

  async catalog(): Promise<CardDefinition[]> {
    return this.store.world().card_catalog;
  }

  async cards(playerId: string): Promise<OwnedCard[]> {
    return this.store.player(playerId).cards;
  }

  async setCard(playerId: string, change: CardChange, _by: Actor): Promise<unknown> {
    const pl = this.store.player(playerId);
    const def = this.store.world().card_catalog.find(c => c.card_id === change.card_id);
    if (!def) throw new StoreError("not_found", `no card '${change.card_id}' in the catalogue`);
    if (change.remove) {
      pl.cards = pl.cards.filter(c => c.card_id !== change.card_id);
      this.store.save();
      return { card_id: change.card_id, removed: true };
    }
    if (change.level !== undefined && change.level > def.max_level)
      throw new StoreError("bad_request", `level must be between 1 and ${def.max_level}`);
    let entry = pl.cards.find(c => c.card_id === change.card_id);
    if (!entry) {
      entry = { card_id: change.card_id, level: 1, copies: 0 };
      pl.cards.push(entry);
    }
    if (change.level !== undefined) entry.level = change.level;
    if (change.copies !== undefined) entry.copies = change.copies;
    this.store.save();
    return entry;
  }

  async decks(playerId: string): Promise<Deck[]> {
    return this.store.player(playerId).decks;
  }

  async setDeck(playerId: string, change: DeckChange, _by: Actor): Promise<Deck> {
    const pl = this.store.player(playerId);
    const known = new Set(this.store.world().card_catalog.map(c => c.card_id));
    const unknown = change.card_ids.filter(id => !known.has(id));
    if (unknown.length) throw new StoreError("bad_request", `unknown card ids: ${unknown.join(", ")}`);
    if (!effectiveRules(this.store.world(), pl).allow_any_card_in_decks) {
      const owned = new Set(pl.cards.filter(c => c.copies > 0).map(c => c.card_id));
      const missing = change.card_ids.filter(id => !owned.has(id));
      if (missing.length)
        throw new StoreError("bad_request", `the player does not own: ${missing.join(", ")} (turn on the rule allow_any_card_in_decks to skip this check)`);
    }
    let deck = pl.decks.find(d => d.deck_id === change.deck_id);
    if (!deck) {
      deck = { deck_id: change.deck_id, name: change.deck_id, card_ids: [] };
      pl.decks.push(deck);
    }
    if (change.name !== undefined) deck.name = change.name;
    deck.card_ids = [...change.card_ids];
    this.store.save();
    return deck;
  }

  async resourceTypes(): Promise<string[]> {
    return this.store.world().resource_types;
  }

  async resources(playerId: string): Promise<Record<string, number>> {
    const pl = this.store.player(playerId);
    for (const r of this.store.world().resource_types) pl.resources[r] ??= 0;
    return pl.resources;
  }

  async setResource(playerId: string, resource: string, amount: number, _by: Actor): Promise<Record<string, number>> {
    if (!this.store.world().resource_types.includes(resource)) throw new StoreError("bad_request", `unknown resource '${resource}'`);
    const pl = this.store.player(playerId);
    pl.resources[resource] = amount;
    this.store.save();
    return this.resources(playerId);
  }

  async energy(playerId: string): Promise<Energy> {
    return this.store.player(playerId).energy;
  }

  async setEnergy(playerId: string, next: Partial<Energy>, _by: Actor): Promise<Energy> {
    const energy = this.store.player(playerId).energy;
    Object.assign(energy, next);
    this.store.save();
    return energy;
  }

  async playerRules(playerId: string) {
    const pl = this.store.player(playerId);
    return { ...effectiveRules(this.store.world(), pl), account_only: { ...(pl.rules ?? {}) } };
  }

  async setPlayerRule(playerId: string, rule: keyof DevRules, value: boolean, _by: Actor) {
    const pl = this.store.player(playerId);
    pl.rules = { ...(pl.rules ?? {}), [rule]: value };
    this.store.save();
    return this.playerRules(playerId);
  }

  async serverRules(): Promise<DevRules> {
    return this.store.world().rules;
  }

  async setServerRule(rule: keyof DevRules, value: boolean, _by: Actor): Promise<DevRules> {
    this.store.world().rules[rule] = value;
    this.store.save();
    return this.store.world().rules;
  }
}
