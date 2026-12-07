/*
 * Where the Canvas admin API (Routes/CanvasAdmin.ts) reads and writes player data.
 *
 * The route checks tokens, tester limits and parameter types; an adapter only stores data.
 * Two adapters exist:
 *
 *  - "standalone" (default, CanvasStore.ts): Canvas keeps its own JSON file. Upstream SPPDPS has
 *    no player storage and no game routes, so with this adapter THE GAME DOES NOT SEE CANVAS
 *    CHANGES. Useful for trying the API and the tester tokens.
 *  - "bridge" (CanvasBridge.ts): reads and writes the server's own player records through a
 *    RecordBackend the operator provides, using a field mapping the operator writes. Only mapped
 *    fields are offered; nothing else in a record is touched.
 *
 * Select with CANVAS_DATA_SOURCE=standalone|bridge in .env.
 */
import type { CardDefinition, Deck, DevRules, Energy, OwnedCard } from "./CanvasStore";

export type Profile = { player_id: string; name: string; level: number; [extra: string]: unknown };

export interface CardChange { card_id: string; level?: number; copies?: number; remove?: boolean; }
export interface DeckChange { deck_id: string; name?: string; card_ids: string[]; }

/** Who asked, for the journal. */
export interface Actor { name: string; role: string; }

export interface PlayerDataAdapter {
  readonly source: "standalone" | "bridge";
  /** Admin API operations this adapter can serve (the route intersects them with token rights). */
  supportedOps(): Set<string>;
  /** Extra fields for server.info, so Canvas can tell the user where data lives. */
  info(): Record<string, unknown>;
  /** Players this adapter may show. */
  listProfiles(): Promise<Profile[]>;
  profile(playerId: string): Promise<Profile>;
  createPlayer(playerId: string, name: string): Promise<Profile>;

  catalog(): Promise<CardDefinition[]>;
  cards(playerId: string): Promise<OwnedCard[]>;
  setCard(playerId: string, change: CardChange, by: Actor): Promise<unknown>;
  decks(playerId: string): Promise<Deck[]>;
  setDeck(playerId: string, change: DeckChange, by: Actor): Promise<Deck>;

  resourceTypes(): Promise<string[]>;
  resources(playerId: string): Promise<Record<string, number>>;
  setResource(playerId: string, resource: string, amount: number, by: Actor): Promise<Record<string, number>>;

  energy(playerId: string): Promise<Energy>;
  setEnergy(playerId: string, next: Partial<Energy>, by: Actor): Promise<Energy>;

  playerRules(playerId: string): Promise<DevRules & { account_only: Partial<DevRules> }>;
  setPlayerRule(playerId: string, rule: keyof DevRules, value: boolean, by: Actor): Promise<DevRules & { account_only: Partial<DevRules> }>;
  serverRules(): Promise<DevRules>;
  setServerRule(rule: keyof DevRules, value: boolean, by: Actor): Promise<DevRules>;
}

/** Every admin API v1 operation (docs/ADMIN_API.md). */
export const ALL_OPS = [
  "server.info", "players.list", "player.get", "player.create", "cards.catalog",
  "player.cards.get", "player.cards.set", "player.decks.get", "player.decks.set",
  "player.resources.get", "player.resources.set", "player.energy.get", "player.energy.set",
  "player.rules.get", "player.rules.set", "server.rules.get", "server.rules.set",
] as const;

let shared: PlayerDataAdapter | undefined;

export function getAdapter(): PlayerDataAdapter {
  if (shared) return shared;
  const kind = (process.env.CANVAS_DATA_SOURCE ?? "standalone").trim();
  if (kind === "standalone") {
    // Loaded lazily so a bridge-only install does not create the standalone file.
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const { StandaloneAdapter, getPlayerStore } = require("./CanvasStore") as typeof import("./CanvasStore");
    shared = new StandaloneAdapter(getPlayerStore());
  } else if (kind === "bridge") {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const { BridgeAdapter, loadBridgeConfig } = require("./CanvasBridge") as typeof import("./CanvasBridge");
    shared = new BridgeAdapter(loadBridgeConfig(process.env.CANVAS_BRIDGE_CONFIG ?? "canvas-bridge.json"));
  } else {
    throw new Error(`CANVAS_DATA_SOURCE must be 'standalone' or 'bridge', not '${kind}'`);
  }
  return shared;
}

/** For tests: use this adapter instead of the one from .env. */
export function setAdapter(adapter: PlayerDataAdapter | undefined): void {
  shared = adapter;
}
