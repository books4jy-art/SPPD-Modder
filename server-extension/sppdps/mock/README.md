# Mock server records (for tests only)

**These are invented records.** They are *not* the SPPDPS format (upstream SPPDPS stores no
players at all) and *not* the game's format (we have not seen it and will not take the client
apart to find it). They exist so the bridge can be tested with a record shape that differs from
Canvas's own, nested and with other field names, as a real server's will.

- `records/<player_id>.json`: one record per player (read by the `json_directory` backend).
- `catalog.json`: a small card list in the bridge's catalogue format.
- `canvas-bridge.mock.json`: a mapping for these records, in `write` mode.

`broken-player` has deliberately bad data (text where a number should be, a missing field) to test
that the bridge refuses to guess.
