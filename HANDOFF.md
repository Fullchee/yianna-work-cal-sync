# HANDOFF — Biochem Schedule → macOS Calendar sync

**Rev 4** · 2026-12-11 · Yianna's MacBook Air (macOS 15.5, arm64)
**Project root:** `~/personal-projects/yianna-work-cal-sync`
**Repo:** `https://github.com/Fullchee/yianna-work-cal-sync.git` (branch policy: see `AGENTS.md`)

---

## 0. Resume here

Two of four components are built and verified. Two remain.

| Component | State |
|---|---|
| `resources/parse_schedule.py` — workbook → events JSON | ✅ works (71 events) |
| `resources/write_calendar.jxa` — events JSON → Apple Calendar | ✅ works, verified |
| `resources/native_host.py` — extension ⇄ sync bridge | ❌ **not written** |
| `extension/*` — fetch the workbook with Brave's session | ⚠️ written, **wrong transport**, never loaded |

**Nothing has been written to Yianna's real calendar.** All testing used a throwaway
calendar named `Biochem Test`, which has been deleted. Zero marker events exist in
`yiannazhang01@gmail.com` (verified).

**Immediate next action:** write `native_host.py` (§10, Step 1), then fix the extension
transport (§10, Step 2). Everything downstream is already working.

**To write the real calendar right now** (this is the one command nobody has run):

```bash
cd ~/personal-projects/yianna-work-cal-sync
./sync.sh "/Users/yiannazhang/Desktop/Current Biochemistry Schedule(Bench Begin July25).csv" \
          "/Users/yiannazhang/Desktop/Current Biochemistry Schedule(2027 Weekend).csv"
```

That would create ~71 events in `yiannazhang01@gmail.com` in about 45 s. It is **safe to
re-run** — it is idempotent, and it only ever touches events carrying a `biochem-sync-id:`
marker. Confirm with the user before doing it.

---

## 1. What this is

Yianna is a medical lab technologist at UHN. Her shift schedule lives in a SharePoint
Excel workbook, republished roughly every Friday:

```
https://universityhealthnetwork-my.sharepoint.com/personal/julia_shao_uhn_ca/...
  .../Current Biochemistry Schedule.xlsx
```

She wants those bench shifts to appear as events in macOS Calendar, on this computer, with
no terminal, no manual copying, and no download or save dialog. Copilot cannot create
calendar events. This is the replacement.

---

## 2. Hard constraints (stated by the user — do not violate)

| # | Constraint | Consequence |
|---|---|---|
| 1 | **No terminal invocation** to trigger a sync | Needs a GUI trigger: toolbar click and/or double-clickable `.app` |
| 2 | **No file download, no save dialog** | Bytes must move in memory. She explicitly refused to disable "Ask where to save each file" |
| 3 | Target calendar is **`yiannazhang01@gmail.com`** | Verified present in Apple Calendar (Google/CalDAV mount) |
| 4 | **One event per calendar day** | Do not merge consecutive identical shifts |
| 5 | Unknown legend codes: **"infer from patterns, I'll correct later"** | Guessed mappings are fine, but must be surfaced for review |
| 6 | Triggers: **Dock/Desktop app + Shortcuts + weekly automatic** | Weekly auto = extension `chrome.alarms` |
| 7 | Work lives in **`~/personal-projects`** | Project is at `~/personal-projects/yianna-work-cal-sync` |
| 8 | Commit to **`main`** only | See `AGENTS.md` |

---

## 3. Architecture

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
│ native_host.py               │  ← NOT WRITTEN YET
│  receives bytes              │  registered via NativeMessagingHosts manifest
│  → cache/schedule-*.xlsx     │
│  → sync.sh                   │
└──────────────┬───────────────┘
               ▼
┌──────────────────────────────┐
│ sync.sh                      │  ✅ works
│  → parse_schedule.py         │  ✅ works
│  → write_calendar.jxa        │  ✅ works
└──────────────────────────────┘
```

**No launchd daemon. No listening port. No shared token. No CORS.** The browser alarm is the
scheduler; the native host is a short-lived child process of the browser.

A separate double-clickable `BiochemSync.app` (built with `osacompile`, §10 Step 4) re-applies
the last downloaded workbook. It cannot trigger a *fresh* fetch — only the extension can.

---

## 4. Decisions and reasoning

- **No LLM in the hot path.** The mapping is a lookup table. An LLM drifts on times
  (`0700 – 1500` with an en-dash, overnight shifts). Deterministic only. The opencode zen
  credit is not needed. Optional later: a model that only *proposes* mappings for brand-new
  codes, writing to `pending_codes.txt` for human approval.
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

## 5. Verified environment facts — DO NOT RE-DERIVE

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
  Chrome has none. Safari has none. **Brave is the only workable browser here.**
- No MDM: `/Library/Managed Preferences` is empty, `profiles -P` shows nothing, no Brave
  `ExtensionInstallBlocklist`. Unpacked extensions will load.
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

### Git
- `origin` = `https://github.com/Fullchee/yianna-work-cal-sync.git`
- A **global** rule `url.git@github.com:.insteadOf https://github.com/` rewrites it to SSH, so
  pushes actually go over SSH. `git remote -v` therefore prints the SSH form. SSH auth works
  as `Fullchee`. Leave the global rule alone unless the user asks.

---

## 6. Dead ends — do not revisit

### (a) Swift + EventKit — dead
Compile failure, §5. `resources/Sync.swift` is retained **only as a specification**; its logic
is correct, its language is unusable. The JXA port is complete, so it can now be archived.

### (b) `127.0.0.1:8765` HTTP transport — dead
Tested live. Brave refused to deliver the POST and **hung instead of failing**:

1. `fetch("http://127.0.0.1:8765/health")` from an HTTPS page → promise **never settles**
2. Fire-and-forget variant → `window.__r` stays `{started:true}`; no success, no error
3. Daemon received **zero requests** (log confirmed) — it never reached the network
4. Screenshot of the tab shows a browser-chrome banner:
   > *"Keep OneDrive fully optimized. Select Allow to connect to local devices to keep things
   > speedy."* — **[Allow]**

That is the **Local Network Access** permission. It is rendered by the browser, not the page,
so **no script can dismiss it** — it needs a real human click. `mode:'no-cors'` does not help;
the request is blocked before it is sent.

**Consequence:** any design where the extension talks to a local HTTP port is at the mercy of a
per-site permission prompt. Do not build on it. Native messaging only.

### (c) Drive the download through the browser — dead
`open -a "Brave Browser" "<download.aspx URL>"` produced no file in `~/Downloads` within 90 s,
and a CDP/extension-driven tab renders the response as a blank page without committing it. The
user also refuses the save dialog. This is why the bytes must never touch the filesystem as a
download.

### (d) Google Calendar API via a web app — analysed, not recommended
See §12.

---

## 7. File inventory

| Path | Status | Notes |
|---|---|---|
| `resources/parse_schedule.py` | ✅ **Working** | 527 lines, stdlib only. `.xlsx` (multi-tab) or `.csv` → `events.json`. Verified on the CSV exports → **71 events**. ⚠️ The **xlsx reader has never been run** — no real `.xlsx` has ever reached disk |
| `resources/codes.json` | ⚠️ **Needs user review** | 26 faithful entries from the Legend tab, 13 inferred (`"confidence":"guessed"`). See §10 Step 6 |
| `resources/config.json` | ✅ | Correct `download.aspx` URL. The `daemon_port` key is vestigial |
| `resources/write_calendar.jxa` | ✅ **DONE, verified** | Create / update / delete / idempotency all pass at 71 events. See §8 |
| `sync.sh` | ✅ **Working** | Orchestrator. `--parse-only` and `TARGET_CALENDAR` env var verified. Emits one JSON line |
| `extension/manifest.json` | ⚠️ **Must change** | Still has `host_permissions` for `127.0.0.1`. Replace with `"permissions": ["nativeMessaging"]`, keep the single SharePoint path permission, **add a pinned `"key"`** |
| `extension/background.js` | ⚠️ **Must change** | `POST /sync` → `chrome.runtime.sendNativeMessage`. The rest is good (zip-magic check, badge ✓/!/…, weekly alarm) |
| `extension/config.js` | ⚠️ | Drop `daemon`/`token`, keep the URL |
| `resources/native_host.py` | ❌ **NOT WRITTEN** | The main remaining task. §10 Step 1 |
| `resources/biochemd.py` | ❌ **Delete** | Obsolete HTTP daemon. Also delete `daemon.log`, `token`, `launchd/`, and its `BIOCHEM_ALLOW_TEST` hack |
| `resources/fetch_schedule.py` | 🗑️ **Obsolete** | Browser-download fetcher. Superseded by the extension |
| `resources/Sync.swift` | 📖 **Archive** | Spec only; the JXA port is done |
| `build.sh` | ❌ **Delete** | Swift build, fails. Replace with `osacompile` (§10 Step 4) |
| `resources/mkicon.py` | ✅ | Stdlib PNG icon generator |
| `install.sh` | ⚠️ **Rework** | Build app, generate extension key, write native messaging manifest, write extension config |
| `AGENTS.md` | ✅ | Branch policy (main only) + hard rules |
| `cache/events.json` | ✅ | 71 events, regenerated from the CSV exports. **Stale** — predates a real workbook |

---

## 8. `write_calendar.jxa` — reference

Three discoveries cost real time. **Do not change these back.**

1. **The class is `Calendar.Event`, NOT `Calendar.CalendarEvent`.**
   `Calendar.CalendarEvent` reports `typeof === "function"` but every call throws
   `CalendarEvent is not a valid class for application Calendar`. Pushing a plain property
   object (`cal.events.push({summary: …})`) also fails with `Can't make class.` Working form:
   ```js
   const ev = Calendar.Event({ summary: …, startDate: s, endDate: e,
                               alldayEvent: allDay, location: loc, description: notes });
   cal.events.push(ev);
   ```

2. **Calendar normalises all-day events to `00:00:00`–`23:59:59` on the same day.**
   Write an all-day event with an end of *next-day midnight* and a timestamp comparison never
   converges — every run reports `updated: 1` forever. Compare the calendar *day* for all-day
   events (`sameDay`), exact timestamps for timed ones.

3. **Per-event property reads are the performance killer.** 6 Apple Events × 71 events made an
   idempotent run take **70 s**. Bulk reads on the `whose` specifier cut it to **56 s**; the
   remaining cost is the `whose` query itself. Do not add per-event reads back.

### Verified behaviour (throwaway calendar, since deleted)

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
cd ~/personal-projects/yianna-work-cal-sync
osascript -l JavaScript -e '
  const C = Application("Calendar");
  C.calendars.push(C.Calendar({name: "Biochem Test"})); "made"'

osascript -l JavaScript resources/write_calendar.jxa \
  cache/events.json "Biochem Test" "$PWD"

osascript -e 'tell application "Calendar" to delete calendar "Biochem Test"'
```

Note: `Calendar.delete(calendarObject)` fails with `AppleEvent handler failed` — but the
AppleScript `delete calendar` form works. Deleting the *events* first is not required.

---

## 9. Data format

**Tabs in the workbook:**
- `Bench Begin July25` — main matrix. Row 0 = weekday names, row 1 = dates (`25-Jul`…), then a
  row `Zhang | Yianna` with the shift codes. Columns 2..85 = Jul 25 → Oct 16, **2026** (year
  from the `Posted Jul 24, 2026` row; the *filename* mentions 2027 but that refers to the other
  tab).
- `2027 Weekend` — row 0 = `Jan 9-10`, `Jan 16-17`, …, **2027** (year from the sheet name).
  Blocks may be 2 days **or 4** (`Mar 26-29`); the parser expands full ranges.
- `Legend` — `Site, Shift Code, Bench Time, Bench Duties`. Only 26 codes; **18 codes used in the
  schedule are absent from it.**

**Times in Legend:** `0700-1500`, plus an en-dash variant `0700 – 1500`, plus `1500-2300` and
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

## 10. Next steps (ordered)

### Step 1 — `resources/native_host.py`  ← **the blocker**
- Speak Chrome native messaging: read 4 bytes (little-endian uint32 length), read that many
  bytes, parse JSON. Reply in the same framing, then exit.
- Request shape: `{command:"sync", bytes:"<base64>", filename:"schedule.xlsx"}`
- **Size limit:** 4 MB extension→host, 1 MB host→extension. A 1.58 MB workbook ⇒ ~2.11 MB
  base64. Fits, but not by much. If the workbook exceeds ~2.9 MB raw, chunk it with
  `seq`/`total` fields.
- Validate zip magic (`50 4B 03 04`) **and** the presence of an `xl/` entry before writing.
- Write `cache/schedule-<stamp>.xlsx`, then delegate to `./sync.sh <file>`.
- Return `{ok, parsed, calendar, created, updated, deleted, unchanged}`.
- Must be an executable file with `#!/usr/bin/env python3`, not a wrapper script that the
  browser cannot exec.

### Step 2 — pin the extension ID and register the host
Unpacked extension IDs are derived from the folder path, so they change if the folder moves.
**Pin the ID** with a `"key"` in `manifest.json`:

```bash
openssl genrsa -out /tmp/ext.pem 2048
openssl rsa -in /tmp/ext.pem -pubout -outform DER -out /tmp/ext_pub.der
base64 -i /tmp/ext_pub.der | tr -d '\n'          # → manifest.json "key"
# extension id = sha256(DER), first 16 bytes, hex nibbles 0-f → a-p, 4 groups of 8
```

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

Extension manifest needs `"permissions": ["nativeMessaging"]`. No Brave restart needed — but
reload the extension after editing its manifest.

### Step 3 — rewrite the extension transport
Replace the `fetch(CFG.daemon + "/sync", …)` block in `background.js`:

```js
let s = "";
for (let i = 0; i < buf.length; i += 8192)
  s += String.fromCharCode.apply(null, buf.subarray(i, i + 8192));
const reply = await chrome.runtime.sendNativeMessage("ca.uhn.biochemsync",
                    { command: "sync", bytes: btoa(s), filename: "schedule.xlsx" });
```

⚠️ `String.fromCharCode(...bigArray)` **overflows the stack** at ~100 k elements. The 8 KiB
slice loop above is required.

### Step 4 — `build.sh` → `osacompile`
```
osacompile -o build/BiochemSync.app -e 'do shell script "…/sync.sh"'
```
Patch `Contents/Info.plist` (`CFBundleIdentifier=ca.uhn.biochemsync`, `LSUIElement=true`),
install an icon from `resources/icon.png`. Double-clickable, no compiler.

### Step 5 — clean up
Delete `resources/biochemd.py`, `resources/fetch_schedule.py`, `resources/Sync.swift`,
`build.sh`, `daemon.log`, `token`, `launchd/`.

### Step 6 — install and test
1. `./install.sh` → app, extension key, native messaging manifest, extension config
2. `brave://extensions` → Developer mode → **Load unpacked** → `…/yianna-work-cal-sync/extension`
3. Pin the icon; click it once
4. Expect badge `✓` and ~71 events in `yiannazhang01@gmail.com`. First write prompts for a macOS
   **Automation** permission ("… wants to control Calendar") — approve once
5. Check `cache/` for the real `.xlsx` — this also finally exercises the untested xlsx reader

### Step 7 — review the guessed codes
Generate `REVIEW.md` and ask Yianna to confirm these 13:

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

Also confirm the suffixes `[t]`, `[c]`, `[std]` (on `A1c+`, `BG`, `MS2`, `EBG`, `D`, `CC2`).
They are **not** in the Legend tab. The parser strips them for lookup and keeps them in the
title; times inherit from the base code.

---

## 11. Gotchas

- **Never write a `127.0.0.1` listener again.** Local Network Access gates it and silently hangs
  the caller. Native messaging only.
- **Pin the extension ID with `"key"`** — otherwise `allowed_origins` breaks whenever the folder
  moves.
- **Verify zip magic** (`50 4B 03 04`) before parsing — a stale SharePoint session returns HTML
  with status **200**. This is the single most likely silent failure.
- **Zero events ⇒ abort.** Never delete marker events on an empty payload.
- **Only delete marker-bearing events.** She has many unrelated calendars.
- **`\xa0` is used as blank** in the sheet, not empty string. The parser normalises it.
- **Duplicate `Zhang, Yianna` rows** across tabs — take the first per sheet.
- **Brave must be open** for the weekly alarm. If closed Friday 18:00, it fires at next launch.
- **Unpacked extensions**: Brave nags "Disable developer mode extensions" after restarts.
  Harmless. Fixing properly needs a signed `.crx` / Web Store listing — not worth it.
- **TCC:** the first calendar write prompts for Automation permission, granted to the process
  that spawns `osascript` (i.e. the native host). If the host path changes, expect a re-prompt.
- **Calendar writes are slow on purpose.** ~45 s for 71 events. Do not let an MV3 service worker
  time out mid-write — `sendNativeMessage` keeps the worker alive while the reply is pending,
  but avoid adding extra awaits around it.

---

## 12. The Google Calendar API question (answered, do not re-litigate)

**Asked:** *"Could the extension log into a web app I build, connected to Google Calendar GCP
services?"* — Yes, buildable, but strictly worse here.

| | Extension → native host → Apple Calendar | Extension → your web app → Google Calendar API |
|---|---|---|
| OAuth | none | required |
| Refresh token | n/a | **expires every 7 days in Testing mode** |
| Google review | none | sensitive-scope verification (privacy policy, verified domain, weeks) |
| Hosting | none | a deployed service + TLS |
| Works offline | yes | no |
| Events land in Google | yes, via CalDAV from Calendar.app | yes, directly |

The decisive detail: `https://www.googleapis.com/auth/calendar.events` is a **sensitive scope**.

- Her account is **personal Gmail**, so the OAuth consent screen **cannot** use "Internal" mode
  (Workspace only) — the one escape hatch.
- **External + Testing** ⇒ refresh tokens expire after **7 days**. Weekly re-authorisation.
- **External + Published** ⇒ sensitive-scope verification: privacy policy, verified domain,
  Google review.
- `chrome.identity.getAuthToken` would dodge expiry but needs the extension ID whitelisted in
  the OAuth client, and **Brave's `chrome.identity` support is partial and unverified**.

And it buys nothing: `yiannazhang01@gmail.com` is already mounted in Apple Calendar, so a JXA
write reaches her phone via CalDAV identically. Only revisit if the requirement changes to
"runs without this Mac".

---

## 13. Commands

```bash
cd ~/personal-projects/yianna-work-cal-sync

# parse only
./sync.sh <xlsx-or-csvs> --parse-only

# full sync from a workbook
./sync.sh <xlsx>

# full sync from the newest cached workbook
./sync.sh

# list calendars
osascript -e 'tell application "Calendar" to get name of every calendar'

# last result
cat cache/last-summary.json
```

---

## 14. Open questions for the user

1. Confirm the 13 inferred codes in §10 Step 7.
2. Should `DO` (Day Off) create an all-day event, or be skipped like `X`? Currently `DO`
   creates one.
3. Should the double-clickable app do anything besides re-apply the last downloaded workbook?
   (It cannot trigger a fresh fetch — only the extension can.)
