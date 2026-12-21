"""Review new PR revisions in opted-in projects using local Claude Code."""
from datetime import datetime, timezone
from contextlib import closing
import sqlite3
import json
import os
from pathlib import Path
import tempfile
from urllib.parse import quote

import agents
import orchestrator
import review_pr

ROOT = Path(__file__).resolve().parent


def save(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(data, f)
    Path(f.name).replace(path)


def current(path, pr, repo):
    try:
        data = json.loads(path.read_text(encoding="utf8"))
        return (data["repo"] == repo and data["number"] == pr["number"]
                and data["head"] == pr["head"]["sha"] and data["base"] == pr["base"]["sha"]
                and data["provider"] == "claude-cli" and data["model"] == "sonnet"
                and bool(data["advice"].strip()))
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return False


def reserve(folder, repo, number):
    """Count attempts before sending data, even on errors or overlapping task runs."""
    with closing(sqlite3.connect(folder / "quota.db", timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        day = datetime.now(timezone.utc).date().isoformat()
        db.execute("CREATE TABLE IF NOT EXISTS attempts (day TEXT, repo TEXT, pr INTEGER)")
        db.execute("DELETE FROM attempts WHERE day < ?", (day,))
        total, per_pr = db.execute(
            "SELECT COUNT(*), COUNT(CASE WHEN repo=? AND pr=? THEN 1 END) "
            "FROM attempts WHERE day=?", (repo, number, day)).fetchone()
        if total >= 12 or per_pr >= 3:
            return False
        db.execute("INSERT INTO attempts VALUES (?, ?, ?)", (day, repo, number))
        return True


def scan(project, folder):
    repo = project["github"]
    base = quote(project["branch"], safe="")
    result = {"reviewed": 0, "cached": 0, "failed": 0, "deferred": 0, "pulls": []}
    page = 1
    while True:
        pulls = agents.api(project, f"pulls?state=open&base={base}&per_page=100&page={page}")
        for pr in pulls:
            number = pr["number"]
            path = folder / review_pr.filename(repo, number)
            result["pulls"].append(dict(number=number, sha=pr["head"]["sha"],
                                        base=pr["base"]["sha"], url=pr["html_url"]))
            if current(path, pr, repo):
                result["cached"] += 1
                continue
            if not reserve(folder, repo, number):
                result["deferred"] += 1
                continue
            try:
                save(path, review_pr.review(project, number))
                result["reviewed"] += 1
            except Exception:
                result["failed"] += 1
        if len(pulls) < 100:
            return result
        page += 1


def main():
    os.environ.update(AI_PROVIDER="claude-cli", AI_MODEL="sonnet")
    folder = ROOT / ".reviews"
    folder.mkdir(exist_ok=True)
    failed = False
    for project in orchestrator.load(ROOT / "projects.local.json").values():
        if project.get("auto_review") is not True:
            continue
        repo = project["github"]
        try:
            result = scan(project, folder)
        except Exception as exc:
            result = {"failed": 1, "error": type(exc).__name__}
        result.update(time=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      repo=repo, branch=project["branch"])
        save(folder / (repo.replace("/", "@") + ".status.json"), result)
        failed |= bool(result["failed"])
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
