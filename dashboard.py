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

import review_pr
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


def advice_for(repo, pulls, folder=Path(__file__).with_name(".reviews")):
    reviews = []
    for pr in pulls:
        path = folder / review_pr.filename(repo, pr["number"])
        try:
            item = json.loads(path.read_text(encoding="utf8"))
            if (item["repo"] == repo and item["number"] == pr["number"] and
                    item["head"] == pr["sha"] and item["base"] == pr["base"]):
                reviews.append(dict(number=pr["number"], url=pr["url"], sha=pr["sha"][:12],
                                    model=item["model"], advice=item["advice"]))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return reviews


def automatic_status(project, folder=Path(__file__).with_name(".reviews")):
    repo = project.get("github")
    if project.get("auto_review") is not True or not repo:
        return None
    try:
        status = json.loads((folder / (repo.replace("/", "@") + ".status.json")).read_text())
        if status["repo"] == repo and status["branch"] == project["branch"]:
            return status
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"failed": 0, "time": None}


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

    open_pulls = {}

    def poll():
        while True:
            state["scanning"] = True
            try:
                for name, p in projects.items():
                    report = orchestrator.inspect_project(p, remote_only=True)
                    open_pulls[name] = report.get("review", {}).get("pulls", [])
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
            for name, group in data["projects"].items():
                pulls = open_pulls.get(name, [])
                status = automatic_status(projects[name])
                if status:
                    group["automatic"] = {"time": status["time"], "failed": status["failed"],
                                          "deferred": status.get("deferred", 0)}
                    if "pulls" in status and status["time"] >= group["latest"]["time"]:
                        pulls = status["pulls"]
                        group["latest"].update(pulls=len(pulls), more=False)
                group["reviews"] = advice_for(projects[name].get("github"), pulls)
        return data

    host = "0.0.0.0" if os.getenv("ORCHESTRATOR_CONTAINER") == "1" else "127.0.0.1"
    with ThreadingHTTPServer((host, args.port), handler(snapshot)) as server:
        if projects:
            threading.Thread(target=poll, daemon=True).start()
        print(f"Open http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
