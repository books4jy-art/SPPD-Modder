#!/usr/bin/env bash
# Checks that the extension loads into a real SPPDPS checkout and answers, in both data sources.
# Usage: tools/check-upstream.sh [/path/to/SPPDPS]   (without a path: clones upstream into a temp dir)
# Uses only 127.0.0.1, a temporary .env and temporary data. Prints PASS/FAIL per step.
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${PORT:-18089}"
TOKEN="check-admin-token-$(date +%s)-abcdef"
WORK="$(mktemp -d)"
fail=0
step() { if eval "$2" >/dev/null 2>&1; then echo "PASS  $1"; else echo "FAIL  $1"; fail=1; fi; }

if [ $# -ge 1 ]; then SRC="$1"; else
  git clone -q https://github.com/NOTPIES/SPPDPS.git "$WORK/upstream" || { echo "FAIL  clone"; exit 1; }
  SRC="$WORK/upstream"
fi
cp -r "$SRC" "$WORK/SPPDPS" && rm -rf "$WORK/SPPDPS/.env" "$WORK/SPPDPS/canvas-data"
cd "$WORK/SPPDPS" || exit 1
echo "SPPDPS commit: $(git log -1 --format='%h %ad' --date=short 2>/dev/null || echo unknown)"
[ -d node_modules ] || npm install --no-audit --no-fund >/dev/null 2>&1
echo "express $(node -p 'require("express/package.json").version')  typescript $(node -p 'require("typescript/package.json").version')  node $(node --version)"

step "upstream has no Source/Routes (the extension creates it)" "[ ! -d Source/Routes ] || [ -f Source/Routes/CanvasAdmin.ts ]"
mkdir -p Source/Routes Source/Modules Source/Tools
cp "$HERE"/Source/Routes/*.ts Source/Routes/ && cp "$HERE"/Source/Modules/*.ts Source/Modules/ && cp "$HERE"/Source/Tools/*.ts Source/Tools/
step "type-checks with SPPDPS's own tsconfig" "npx tsc --noEmit -p ."

run_server() { # $1 = log file
  ( timeout 40 npx ts-node Source/index > "$1" 2>&1 & )
  for _ in $(seq 1 40); do grep -q "now up on port" "$1" 2>/dev/null && return 0; sleep 1; done; return 1
}
cap() { curl -s -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:$PORT/admin/v1/capabilities"; }
stop() { pkill -f "ts-node Source/index" >/dev/null 2>&1; sleep 2; }

printf 'PORT=%s\nCANVAS_ADMIN_TOKEN=%s\n' "$PORT" "$TOKEN" > .env
step "starts with the extension (standalone)" "run_server $WORK/standalone.log"
step "route loaded" "grep -q 'Loaded route CanvasAdmin.ts' $WORK/standalone.log"
step "capabilities answer, data_source standalone" "cap | grep -q '\"data_source\":\"standalone\"'"
stop

cp -r "$HERE/mock" "$WORK/mock"
printf 'PORT=%s\nCANVAS_ADMIN_TOKEN=%s\nCANVAS_DATA_SOURCE=bridge\nCANVAS_BRIDGE_CONFIG=%s\n' "$PORT" "$TOKEN" "$WORK/mock/canvas-bridge.mock.json" > .env
step "starts with the bridge on mock records" "run_server $WORK/bridge.log"
step "capabilities answer, data_source bridge" "cap | grep -q '\"data_source\":\"bridge\"'"
step "reads a mapped value" "curl -s -X POST -H 'Content-Type: application/json' -H 'Authorization: Bearer $TOKEN' -d '{\"player_id\":\"test-player-1\"}' http://127.0.0.1:$PORT/admin/v1/op/player.resources.get | grep -q '\"coins\":1200'"
step "writes one value and journals it" "curl -s -X POST -H 'Content-Type: application/json' -H 'Authorization: Bearer $TOKEN' -d '{\"player_id\":\"test-player-1\",\"resource\":\"coins\",\"amount\":1300}' http://127.0.0.1:$PORT/admin/v1/op/player.resources.set | grep -q '\"coins\":1300' && grep -q '\"phase\":\"applied\"' $WORK/mock/journal.jsonl"
step "bridge tool: check" "CANVAS_BRIDGE_CONFIG=$WORK/mock/canvas-bridge.mock.json npx ts-node Source/Tools/CanvasBridgeTool.ts check | grep -q 'Operations offered'"
ID=$(grep '"phase":"applied"' "$WORK/mock/journal.jsonl" | head -1 | sed 's/.*"id":"\([^"]*\)".*/\1/')
step "bridge tool: rollback" "CANVAS_BRIDGE_CONFIG=$WORK/mock/canvas-bridge.mock.json npx ts-node Source/Tools/CanvasBridgeTool.ts rollback $ID && grep -q '\"coins\": 1200' $WORK/mock/records/test-player-1.json"
stop

step "builds with npm run build (bin/Routes)" "npm run build && [ -f bin/Routes/CanvasAdmin.js ]"
[ $fail -eq 0 ] && echo "ALL PASSED" || echo "SOME STEPS FAILED (logs in $WORK)"
exit $fail
