"""TeslaRadar HTTP entry point. Run with Python 3.11 or later."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from agent import analyze

STATIC = Path(__file__).resolve().parent / "static"
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css")}
LIVE_CACHE_SECONDS = 180
live_lock = Lock()
live_cache = (0, None)


def snapshot(mode):
    global live_cache
    if mode == "demo":
        return analyze(mode)
    with live_lock:
        expires, result = live_cache
        if monotonic() >= expires or result is None:
            result = analyze(mode)
            ttl = LIVE_CACHE_SECONDS if result["status"] != "unavailable" else 30
            live_cache = (monotonic() + ttl, result)
        return result


class Handler(BaseHTTPRequestHandler):
    def send_content(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def json(self, status, payload):
        self.send_content(status, "application/json", json.dumps(payload, ensure_ascii=False).encode())

    def do_GET(self):
        route = urlsplit(self.path)
        if route.path in ASSETS:
            filename, mime = ASSETS[route.path]
            self.send_content(200, mime, (STATIC / filename).read_bytes())
            return
        if route.path == "/health":
            self.json(200, {"status": "ok"})
            return
        if route.path == "/api/v1/analysis":
            modes = parse_qs(route.query, keep_blank_values=True).get("mode", ["demo"])
            if len(modes) != 1 or modes[0] not in {"demo", "live"}:
                self.json(400, {"error": "mode must be demo or live"})
                return
            result = snapshot(modes[0])
            self.json(503 if result["status"] == "unavailable" else 200, result)
            return
        self.json(404, {"error": "Not found"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args()
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        print(f"TeslaRadar listening on {args.host}:{args.port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
