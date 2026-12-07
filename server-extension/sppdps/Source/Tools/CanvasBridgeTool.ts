/*
 * Operator tool for the player-data bridge (Modules/CanvasBridge.ts). Run from the SPPDPS folder:
 *
 *   npx ts-node Source/Tools/CanvasBridgeTool.ts check              mapping + every test record, read only
 *   npx ts-node Source/Tools/CanvasBridgeTool.ts show <player_id>   the mapped values of one record
 *   npx ts-node Source/Tools/CanvasBridgeTool.ts journal [--player <id>] [--last <n>]
 *   npx ts-node Source/Tools/CanvasBridgeTool.ts rollback <change_id> [--force]
 *
 * Uses CANVAS_BRIDGE_CONFIG (default canvas-bridge.json). `check` and `show` never write.
 * `rollback` restores the "before" values of one applied change, and refuses if a value has
 * changed since (unless --force). Rollbacks are journalled too.
 */
import "dotenv/config";
import { BridgeAdapter, loadBridgeConfig, parsePath, getAt } from "../Modules/CanvasBridge";

const OPERATOR = { name: "operator (CanvasBridgeTool)", role: "admin" };

function opt(args: string[], name: string): string | undefined {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : undefined;
}

export async function check(bridge: BridgeAdapter, out: (line: string) => void = console.log): Promise<boolean> {
  const c = bridge.config;
  let ok = true;
  out(`Mode: ${c.mode}    Backend: ${bridge.backend.describe()}`);
  out(`Test accounts: ${c.players.join(", ")}`);
  out(`Operations offered: ${[...bridge.supportedOps()].sort().join(", ")}`);
  const refs: Array<[string, string]> = [];
  for (const [k, r] of Object.entries(c.fields.profile ?? {})) if (r) refs.push([`profile.${k}`, r.path]);
  for (const [k, r] of Object.entries(c.fields.resources ?? {})) refs.push([`resources.${k}`, r.path]);
  if (c.fields.energy) for (const k of ["current", "max", "regen_seconds"] as const) refs.push([`energy.${k}`, c.fields.energy[k].path]);
  if (c.fields.cards) refs.push(["cards", c.fields.cards.path]);
  if (c.fields.decks) refs.push(["decks", c.fields.decks.path]);
  if (c.catalog_file) {
    try { out(`Catalogue: ${(await bridge.catalog()).length} cards`); }
    catch (e) { ok = false; out(`Catalogue: PROBLEM ${(e as Error).message}`); }
  }
  for (const id of c.players) {
    const rec = await bridge.backend.load(id);
    if (!rec) { ok = false; out(`\n${id}: NO RECORD`); continue; }
    out(`\n${id}:`);
    for (const [what, p] of refs) {
      const v = getAt(rec, parsePath(p, what));
      const fine = v !== undefined;
      if (!fine) ok = false;
      out(`  ${fine ? "ok     " : "MISSING"} ${what.padEnd(22)} ${p}${fine ? " = " + JSON.stringify(v).slice(0, 60) : ""}`);
    }
    for (const [name, read] of [
      ["resources", () => bridge.resources(id)], ["energy", () => bridge.energy(id)],
      ["cards", () => bridge.cards(id)], ["decks", () => bridge.decks(id)],
    ] as const) {
      const mapped = name === "resources" ? Object.keys(c.fields.resources ?? {}).length > 0 : !!c.fields[name];
      if (!mapped) continue;
      try { await read(); } catch (e) { ok = false; out(`  PROBLEM ${name}: ${(e as Error).message}`); }
    }
    if (bridge.backend.isOnline) out(`  online now: ${await bridge.backend.isOnline(id)}`);
  }
  out(ok ? "\nAll mapped fields were found." : "\nSome mapped fields are missing or unreadable: fix the mapping before using the bridge.");
  return ok;
}

async function main() {
  const [cmd, ...args] = process.argv.slice(2);
  const bridge = new BridgeAdapter(loadBridgeConfig(process.env.CANVAS_BRIDGE_CONFIG ?? "canvas-bridge.json"));
  if (cmd === "check") {
    process.exit((await check(bridge)) ? 0 : 1);
  } else if (cmd === "show") {
    const id = args[0];
    if (!id) throw new Error("show needs a player id");
    const out: Record<string, unknown> = { profile: await bridge.profile(id) };
    const f = bridge.config.fields;
    if (Object.keys(f.resources ?? {}).length) out.resources = await bridge.resources(id);
    if (f.energy) out.energy = await bridge.energy(id);
    if (f.cards) out.cards = await bridge.cards(id);
    if (f.decks) out.decks = await bridge.decks(id);
    console.log(JSON.stringify(out, null, 2));
  } else if (cmd === "journal") {
    const player = opt(args, "--player");
    const last = Number(opt(args, "--last") ?? 20);
    const entries = bridge.journal.entries().filter(e => !player || e.player_id === player).slice(-last);
    for (const e of entries) {
      const what = e.changes.map(c => `${c.path}: ${JSON.stringify(c.before)} → ${JSON.stringify(c.after)}`).join("; ");
      console.log(`${e.time}  ${e.id}  ${e.phase.padEnd(15)} ${e.player_id}  ${e.op}  by ${e.who}  ${what}${e.error ? "  ERROR " + e.error : ""}`);
    }
  } else if (cmd === "rollback") {
    const id = args[0];
    if (!id) throw new Error("rollback needs a change id (see journal)");
    const done = await bridge.rollback(id, OPERATOR, args.includes("--force"));
    console.log(`Rolled back ${id} (journal entry ${done.id}).`);
  } else {
    console.log("Commands: check | show <player_id> | journal [--player id] [--last n] | rollback <change_id> [--force]");
    process.exit(cmd ? 1 : 0);
  }
}

if (require.main === module) {
  main().catch(err => {
    console.error("Error: " + (err instanceof Error ? err.message : String(err)));
    process.exit(1);
  });
}
