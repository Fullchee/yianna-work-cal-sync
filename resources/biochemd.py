#!/usr/bin/env python3
"""
biochemd — loopback receiver for the Biochem Sync browser extension.

The extension (running inside Brave, with your SharePoint session) fetches the
workbook and POSTs the raw bytes here. This process writes them to the cache,
runs the parser, then hands off to BiochemSync.app to write the calendar.

Listens on 127.0.0.1 only. No CORS headers are ever sent, so ordinary web pages
cannot reach it; only the extension (which has host_permissions) can, and only
with the shared token.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path.home() / "personal-projects" / "yianna-work-cal-sync"
CACHE = ROOT / "cache"
RES = ROOT / "resources"
TOKEN_FILE = ROOT / "token"
LOG_FILE = ROOT / "daemon.log"
SUMMARY_FILE = CACHE / "last-summary.json"

MAX_BODY = 64 * 1024 * 1024
SYNC_SH = ROOT / "sync.sh"

_lock = threading.Lock()


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
    print(line, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def load_config():
    p = RES / "config.json"
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def read_token():
    if TOKEN_FILE.is_file():
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    return ""


def sync_script():
    if SYNC_SH.is_file() and os.access(SYNC_SH, os.X_OK):
        return SYNC_SH
    return None


def is_workbook(path):
    try:
        if path.stat().st_size < 3000:
            return False
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            return any(n.startswith("xl/") for n in names)
    except Exception:
        return False


def store_and_sync(raw: bytes):
    """Write the uploaded workbook, parse it, and update the calendar."""
    CACHE.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    dest = CACHE / f"schedule-{stamp}.xlsx"
    dest.write_bytes(raw)

    if not is_workbook(dest):
        dest.unlink(missing_ok=True)
        raise ValueError("uploaded file is not a valid .xlsx workbook")

    cfg = load_config()
    keep = int(cfg.get("max_cache_copies", 5))
    olds = sorted(CACHE.glob("schedule-*.xlsx"),
                  key=lambda p: p.stat().st_mtime, reverse=True)
    for p in olds[keep:]:
        p.unlink(missing_ok=True)

    # parse + calendar, via the orchestrator
    script = sync_script()
    if not script:
        raise RuntimeError("sync.sh not found")
    cmd = [str(script), str(dest)]
    if os.environ.get("BIOCHEM_PARSE_ONLY") == "1":
        cmd.append("--parse-only")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    log(f"sync rc={proc.returncode} {proc.stdout.strip()[:400]} {proc.stderr.strip()[:400]}")
    try:
        summary = json.loads(proc.stdout.strip().splitlines()[-1])
    except Exception:
        raise RuntimeError(proc.stdout.strip()[:300] or proc.stderr.strip()[:300])
    if not summary.get("ok"):
        raise RuntimeError(summary.get("error") or "sync failed")
    return summary


class Handler(BaseHTTPRequestHandler):
    server_version = "biochemd/1.0"

    def log_message(self, fmt, *args):
        log("%s - %s" % (self.address_string(), fmt % args))

    def _no_cors(self):
        # deliberately no Access-Control-Allow-Origin: keeps ordinary web pages out
        self.send_header("Cache-Control", "no-store")

    def _send(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self._no_cors()
        self.end_headers()
        self.wfile.write(body)

    def _authorised(self):
        # TEST-ONLY escape hatch, enabled with BIOCHEM_ALLOW_TEST=1.
        # Never set this in the launchd plist.
        if os.environ.get("BIOCHEM_ALLOW_TEST") == "1":
            from urllib.parse import urlparse, parse_qs
            q = parse_qs(urlparse(self.path).query)
            if q.get("token", [""])[0] == read_token():
                return True
        origin = self.headers.get("Origin", "")
        if not origin.startswith("chrome-extension://"):
            log(f"rejected origin: {origin!r}")
            return False
        expected = read_token()
        if expected and self.headers.get("X-Biochem-Token") != expected:
            log("rejected: bad token")
            return False
        return True

    def do_GET(self):
        if self.path.startswith("/health"):
            self._send(200, {"ok": True, "sync": bool(sync_script()),
                             "daemon": True})
        elif self.path.startswith("/status"):
            if SUMMARY_FILE.is_file():
                try:
                    self._send(200, json.loads(SUMMARY_FILE.read_text(encoding="utf-8")))
                    return
                except Exception:
                    pass
            self._send(200, {})
        else:
            self._send(404, {"ok": False, "error": "not found"})

    def do_OPTIONS(self):
        # Never grant CORS. Extensions don't need it.
        self.send_response(204)
        self._no_cors()
        self.end_headers()

    def do_POST(self):
        if not self.path.startswith("/sync"):
            self._send(404, {"ok": False, "error": "not found"})
            return
        if not self._authorised():
            self._send(403, {"ok": False, "error": "not authorised"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send(400, {"ok": False, "error": "bad length"})
            return
        if length <= 0 or length > MAX_BODY:
            self._send(413, {"ok": False, "error": "bad or oversized body"})
            return

        raw = b""
        while len(raw) < length:
            chunk = self.rfile.read(min(65536, length - len(raw)))
            if not chunk:
                break
            raw += chunk

        if not _lock.acquire(blocking=False):
            self._send(429, {"ok": False, "error": "a sync is already running"})
            return
        try:
            summary = store_and_sync(raw)
            self._send(200, {"ok": True, "bytes": len(raw), "summary": summary})
        except Exception as exc:
            log(f"sync failed: {exc}")
            self._send(500, {"ok": False, "error": str(exc)})
        finally:
            _lock.release()


def main():
    port = int(load_config().get("daemon_port", 8765))
    if not read_token():
        log("WARNING: no token file — every extension request will be accepted")
    log(f"listening on 127.0.0.1:{port}")
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
