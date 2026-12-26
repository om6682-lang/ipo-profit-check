#!/usr/bin/env python3
"""
Local / VPS server for IPO Profit Check Auto-Update App.
- Serves public/ static files (PWA ready)
- Provides REST API:
    GET  /api/ipos      -> live public/data/ipos.json
    GET  /api/status    -> last sync metadata
    POST /api/refresh   -> trigger immediate sync via scripts/update_ipos.py
    POST /api/override  -> persist user RHP ratios / notes to data/user_overrides.json
- Runs an automatic background sync scheduler (default every 12 hours)
"""

from __future__ import annotations

import functools
import http.server
import json
import os
import sys
import threading
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = ROOT_DIR / "public"
DATA_FILE = PUBLIC_DIR / "data" / "ipos.json"
OVERRIDES_FILE = ROOT_DIR / "data" / "user_overrides.json"

sys.path.insert(0, str(ROOT_DIR / "scripts"))
import update_ipos  # noqa: E402

SYNC_LOCK = threading.Lock()
AUTO_SYNC_HOURS = float(os.environ.get("AUTO_SYNC_HOURS", "12"))


def safe_sync() -> dict:
    with SYNC_LOCK:
        return update_ipos.run_sync()


def scheduler_loop() -> None:
    interval = max(300, int(AUTO_SYNC_HOURS * 3600))
    while True:
        time.sleep(interval)
        try:
            safe_sync()
        except Exception as exc:
            print(f"[scheduler] Error during auto-sync: {exc}", file=sys.stderr)


class AppHandler(http.server.SimpleHTTPRequestHandler):
    def _send_json(self, payload: dict, code: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/api/ipos":
            if not DATA_FILE.exists():
                safe_sync()
            data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            self._send_json(data)
            return
        if path == "/api/status":
            if DATA_FILE.exists():
                data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
                self._send_json({
                    "updatedAt": data.get("updatedAt"),
                    "updatedAtIST": data.get("updatedAtIST"),
                    "nextScheduledIST": f"Every {AUTO_SYNC_HOURS:g}h + Daily Cron",
                    "source": data.get("source"),
                    "lastSyncStatus": data.get("lastSyncStatus"),
                    "syncMessage": data.get("syncMessage"),
                    "totalCount": len(data.get("ipos", [])),
                    "syncHistory": data.get("syncHistory", [])[:10],
                })
            else:
                self._send_json({"lastSyncStatus": "missing", "totalCount": 0}, 404)
            return
        super().do_GET()

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/api/refresh":
            try:
                data = safe_sync()
                self._send_json({"ok": True, "data": data})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/override":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
                ipo_id = str(body.get("id", "")).strip()
                patch = body.get("patch")
                if not ipo_id or not isinstance(patch, dict):
                    self._send_json({"ok": False, "error": "id and patch dict required"}, 400)
                    return
                with SYNC_LOCK:
                    overrides = update_ipos.load_json(OVERRIDES_FILE, {})
                    overrides[ipo_id] = {**(overrides.get(ipo_id) or {}), **patch}
                    OVERRIDES_FILE.parent.mkdir(parents=True, exist_ok=True)
                    OVERRIDES_FILE.write_text(json.dumps(overrides, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    data = update_ipos.run_sync()
                self._send_json({"ok": True, "data": data})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        self._send_json({"error": "Not found"}, 404)

    def log_message(self, fmt: str, *args) -> None:
        if "/api/" in (args[0] if args else ""):
            super().log_message(fmt, *args)


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    host = os.environ.get("HOST", "0.0.0.0")
    print(f"[server] Starting IPO Profit Check Auto-Update Server on http://localhost:{port}")
    print(f"[server] Background auto-sync enabled every {AUTO_SYNC_HOURS:g} hours")

    t = threading.Thread(target=scheduler_loop, daemon=True)
    t.start()

    handler = functools.partial(AppHandler, directory=str(PUBLIC_DIR))
    with http.server.ThreadingHTTPServer((host, port), handler) as httpd:
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n[server] Stopped.")


if __name__ == "__main__":
    main()
