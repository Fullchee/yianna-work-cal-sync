#!/usr/bin/env python3
"""
Download the Biochemistry Schedule .xlsx using a browser you're already signed
into. No credentials are stored anywhere.

Strategy: ask the running browser to open the SharePoint link with &download=1.
SharePoint sees the browser's existing session cookie and serves the file.
We then wait for it to appear in ~/Downloads and validate it's a real xlsx.

Exit codes:
  0  fresh copy in the cache dir
  10 browser never produced a file (not signed in? download blocked?)
  11 downloaded something that wasn't an xlsx (usually a sign-in HTML page)
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path

DEFAULT_URL = (
    "https://universityhealthnetwork-my.sharepoint.com/personal/"
    "julia_shao_uhn_ca/_layouts/15/download.aspx"
    "?UniqueId=9D402A54-C88F-4779-8DD0-3EC4612F42AC"
)

BROWSERS = [
    ("Brave Browser", "/Applications/Brave Browser.app"),
    ("Google Chrome", "/Applications/Google Chrome.app"),
    ("Microsoft Edge", "/Applications/Microsoft Edge.app"),
    ("Safari", "/Applications/Safari.app"),
]

NAME_HINTS = ("biochemistry", "schedule")
MIN_BYTES = 3000


def running_apps():
    try:
        out = subprocess.run(
            ["osascript", "-e",
             'tell application "System Events" to get name of every process '
             'whose background only is false'],
            capture_output=True, text=True, timeout=15).stdout
        return [p.strip() for p in out.split(",")]
    except Exception:
        return []


def choose_browser(pref):
    installed = {n: p for n, p in BROWSERS if os.path.isdir(p)}
    if pref and pref != "auto":
        for name in installed:
            if pref.lower() in name.lower():
                return name
    live = running_apps()
    for name in installed:
        if any(name.lower() in a.lower() for a in live):
            return name
    for name in ("Brave Browser", "Google Chrome", "Microsoft Edge", "Safari"):
        if name in installed:
            return name
    return None


def snapshot(directory):
    out = {}
    try:
        for p in Path(directory).iterdir():
            try:
                out[p.name] = p.stat().st_mtime
            except OSError:
                pass
    except OSError:
        pass
    return out


def interesting(name):
    low = name.lower()
    if not low.endswith(".xlsx"):
        return False
    return any(h in low for h in NAME_HINTS)


def looks_like_xlsx(path):
    if path.stat().st_size < MIN_BYTES:
        return False
    try:
        with zipfile.ZipFile(path) as zf:
            return any(n.startswith("xl/") for n in zf.namelist())
    except Exception:
        return False


def load_config():
    here = Path(__file__).resolve().parent
    for candidate in (here / "config.json",
                      Path.home() / "BiochemSync" / "resources" / "config.json"):
        if candidate.is_file():
            try:
                return json.loads(candidate.read_text(encoding="utf-8"))
            except Exception:
                pass
    return {}


def main():
    cfg = load_config()
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--url", default=cfg.get("sharepoint_url", DEFAULT_URL))
    ap.add_argument("--browser", default=cfg.get("browser", "auto"))
    ap.add_argument("--timeout", type=int,
                    default=cfg.get("fetch_timeout_seconds", 120))
    ap.add_argument("--downloads", default=str(Path.home() / "Downloads"))
    ap.add_argument("--no-open", action="store_true",
                    help="skip launching the browser; just look for the file")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    downloads = Path(args.downloads)

    before = snapshot(downloads)

    if not args.no_open:
        browser = choose_browser(args.browser)
        if not browser:
            print(json.dumps({"ok": False, "code": 10,
                              "error": "no supported browser installed"}))
            return 10
        url = args.url
        if "download=1" not in url:
            url += ("&" if "?" in url else "?") + "download=1"
        subprocess.run(["open", "-a", browser, url], check=False,
                       capture_output=True)
        print(f"asked {browser} for the workbook", file=sys.stderr)

    deadline = time.time() + args.timeout
    found = None
    while time.time() < deadline:
        for p in downloads.iterdir():
            if not interesting(p.name):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            new_or_changed = before.get(p.name) != st.st_mtime
            if not new_or_changed:
                continue
            if st.st_size < MIN_BYTES:
                continue                     # still downloading
            if p.name.lower().endswith((".crdownload", ".download", ".part")):
                continue
            found = p
            break
        if found:
            break
        time.sleep(2)

    if not found:
        print(json.dumps({
            "ok": False, "code": 10,
            "error": "no new .xlsx appeared in Downloads. If you're not signed "
                     "into SharePoint in that browser, open the link manually "
                     "once and sign in, then run again."
        }))
        return 10

    # give the browser a beat to release the file handle
    time.sleep(1)
    if not looks_like_xlsx(found):
        print(json.dumps({
            "ok": False, "code": 11,
            "error": f"{found.name} was not a valid workbook — SharePoint "
                     f"probably served a sign-in page instead.",
            "file": str(found)
        }))
        return 11

    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    dest = out_dir / f"schedule-{stamp}.xlsx"
    shutil.copy2(found, dest)

    # keep the cache tidy: only the three newest workbooks
    olds = sorted(out_dir.glob("schedule-*.xlsx"),
                  key=lambda p: p.stat().st_mtime, reverse=True)
    for p in olds[3:]:
        try:
            p.unlink()
        except OSError:
            pass

    print(json.dumps({"ok": True, "file": str(dest),
                      "bytes": dest.stat().st_size}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
