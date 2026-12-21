"""Local read-only dashboard. No HTTP endpoint can trigger commands or edit config."""
import argparse
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import time

import operations
import orchestrator

WEB = Path(__file__).with_name("web")


def sample():
    projects = {"atlas-api": "test.yml", "daily-metrics": "refresh.yml", "docs": "pages.yml"}
    now = datetime.now(timezone.utc)
    with tempfile.TemporaryDirectory() as root:
        db = Path(root) / "sample.db"
        for i in range(18):
            for name, workflow in projects.items():
                run = {"state": "success"}
                report = {"errors": {}, "monitor": {workflow: run},
                          "review": {"pulls": [], "more": False}}
                if name == "daily-metrics":
                    stale = i in (3, 4, 10, 16, 17)
                    report["outcomes"] = {"Report freshness": {
                        "state": "failure" if stale else "success",
                        "detail": "Age 42h / limit 36h" if stale else "Age 6h / limit 36h"}}
                if name == "docs" and i == 17:
                    run["state"] = "in_progress"
                if name == "atlas-api" and i == 8:
                    run["state"] = "failure"
                stamp = now - timedelta(hours=6 * (17 - i))
                operations.record(db, name, report, timestamp=stamp.isoformat())
        return operations.timeline(db, projects)


def handler(snapshot):
    class Dashboard(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host", "").split(":")[0] not in ("localhost", "127.0.0.1"):
                return self.send_error(403)
            if self.path == "/api/status":
                body = json.dumps(snapshot()).encode()
                mime = "application/json"
            elif self.path in ("/", "/app.js", "/style.css"):
                file = {"/": "index.html", "/app.js": "app.js", "/style.css": "style.css"}[self.path]
                body = (WEB / file).read_bytes()
                mime = {"/": "text/html", "/app.js": "text/javascript", "/style.css": "text/css"}[self.path]
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)
    return Dashboard


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--history", type=Path, default=Path("history.db"))
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--interval", type=int, default=1800)
    args = parser.parse_args()
    if args.interval < 60:
        parser.error("Use a scan interval of at least 60 seconds")
    projects = orchestrator.load(args.config.resolve()) if args.config else {}
    if args.config and not projects:
        parser.error("Add at least one project")
    for p in projects.values():
        if not p.get("github") and not p.get("outcomes"):
            parser.error("Dashboard projects need github or outcomes")
    state = {"sample": not projects, "interval": args.interval, "scanning": False,
             "error": False, "projects": sample() if not projects else {}}

    def poll():
        while True:
            state["scanning"] = True
            try:
                for name, p in projects.items():
                    report = orchestrator.inspect_project(p, remote_only=True)
                    operations.record(args.history, name, report)
                state["error"] = False
            except Exception as exc:
                print("Scan error:", type(exc).__name__, flush=True)
                state["error"] = True
            finally:
                state["scanning"] = False
            time.sleep(args.interval)

    def snapshot():
        data = state.copy()
        if projects:
            data["projects"] = operations.timeline(args.history, projects)
        return data

    host = "0.0.0.0" if os.getenv("ORCHESTRATOR_CONTAINER") == "1" else "127.0.0.1"
    with ThreadingHTTPServer((host, args.port), handler(snapshot)) as server:
        if projects:
            threading.Thread(target=poll, daemon=True).start()
        print(f"Open http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
