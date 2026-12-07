/*
 * Manage tester tokens for the Canvas admin API. Run from the SPPDPS folder:
 *
 *   npx ts-node Source/Tools/CanvasTesters.ts add <name> --player <id> [options]
 *   npx ts-node Source/Tools/CanvasTesters.ts list
 *   npx ts-node Source/Tools/CanvasTesters.ts disable <name>     (enable <name> to undo)
 *   npx ts-node Source/Tools/CanvasTesters.ts new-token <name>   (the old token stops working)
 *   npx ts-node Source/Tools/CanvasTesters.ts remove <name>
 *
 * Options for add:
 *   --player <id>          a player account the token may use (repeat, or separate with commas)
 *   --allow <groups>       cards,decks,resources,energy,rules,profile (default: all of them)
 *   --expires YYYY-MM-DD   last day the token works
 *   --limit key=value      e.g. --limit max_resource_amount=50000 --limit max_energy=10
 *                          or a single resource: --limit resource.coins=100000
 *   --note <text>          a reminder for yourself
 *
 * The token is printed once. Only its hash is stored, so it cannot be shown again.
 * Changes take effect immediately; the server does not need a restart.
 */
import "dotenv/config";
import {
  DEFAULT_LIMITS, TESTER_GROUPS, TesterEntry, TesterLimits, hashToken, newToken, readTestersFile,
  testersFilePath, writeTestersFile,
} from "../Modules/CanvasAccess";

const LIMIT_KEYS = Object.keys(DEFAULT_LIMITS) as (keyof typeof DEFAULT_LIMITS)[];

function die(message: string): never {
  console.error("Error: " + message);
  process.exit(1);
}

function parseArgs(argv: string[]) {
  const positional: string[] = [];
  const opts: Record<string, string[]> = {};
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg.startsWith("--")) {
      const key = arg.slice(2);
      const value = argv[++i];
      if (value === undefined) die(`${arg} needs a value`);
      (opts[key] ??= []).push(value);
    } else {
      positional.push(arg);
    }
  }
  return { positional, opts };
}

function parseLimits(items: string[]): TesterLimits {
  const limits: TesterLimits = {};
  for (const item of items) {
    const [key, raw] = item.split("=", 2);
    const value = Number(raw);
    if (!raw || !Number.isInteger(value) || value < 0) die(`--limit ${item}: expected key=whole number`);
    if (key.startsWith("resource.")) {
      (limits.resource_limits ??= {})[key.slice("resource.".length)] = value;
    } else if ((LIMIT_KEYS as string[]).includes(key)) {
      limits[key as keyof typeof DEFAULT_LIMITS] = value;
    } else {
      die(`unknown limit '${key}'. Known: ${LIMIT_KEYS.join(", ")}, resource.<name>`);
    }
  }
  return limits;
}

function find(entries: TesterEntry[], name: string): TesterEntry {
  const entry = entries.find(t => t.name === name);
  if (!entry) die(`no tester named '${name}'`);
  return entry;
}

function showToken(name: string, token: string) {
  console.log(`\nToken for '${name}' (shown only once; give it to the tester privately):\n\n  ${token}\n`);
}

function main() {
  const { positional, opts } = parseArgs(process.argv.slice(2));
  const [command, name] = positional;
  const file = testersFilePath();
  const data = readTestersFile(file);

  switch (command) {
    case "add": {
      if (!name) die("add needs a tester name");
      if (data.testers.some(t => t.name === name)) die(`a tester named '${name}' already exists`);
      const players = (opts.player ?? []).flatMap(p => p.split(",")).map(p => p.trim()).filter(Boolean);
      if (!players.length) die("add needs at least one --player");
      const allow = (opts.allow ?? [Object.keys(TESTER_GROUPS).join(",")]).flatMap(a => a.split(",")).map(a => a.trim()).filter(Boolean);
      for (const group of allow) if (!(group in TESTER_GROUPS)) die(`unknown group '${group}'. Known: ${Object.keys(TESTER_GROUPS).join(", ")}`);
      const expires = opts.expires?.[0];
      if (expires && !/^\d{4}-\d{2}-\d{2}$/.test(expires)) die("--expires must look like 2027-01-31");
      const token = newToken();
      data.testers.push({
        name, token_sha256: hashToken(token), players, allow, limits: parseLimits(opts.limit ?? []),
        enabled: true, ...(expires ? { expires } : {}), ...(opts.note ? { note: opts.note[0] } : {}),
      });
      writeTestersFile(data, file);
      console.log(`Added tester '${name}' for ${players.join(", ")} (${allow.join(", ")}).`);
      showToken(name, token);
      break;
    }
    case "list": {
      if (!data.testers.length) console.log(`No testers in ${file}.`);
      for (const t of data.testers) {
        const state = t.enabled === false ? "DISABLED" : t.expires ? `until ${t.expires}` : "active";
        console.log(`${t.name}  [${state}]  players: ${t.players.join(", ")}  allow: ${t.allow.join(", ")}`);
        const limits = { ...DEFAULT_LIMITS, ...(t.limits ?? {}) };
        console.log(`    limits: ${JSON.stringify(limits)}${t.note ? `  note: ${t.note}` : ""}`);
      }
      break;
    }
    case "disable":
    case "enable": {
      find(data.testers, name).enabled = command === "enable";
      writeTestersFile(data, file);
      console.log(`Tester '${name}' ${command}d.`);
      break;
    }
    case "new-token": {
      const token = newToken();
      find(data.testers, name).token_sha256 = hashToken(token);
      writeTestersFile(data, file);
      console.log(`New token for '${name}'; the old one no longer works.`);
      showToken(name, token);
      break;
    }
    case "remove": {
      find(data.testers, name);
      data.testers = data.testers.filter(t => t.name !== name);
      writeTestersFile(data, file);
      console.log(`Tester '${name}' removed.`);
      break;
    }
    default:
      console.log("Usage: npx ts-node Source/Tools/CanvasTesters.ts add|list|enable|disable|new-token|remove ...");
      console.log("See the comment at the top of this file for the options.");
      if (command) process.exit(1);
  }
}

main();
