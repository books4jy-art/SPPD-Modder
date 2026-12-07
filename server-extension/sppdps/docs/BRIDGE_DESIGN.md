# Player-data bridge: design

## The problem

Canvas plugins (Card Lab, Test Resources, Energy Lab) change player data through the Canvas admin
API. On SPPDPS, that API so far had only one data source: its **own** JSON file ("standalone").
The game never reads that file. For a change to reach a real client, the admin API has to change
the **same records the server's game routes serve to the client**.

## What the server actually stores

| Server | Player records | Source |
|---|---|---|
| Upstream SPPDPS, commit `137fae9` | **None.** No routes, no model, no storage. | [Verified]: every file read, see COMPATIBILITY.md |
| An operator's private server (a fork or another backend) | **Unknown to us.** | Needs the operator: OPERATOR_QUESTIONS.md |

So the bridge **does not assume a record format**. It defines a narrow contract that the operator
fills in for their server. It is tested against mock records, which are deliberately *not* modelled on
anything real.

## Layers (kept separate from game logic and UI)

```
Canvas plugins ──HTTP──► Routes/CanvasAdmin.ts        tokens, tester limits, parameter checks (unchanged rules)
                              │
                              ▼  PlayerDataAdapter (Modules/CanvasAdapter.ts)
                ┌─────────────┴──────────────┐
     StandaloneAdapter (CanvasStore.ts)   BridgeAdapter (CanvasBridge.ts)
     own JSON file; game does not read      mapping + modes + allowlist + journal
                                                 │
                                                 ▼  RecordBackend   ← written by the operator
                                          the server's own storage (DB, files, in-memory sessions)
```

- **Canvas side (Python): no changes are needed.** It already negotiates capabilities, so plugins
  whose operations the bridge doesn't offer are switched off automatically. One addition: Canvas
  reads the optional `data_source` / `bridge_mode` fields in `server.info` and tells the user whether
  changes reach the game.
- **The game rules (`canvas/game`) and the UI are not involved.**

## The interfaces the operator provides

### 1. `RecordBackend` (TypeScript, `Modules/CanvasBridge.ts`)

```ts
interface RecordBackend {
  describe(): string;
  load(playerId: string): Promise<JsonRecord | undefined>;               // a fresh copy
  update(playerId: string, change: (record: JsonRecord) => void): Promise<void>; // atomic
  isOnline?(playerId: string): Promise<boolean>;                         // optional
}
```

- `load` returns the record as the server stores it, as a JSON-like object.
- `update` must be **atomic**: a DB transaction or a lock. If `change` throws, nothing is stored. If
  the server keeps a player's data in memory while they play, `update` must change that copy as
  well, or refuse. Otherwise the session will overwrite the change. **[Unknown]:** whether this is
  needed depends on the server.
- `isOnline` lets the bridge refuse writes during a game session (the default).

The operator puts the backend in a module (e.g. `Source/Modules/MyRecordBackend.ts`) exporting
`createBackend(options)`, and names it in the config. A ready-made `json_directory` backend handles
"one JSON file per player". It is used for the mock records, and for file-based servers only if no
other process writes those files at the same time.

### 2. The mapping (`canvas-bridge.json`)

The mapping says where each Canvas field lives in a record, as a dotted path. Only mapped fields are
offered:

| Canvas field | Mapping | Operations it enables |
|---|---|---|
| profile name, level | `fields.profile.name/level.path` | (shown in `players.list`, `player.get`) |
| one resource, e.g. coins | `fields.resources.coins = {path, writable, min, max}` | `player.resources.get`, `.set` if writable |
| energy | `fields.energy.{current,max,regen_seconds}` + `writable` | `player.energy.get/.set` |
| collection | `fields.cards = {path, shape: list\|map, id, level, copies, writable}` | `player.cards.get/.set` (+ `catalog_file`) |
| decks | `fields.decks = {path, shape, id, name, cards, writable}` | `player.decks.get/.set` (+ `catalog_file`) |
| card list | `catalog_file` (the server's real cards) | `cards.catalog` |

Never offered by the bridge: `player.create`, and the development-rule operations
(`player.rules.*`, `server.rules.*`). Those are Canvas settings, not game data. They would have no
effect unless the server's game handlers implemented them.

## Safety properties (each covered by tests)

1. **Allowlist:** only accounts in `players` are visible or changeable, on top of tester-token scope.
2. **Modes:** `read_only` (default in the example) offers only reads. `dry_run` answers every change
   with "Dry run: would set …", changes nothing, and journals it. `write` changes records.
3. **No invention:** a mapped field missing from a record is an error. A value of the wrong type
   (e.g. text instead of a number) is an error. Fields are never created.
4. **Minimal writes:** only the mapped value changes. Every other field of the record stays
   byte-for-byte the same (tested by comparing whole records).
5. **Bounds:** `min`/`max` per field. Tester limits are applied before the bridge sees the request.
6. **Existing entries only:** cards and decks not already in a record are not added, and cards are
   not removed. The format of a new entry has to be confirmed by the operator first.
   `allow_new_entries: true` is refused by the config check until then.
7. **Journal:** JSON lines with `intent`, then `applied` or `failed`, carrying before and after
   values, who and which operation.
8. **Rollback:** `CanvasBridgeTool.ts rollback <id>` restores the before values. It refuses if a value
   has changed since (`--force` overrides), refuses a second rollback, and journals itself.
9. **Online guard:** writes are refused while `isOnline` reports a session (if the backend provides it).

## What cannot be verified without operator access

- The real record format, and whether one record per player exists at all.
- Whether game handlers read records fresh on each request, cache them per session, or only at login.
  This decides **when** a change shows up in the client.
- Whether the client validates values (e.g. a card level above what it expects), and how it
  reacts to unexpected values.
- The server's real card ids and how they relate to the wiki-based ids in the Canvas sandbox.
- How the server stores energy, if at all. The real game's energy may only exist inside battles.
- Whether atomic updates are possible with the server's storage.
