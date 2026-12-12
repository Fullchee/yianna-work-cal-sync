#!/bin/bash
# Orchestrator: workbook -> events.json -> Calendar.
# Prints one JSON line on stdout.
#
#   ./sync.sh <workbook>        full sync
#   ./sync.sh                   re-sync from the newest cached workbook
#   ./sync.sh <workbook> --parse-only    parse only, do not touch Calendar
set -uo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
RES="$ROOT/resources"
CACHE="$ROOT/cache"
mkdir -p "$CACHE"

PARSE_ONLY=0
INPUTS=()
for a in "$@"; do
  if [ "$a" = "--parse-only" ]; then PARSE_ONLY=1; else INPUTS+=("$a"); fi
done

if [ ${#INPUTS[@]} -eq 0 ]; then
  newest="$(ls -t "$CACHE"/schedule-*.xlsx 2>/dev/null | head -1)"
  if [ -z "$newest" ]; then
    printf '{"ok":false,"error":"no workbook given and none cached"}\n'
    exit 1
  fi
  INPUTS=("$newest")
fi

PY="$(command -v python3 || echo /usr/bin/python3)"

parsed="$("$PY" "$RES/parse_schedule.py" "${INPUTS[@]}" \
  --codes "$RES/codes.json" \
  --out "$CACHE/events.json" 2>&1)"
prc=$?

if [ $prc -ne 0 ]; then
  printf '{"ok":false,"error":"parse failed","detail":%s}\n' \
    "$(printf '%s' "$parsed" | "$PY" -c 'import json,sys;print(json.dumps(sys.stdin.read()[:400]))')"
  exit 1
fi

count="$("$PY" -c 'import json;print(len(json.load(open("'"$CACHE"'/events.json"))["events"]))')"
if [ "$count" -eq 0 ]; then
  printf '{"ok":false,"error":"parsed zero events — refusing to touch the calendar"}\n'
  exit 1
fi

if [ $PARSE_ONLY -eq 1 ]; then
  printf '{"ok":true,"parsed":%s,"wrote":false,"parseOnly":true}\n' "$count"
  exit 0
fi

if [ ! -f "$RES/write_calendar.jxa" ]; then
  printf '{"ok":false,"parsed":%s,"error":"resources/write_calendar.jxa is missing"}\n' "$count"
  exit 1
fi

wrote="$(/usr/bin/osascript -l JavaScript "$RES/write_calendar.jxa" "$CACHE/events.json" 2>&1)"
wrc=$?

if [ $wrc -ne 0 ]; then
  printf '{"ok":false,"parsed":%s,"error":"calendar write failed","detail":%s}\n' \
    "$count" "$(printf '%s' "$wrote" | "$PY" -c 'import json,sys;print(json.dumps(sys.stdin.read()[:400]))')"
  exit 1
fi

printf '{"ok":true,"parsed":%s,"wrote":true,"calendar":%s}\n' "$count" \
  "$(printf '%s' "$wrote" | "$PY" -c 'import json,sys
try:
    d=json.loads(sys.stdin.read()); print(json.dumps(d.get("calendar","")))
except Exception:
    print("\"\"")')"
