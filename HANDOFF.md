# HANDOFF — Biochem Schedule → macOS Calendar sync

**Written:** 2026-12-11 (rev 2) · **Machine:** Yianna's MacBook Air (macOS 15.5, arm64)
**Project root:** `~/personal-projects/yianna-work-cal-sync`
**Status:** Parser **and calendar writer both working and verified**. Nothing has been written to
her real calendar yet. The remaining work is the native-messaging host plus the extension rewrite.

> **Rev 3 changes:** `write_calendar.jxa` is **built and tested** (create / update / delete /
> idempotency all verified, 71 events at scale). Three JXA-specific gotchas were discovered and
> are recorded in §7a — do not re-learn them.
>
> **Rev 2 changes:** the `127.0.0.1` HTTP transport is **dead** — Brave now gates localhost
> access behind a Local Network Access permission prompt (see §6). Transport switches to
> **native messaging**. The Swift approach is dead (§6). The web-app + Google Calendar API
> alternative is analysed in §9.

---

## 1. What this is

Yianna is a medical lab technologist at UHN. Her shift schedule lives in a SharePoint
Excel workbook that is republished roughly every Friday:

```
https://universityhealthnetwork-my.sharepoint.com/personal/julia_shao_uhn_ca/...
  .../Current Biochemistry Schedule.xlsx
```

She wants those bench shifts to show up as events on her macOS Calendar, on this computer,
with no terminal, and no manual copying. Copilot cannot create calendar events. This is the
replacement.

---

## 2. Hard constraints (stated by the user — do not violate)

| # | Constraint | Consequence |
|---|---|---|
| 1 | **No terminal invocation** to trigger a sync | Needs a GUI trigger: toolbar click and/or double-clickable `.app` |
| 2 | **No file download, no save dialog** | Bytes must move in memory. She explicitly refused to disable "Ask where to save each file" |
| 3 | Target calendar is **`yiannazhang01@gmail.com`** | Verified present in Apple Calendar (Google/CalDAV mount) |
| 4 | **One event per calendar day** | Do not merge consecutive identical shifts |
| 5 | Unknown legend codes: **"infer from patterns, I'll correct later"** | Guessed mappings OK, but must be surfaced for review |
| 6 | Triggers: **Dock/Desktop app + Shortcuts + weekly automatic** | Weekly auto = extension `chrome.alarms` |
| 7 | Work lives in **`~/personal-projects`** | Already moved. Paths fixed in `biochemd.py`, `install.sh`; `fetch_schedule.py:105` and `Sync.swift:48` still stale (both obsolete anyway) |

---

## 3. Settled architecture

```
┌──────────────────────────────┐
│ Brave — MV3 extension        │  chrome.alarms (Fri 18:00)  |  toolbar click
│                              │
│  fetch(download.aspx,        │  ← uses Brave's live SharePoint session
│        {credentials:'include'})
│           ↓ ArrayBuffer      │  1,585,836 bytes, zip magic 50 4B 03 04
│  chrome.runtime              │
│    .sendNativeMessage()      │  ← NO network, NO port, NO permission prompt
└──────────────┬───────────────┘
               │ stdio, 4-byte length prefix + JSON
               ▼
┌──────────────────────────────┐
│ native_host.py               │  registered via NativeMessagingHosts manifest
│  receives bytes              │
│  → cache/schedule-*.xlsx     │
│  → parse_schedule.py         │
│  → write_calendar.jxa        │  ← DOES NOT EXIST YET
│  → result back to extension  │
└──────────────────────────────┘
```

**No launchd daemon. No listening port. No shared token. No CORS.** The browser alarm is the
scheduler; the native host is a short-lived child process of the browser.

A separate double-clickable `BiochemSync.app` (built with `osacompile`, see §8 step 3) is for
"re-apply the last downloaded workbook" — useful if calendar events get deleted by hand.

---

## 4. Decisions and reasoning

- **No LLM in the hot path.** The mapping is a lookup table. An LLM drifts on times
  (`0700 – 1500` with an en-dash, overnight shifts). Deterministic only. Opencode zen credit
  is not needed. Optional later: use a model only to *propose* mappings for brand-new codes,
  written to `pending_codes.txt` for human approval.
- **Event title = the raw code cell verbatim** (`MS1`, `A1c+[t]`, `DO`). Don't prettify.
- **Location = site** (`TGH` / `PMH` / `TWH`). **Notes = time range + duties + marker line
  `biochem-sync-id: <YYYY-MM-DD>|<CODE>`.**
- **Idempotency via the notes marker.** Re-runs update in place; events no longer on the
  schedule are deleted. Only marker-bearing events are ever touched.
- **Never wipe on a bad parse.** Zero events ⇒ abort before writing.
- **Split shifts** (`A1c+/ECC1`, `CC2[t]/SER`) ⇒ **two events**. Accurate beats tidy.
- **Weekend tabs** expand each block to every day it covers (2-day blocks and the 4-day
  `Mar 26-29`). `X` ⇒ `"skip": true`.

---

## 5. Verified facts — DO NOT RE-DERIVE

### SharePoint endpoints
| Probe | Result |
|---|---|
| Anonymous GET of the sharing URL (+`download=1`) | **403 FORBIDDEN** (after 302 → `doc2.aspx`) |
| `Doc.aspx?...&action=download` (with session) | 200 but **`text/html`, 66 KB** — useless |
| `Doc.aspx?...&download=1` (with session) | 200, **blank HTML body** — why nothing landed in `~/Downloads` |
| **`/personal/julia_shao_uhn_ca/_layouts/15/download.aspx?UniqueId=9D402A54-C88F-4779-8DD0-3EC4612F42AC`** | ✅ **200, `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`, 1,585,836 bytes, magic `50 4b 03 04`** |
| `/personal/.../_api/web/GetFileByServerRelativeUrl('/personal/julia_shao_uhn_ca/Documents/Current%20Biochemistry%20Schedule.xlsx')/$value` | ✅ also 200, `application/octet-stream`, same size |

**Use the `download.aspx?UniqueId=<GUID>` URL.** GUID = `9D402A54-C88F-4779-8DD0-3EC4612F42AC`.
Verified from inside the signed-in browser via `fetch(..., {credentials:'include'})`.

### Browser
- **Brave** holds 11 cookies for `universityhealthnetwork-my.sharepoint.com`.
  Cookie DB: `~/Library/Application Support/BraveSoftware/Brave-Browser/Default/Cookies`.
  Chrome has none, Safari has none. **Brave is the only workable browser here.**
- No MDM, no `/Library/Managed Preferences`, no extension-blocking policy. Unpacked
  extensions will load.
- The opencode browse extension is paired to Brave (`brave-yiannas-macbook-air`).

### Toolchain — Swift is impossible
- `xcode-select -p` → `/Library/Developer/CommandLineTools`. **No Xcode.**
- `swiftc` = `swiftlang-6.1.0.110.21`, CLT SDKs = `swiftlang-6.1.0.110.5`. Every compile fails
  with `this SDK is not supported by the compiler` + `redefinition of module 'SwiftBridging'`.
  All three SDKs tried. Fixing needs sudo + ~700 MB CLT reinstall.
- No `objc`/pyobjc. `python3` is `~/.local/bin/python3` (3.14.3).
- ⇒ **Use JXA** (`osascript -l JavaScript`). Built in, no build step.

### Calendars in Apple Calendar
`Home`, `Work`, `Deborah Mathers Psychotherapy Appointments`, `Zepp`, `Holidays in Canada`,
**`yiannazhang01@gmail.com`**, `FuYi - Fullchee & Yianna`, `Todoist` ×2, `Calendar`,
`Birthdays`, `Canada Holidays`, `Scheduled Reminders`, `Canadian Holidays`, `Siri Suggestions`

---

## 6. Why the two earlier designs died

### (a) Swift + EventKit — dead
Compile failure, §5. Cannot be worked around without a sudo reinstall of Xcode/CLT.
`resources/Sync.swift` is retained **only as a specification** for the JXA port — its logic
is correct, its language is unusable.

### (b) `127.0.0.1:8765` HTTP transport — dead
Tested live. Brave refused to deliver the POST and **hung instead of failing**:

1. `fetch("http://127.0.0.1:8765/health")` from a normal HTTPS page → promise **never settles**
2. A fire-and-forget variant → `window.__r` stays `{started:true}`; no success, no error
3. Daemon received **zero requests** (log confirmed), so it never reached the network
4. Screenshot of the tab shows a browser-chrome banner:
   > *"Keep OneDrive fully optimized. Select Allow to connect to local devices to keep things
   > speedy."* — **[Allow]**

That is the **Local Network Access** permission. It is rendered by the browser, not the page,
so **no script can dismiss it** — it needs a real human click. `mode:'no-cors'` does not help:
the request is blocked before it is sent.

**Consequence:** any design that has the extension talk to a local HTTP port is at the mercy of
a per-site permission prompt the user would have to click once per origin — and possibly again
after Brave updates. Do not build on it.

---

## 7. File inventory

| Path | Status | Notes |
|---|---|---|
| `resources/parse_schedule.py` | ✅ **Working** | 527 lines, stdlib only. `.xlsx` (multi-tab) or `.csv` → `events.json`. Verified on CSV exports → **71 events**. ⚠️ The xlsx reader path has **never been run** — no real `.xlsx` has ever landed on disk |
| `resources/codes.json` | ⚠️ **Needs user review** | 26 faithful entries from the Legend tab, 13 inferred (`"confidence":"guessed"`) |
| `resources/config.json` | ✅ | Correct `download.aspx` URL, browser, timeouts |
| `sync.sh` | ✅ **Working** | Orchestrator. `--parse-only` verified. Emits one JSON line. Honours `TARGET_CALENDAR` env var for testing |
| `resources/write_calendar.jxa` | ✅ **DONE, verified** | Create / update / delete / idempotency all pass. 71 real events at scale. See §7a |
| `extension/manifest.json` | ⚠️ **Must change** | Currently has `host_permissions` for `127.0.0.1`. Switch to `"permissions": ["nativeMessaging"]`, keep the single SharePoint path permission, **add a pinned `"key"`** |
| `extension/background.js` | ⚠️ **Must change** | `POST /sync` → `chrome.runtime.sendNativeMessage`. Rest is good (zip-magic check, badge ✓/!/…, alarm ml) |
| `extension/config.js` | ⚠️ | Drop `daemon`/`token`, keep the URL |
| `resources/biochemd.py` | ❌ **Delete** | Obsolete HTTP daemon. Delete `daemon.log`, `token`, `launchd/`, and the test-only `BIOCHEM_ALLOW_TEST` hack inside it |
| `resources/fetch_schedule.py` | 🗑️ **Obsolete** | Browser-download fetcher. Superseded by the extension |
| `resources/Sync.swift` | 📖 **Keep as spec only** | Port to JXA, then archive |
| `build.sh` | ❌ **Delete** | Swift build, fails. Replace with `osacompile` (step 3) |
| `resources/mkicon.py` | ✅ | Stdlib PNG icon generator |
| `install.sh` | ⚠️ **Rework** | Build app, generate extension key, write native messaging manifest, write extension config |
| `cache/events.json` | ✅ | 71 events from the CSV exports |

---

## 7a. `write_calendar.jxa` — built and verified

Three things cost real time to discover. **Do not change these back.**

1. **The class is `Calendar.Event`, NOT `Calendar.CalendarEvent`.**
   `Calendar.CalendarEvent` reports `typeof === "function"` but every call throws
   `CalendarEvent is not a valid class for application Calendar`. Pushing a plain
   property object (`cal.events.push({summary: …})`) also fails with `Can't make class.`
   Working form:
   ```js
   const ev = Calendar.Event({ summary: …, startDate: s, endDate: e,
                               alldayEvent: allDay, location: loc, description: notes });
   cal.events.push(ev);
   ```

2. **Calendar normalises all-day events to `00:00:00`–`23:59:59` on the same day.**
   If you write an all-day event with an end of *next-day midnight*, a timestamp
   comparison never converges and every run reports `updated: 1` forever. Compare the
   calendar *day* for all-day events (`sameDay`), and exact timestamps for timed ones.

3. **Per-event property reads are the performance killer.** 6 Apple Events × 71 events
   made an idempotent run take **70 s**. Bulk reads on the `whose` specifier cut it to
   **56 s**; the remaining cost is the `whose` query itself, not the reads. Do not add
   per-event reads back. A structured `{summary, startDate, …}` comparison would be
   faster still if it ever matters.

### Verified behaviour (scratch calendar, since deleted)

| Scenario | Result |
|---|---|
| First run, 3 events | `created: 3` |
| Re-run, nothing changed | `unchanged: 3` ← idempotent |
| Retime one, drop one | `updated: 1, deleted: 1, unchanged: 1` |
| Re-run to settle | `unchanged: 2` |
| 71 real events, first run | `created: 71` in **44 s** |
| 71 real events, re-run | `unchanged: 71` in **56 s** |
| Events missing the `biochem-sync-id:` marker | never touched |
| Target `yiannazhang01@gmail.com` | resolves exactly |
| Leakage into the real calendar | **zero** |

### Testing it safely

```bash
# create a throwaway calendar first, then:
TARGET_CALENDAR="Biochem Test" ./sync.sh --parse-only   # parse only
osascript -l JavaScript resources/write_calendar.jxa \
  cache/events.json "Biochem Test" "$PWD"               # write to scratch only
```
Delete the scratch calendar afterwards with
`osascript -e 'tell application "Calendar" to delete calendar "Biochem Test"'`.
Note that `Calendar.delete(calendarObject)` fails with `AppleEvent handler failed`,
but the AppleScript `delete calendar` form works.

---

## 8. Next steps (ordered)

### ~~Step 1 — `resources/write_calendar.jxa`~~ ✅ DONE

### Step 2 — `native_host.py`
- `read_exact(4)` → little-endian uint32 length → `read_exact(n)` → JSON
- Reply in the same framing
- Request: `{command:"sync", bytes:"<base64>", filename:"..."}`
  - Keep base64 under the **4 MB** extension→host limit; 1.58 MB raw ⇒ ~2.11 MB base64. **Fits,
    but not by much** — if the workbook grows past ~2.9 MB raw, chunk it across messages with
    a `seq`/`total` field
- Validate zip magic + presence of an `xl/` entry **before** writing
- Delegate to `sync.sh`. Return `{ok, parsed, calendar, created, updated, deleted, unchanged}`

### Step 3 — native messaging registration
Extension IDs for unpacked extensions are derived from the folder path, so they change if the
folder moves. **Pin the ID** by adding a `"key"` to `manifest.json`:

```bash
# 1. generate a key pair
openssl genrsa -out /tmp/ext.pem 2048
openssl rsa -in /tmp/ext.pem -pubout -outform DER -out /tmp/ext_pub.der
# 2. base64 → paste into manifest.json as "key"
base64 -i /tmp/ext_pub.der | tr -d '\n'
# 3. derive the 32-char extension id: sha256(DER), take first 16 bytes,
#    map each hex nibble 0-f -> a-p, then split into 4 groups of 8
```

Then:

```jsonc
// ~/Library/Application Support/BraveSoftware/Brave-Browser/NativeMessagingHosts/ca.uhn.biochemsync.json
{
  "name": "ca.uhn.biochemsync",
  "description": "Biochem schedule sync",
  "path": "/Users/yiannazhang/personal-projects/yianna-work-cal-sync/resources/native_host.py",
  "type": "stdio",
  "allowed_origins": ["chrome-extension://<PINNED_ID>/"]
}
```

`path` must be an executable file (shebang `#!/usr/bin/env python3`), not a directory.
Extension manifest needs `"permissions": ["nativeMessaging"]`.
**No restart of Brave needed** — but reload the extension after editing its manifest.

### Step 4 — rewrite `extension/background.js` transport
Replace the `fetch(CFG.daemon + "/sync", …)` block with:

```js
const b64 = btoa(String.fromCharCode(...new Uint8Array(buf))); // chunk this; spread overflows
const reply = await chrome.runtime.sendNativeMessage("ca.uhn.biochemsync",
                    { command: "sync", bytes: b64, filename: "schedule.xlsx" });
```

⚠️ `String.fromCharCode(...bigArray)` **overflows the stack** at ~100 k elements. Use a
loop in 8 KiB slices:
```js
let s = "";
for (let i = 0; i < buf.length; i += 8192)
  s += String.fromCharCode.apply(null, buf.subarray(i, i + 8192));
const b64 = btoa(s);
```

### Step 5 — `build.sh` → `osacompile`
```
osacompile -o build/BiochemSync.app -e 'do shell script "…/sync.sh"'
```
Patch `Contents/Info.plist` (`CFBundleIdentifier=ca.uhn.biochemsync`, `LSUIElement=true`),
install an icon from `resources/icon.png`. Double-clickable, no compiler.

### Step 6 — clean up
Delete `resources/biochemd.py`, `resources/fetch_schedule.py`, `resources/Sync.swift`,
`build.sh` (after porting), `daemon.log`, `token`, `launchd/`. Fix the stale
`~/BiochemSync` path in `fetch_schedule.py:105` if that file is kept.

### Step 7 — install and test
1. `./install.sh` → app, extension key, native messaging manifest, extension config
2. `brave://extensions` → Developer mode → **Load unpacked** → `…/yianna-work-cal-sync/extension`
3. Pin the icon; click it once
4. Expect badge `✓`, events in `yiannazhang01@gmail.com`, first run prompts for Calendar Automation
5. Check `cache/` for the real `.xlsx` → this also finally exercises the xlsx reader in
   `parse_schedule.py`, which is currently untested

### Step 8 — review the guessed codes
Generate `REVIEW.md` (logic already drafted in `Sync.swift`'s `writeReview`) and ask Yianna to
confirm these 13:

| Code | Current guess |
|---|---|
| `MS1`, `MS2` | Mass Spec 1 / 2, TGH 08:00–16:00 (mirrors `MS`) |
| `SD` | Study Day, all-day |
| `DO` | Day Off, all-day |
| `ED` | Education Day, all-day |
| `AUD` | Audit day, all-day |
| `V` | Vacation, all-day |
| `H1`, `H7` | **Unknown** — likely holiday credits |
| `G901` | **Unknown** — possibly a room/course code |
| `D`, `E`, `N` | Day / Evening / Night on the weekend rotation, TWH 07:30–15:30 / 15:30–23:30 / 23:30–07:30 |
| `X` | Not scheduled (`"skip": true`) |

Also confirm the suffix meanings `[t]`, `[c]`, `[std]` (on `A1c+`, `BG`, `MS2`, `EBG`, `D`,
`CC2`). They are **not** in the Legend tab. The parser strips them for lookup and keeps them
in the title; times inherit from the base code.

---

## 9. The user's fallback question: extension → own web app → Google Calendar API

**Question asked:** *"If it doesn't work, can I have the browser extension login to a web app
that I build which is connected to Google Calendar GCP services?"*

**Short answer: yes, it is buildable — but it is strictly worse here, and one detail makes it
actively painful.**

### Why it's worse

| | Extension → native host → Apple Calendar (current) | Extension → your web app → Google Calendar API |
|---|---|---|
| OAuth | none | required |
| Refresh token | n/a | **expires every 7 days in Testing mode** |
| Google review | none | sensitive-scope verification (privacy policy, domain verification, weeks) |
| Hosting | none | a deployed service + TLS |
| Works offline | yes | no |
| Setup | manifest + script | GCP project, OAuth client, consent screen, server, CORS, secrets |
| Events land in Google | yes, via CalDAV from Calendar.app | yes, directly |

### The decisive detail

`https://www.googleapis.com/auth/calendar.events` is a **sensitive** scope.

- Her account is **personal Gmail**, so an OAuth consent screen **cannot** be put in
  "Internal" mode (that requires Google Workspace) — this is the escape hatch that avoids all
  of the below, and it is unavailable.
- **External + Testing** ⇒ Google expires **refresh tokens after 7 days**. She would have to
  re-authorise weekly. Fatal for a hands-off sync.
- **External + Published** ⇒ sensitive-scope verification: privacy policy, verified domain,
  Google review. Weeks of waiting for a personal tool.
- `chrome.identity.getAuthToken` would sidestep token expiry (Chrome refreshes silently), but
  it needs the extension ID whitelisted in the OAuth client, and **Brave's support for
  `chrome.identity` is partial and unverified**. Do not bet the design on it.

### What makes it pointless

**`yiannazhang01@gmail.com` is already mounted in Apple Calendar.** Writing an event into it
via JXA → Calendar.app → CalDAV → Google puts it on her phone exactly like an API-created
event. The Google API adds a weekly-expiring OAuth dependency in exchange for nothing.

### When it *would* be the right answer

If the goal ever changes to "runs without this Mac" (phone-only, or a server-side cron), then
the extension is irrelevant anyway and the right build is a small backend with proper OAuth —
ideally on a Workspace account, or with a published+verified app so refresh tokens persist.
That is a different project. Record the idea; don't build it now.

---

## 10. Data format notes

**Tabs in the workbook:**
- `Bench Begin July25` — main matrix. Row 0 = weekday names, row 1 = dates (`25-Jul`…),
  then a row `Zhang | Yianna` with the shift codes. Columns 2..85 = Jul 25 → Oct 16, **2026**
  (year from the `Posted Jul 24, 2026` row; the *filename* mentions 2027 but that refers to the
  other tab).
- `2027 Weekend` — row 0 = `Jan 9-10`, `Jan 16-17`, …, **2027** (year from the sheet name).
  Blocks may be 2 days **or 4** (`Mar 26-29`); the parser expands full ranges.
- `Legend` — `Site, Shift Code, Bench Time, Bench Duties`. Only 26 codes; **18 codes used in
  the schedule are absent from it.**

**Times in Legend:** `0700-1500`, plus en-dash variant `0700 – 1500`, plus `1500-2300` and
`2300-0700`. Overnight = `end <= start` ⇒ roll one day (handled).

**`events.json`:**
```json
{
  "generated": "…", "person": "Zhang,Yianna",
  "events": [{
    "key": "2026-08-31|A1c+", "title": "A1c+",
    "start": "2026-08-31T08:00:00", "end": "2026-08-31T16:00:00",
    "allDay": false, "location": "TGH",
    "notes": "08:00–16:00  TGH\nDuties: …\n\nbiochem-sync-id: 2026-08-31|A1c+",
    "sheet": "Bench Begin July25", "confidence": "legend"
  }],
  "warnings": [], "unmapped": [], "guessed": []
}
```

---

## 11. Gotchas

- **Never write a `127.0.0.1` listener again.** Local Network Access will gate it and silently
  hang the caller. Native messaging only.
- **Pin the extension ID with `"key"`** — otherwise `allowed_origins` breaks whenever the
  folder moves.
- **Native messaging limits:** 4 MB extension→host, 1 MB host→extension (Chromium docs). A
  1.58 MB workbook ⇒ ~2.11 MB base64. Fits. Chunk if the workbook exceeds ~2.9 MB raw.
- **`String.fromCharCode(...bigArray)` overflows the stack.** Chunk in 8 KiB slices.
- **Verify zip magic** (`50 4B 03 04`) before parsing — a stale SharePoint session returns HTML
  with status **200**. This is the single most likely silent failure.
- **Zero events ⇒ abort.** Never delete marker events on an empty payload.
- **Only delete marker-bearing events.** She has many unrelated calendars.
- **`\xa0` is used as blank** in the sheet, not empty string. The parser normalises it.
- **Duplicate `Zhang, Yianna` rows** across tabs — take the first per sheet.
- **Brave must be open** for the weekly alarm. If closed Friday 18:00, it fires at next launch.
- **Unpacked extensions**: Brave nags "Disable developer mode extensions" after restarts.
  Harmless; click ✕. Fixing properly needs a signed `.crx` / Web Store listing — not worth it.
- **TCC:** first calendar write prompts for Automation permission, granted to the process that
  spawns `osascript` (Brave's native host). If the host path changes, expect a re-prompt.

---

## 12. Useful commands

```bash
cd ~/personal-projects/yianna-work-cal-sync

# parse only (verified working)
python3 resources/parse_schedule.py <xlsx-or-csvs> \
  --codes resources/codes.json --out cache/events.json --year 2026

# orchestrator, no calendar writes
./sync.sh <workbook> --parse-only

# list calendars from Calendar.app
osascript -e 'tell application "Calendar" to get name of every calendar'

# JXA smoke test for event creation (use a throwaway calendar!)
osascript -l JavaScript -e '
const app = Application("Calendar");
app.includeStandardAdditions = true;
app.calendars.name();'

# list Brave native messaging hosts
ls ~/Library/Application\ Support/BraveSoftware/Brave-Browser/NativeMessagingHosts/
```

---

## 13. Open questions for the user

1. Confirm the 13 inferred codes in §8 step 8.
2. Should `DO` (Day Off) create an all-day event, or be skipped like `X`? Currently `DO`
   creates one.
3. Should the double-clickable app do anything besides re-apply the last downloaded workbook?
   (It cannot trigger a fresh fetch — only the extension can.)
