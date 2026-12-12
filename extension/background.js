/* Biochem Schedule Sync — background service worker.
 *
 * Does exactly one thing: fetch one workbook from one SharePoint URL using
 * the browser's existing session, then POST the bytes to the local daemon.
 *
 * It reads no pages, injects no scripts, and holds no cookie values.
 */

importScripts("config.js");

const CFG = self.BIOCHEM_CONFIG;
const ALARM = "biochem-weekly";
const RESULT_KEY = "lastResult";

// ---------------------------------------------------------------- scheduling

function nextFridayEvening() {
  const now = new Date();
  const d = new Date(now);
  d.setHours(18, 0, 0, 0);
  // 5 = Friday
  while (d.getDay() !== 5 || d.getTime() <= now.getTime()) {
    d.setDate(d.getDate() + 1);
    d.setHours(18, 0, 0, 0);
  }
  return d.getTime();
}

function ensureAlarm() {
  chrome.alarms.get(ALARM, (existing) => {
    if (existing) return;
    chrome.alarms.create(ALARM, {
      when: nextFridayEvening(),
      periodInMinutes: 7 * 24 * 60
    });
  });
}

chrome.runtime.onInstalled.addListener(() => {
  ensureAlarm();
  run("installed");
});

chrome.runtime.onStartup.addListener(ensureAlarm);

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM) run("schedule");
});

// Clicking the toolbar icon is the manual "sync now".
chrome.action.onClicked.addListener(() => run("clicked"));

// ---------------------------------------------------------------- the work

function badge(text, color) {
  chrome.action.setBadgeText({ text });
  if (color) chrome.action.setBadgeBackgroundColor({ color });
}

function remember(result) {
  chrome.storage.local.set({ [RESULT_KEY]: { ...result, at: Date.now() } });
}

async function run(trigger) {
  badge("…", "#5b6ba8");
  try {
    const res = await fetch(CFG.url, {
      credentials: "include",
      redirect: "follow",
      cache: "no-store"
    });

    if (!res.ok) throw new Error(`SharePoint returned ${res.status}`);

    const buf = new Uint8Array(await res.arrayBuffer());

    // A real xlsx is a zip: 50 4B 03 04
    const isZip = buf[0] === 0x50 && buf[1] === 0x4b &&
                  buf[2] === 0x03 && buf[3] === 0x04;
    if (!isZip) {
      throw new Error(
        `Got ${buf.length} bytes of ${res.headers.get("content-type") || "unknown"} ` +
        `instead of a workbook — your SharePoint session has probably expired. ` +
        `Open the schedule in a tab and sign in, then click again.`
      );
    }

    const up = await fetch(CFG.daemon + "/sync", {
      method: "POST",
      headers: {
        "Content-Type":
          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "X-Biochem-Token": CFG.token
      },
      body: buf
    });

    const payload = await up.json().catch(() => ({}));
    if (!up.ok || !payload.ok) {
      throw new Error(payload.error || `local sync failed (${up.status})`);
    }

    const s = payload.summary || {};
    const parts = [];
    if (s.created) parts.push(`${s.created} new`);
    if (s.updated) parts.push(`${s.updated} updated`);
    if (s.deleted) parts.push(`${s.deleted} removed`);
    const detail = parts.join(", ") || "nothing changed";
    const warn = (s.unmapped || []).length ? ` · ${s.unmapped.length} unmapped` : "";

    badge("✓", "#1f7a3f");
    setTimeout(() => badge(""), 60000);

    remember({ ok: true, trigger, at: Date.now(), detail, warn,
               stale: !!s.stale, calendar: s.calendar });
    console.log(`[biochem] ${trigger}: ${detail}${warn}`);
  } catch (err) {
    const msg = String(err && err.message ? err.message : err);
    badge("!", "#b3261e");
    remember({ ok: false, trigger, at: Date.now(), error: msg });
    console.error(`[biochem] ${trigger} failed: ${msg}`);
  }
}
