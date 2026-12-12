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

WRITER_ARGS=("$CACHE/events.json")
[ -n "${TARGET_CALENDAR:-}" ] && WRITER_ARGS+=("$TARGET_CALENDAR")
WRITER_ARGS+=("$ROOT")

TMPW="$(mktemp)"
/usr/bin/osascript -l JavaScript "$RES/write_calendar.jxa" "${WRITER_ARGS[@]}" \
  > "$TMPW" 2>"$TMPW.err"
wrc=$?

# The writer always exits 0; the verdict is in the JSON's "ok" field.
"$PY" - "$count" "$TMPW" "$TMPW.err" "$wrc" <<'PYEOF'
import json, sys

count, out_path, err_path, rc = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])

raw = ""
try:
    raw = open(out_path, encoding="utf-8", errors="replace").read().strip()
except OSError:
    pass
err = ""
try:
    err = open(err_path, encoding="utf-8", errors="replace").read().strip()
except OSError:
    pass

payload = None
if raw:
    for line in reversed(raw.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
            break
        except Exception:
            continue

if payload is None:
    payload = {
        "ok": False,
        "parsed": int(count),
        "error": "calendar writer returned unparseable output",
        "detail": (raw or err)[:400],
        "exit": rc,
    }

payload["parsed"] = int(count)
payload["wrote"] = bool(payload.get("ok"))
print(json.dumps(payload))
PYEOF

