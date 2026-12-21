"""Combine worker evidence and retain a bounded, redacted local timeline."""
from contextlib import closing
from datetime import datetime, timezone
import json
import sqlite3

FAILED = {"failure", "timed_out", "cancelled", "action_required", "startup_failure", "stale"}


def supervise(report):
    checks = []
    for group, items in (("CI", report.get("ci", {}).get("runs", {})),
                         ("Workflow", report.get("monitor", {})),
                         ("Outcome", report.get("outcomes", {}))):
        for key, item in items.items():
            state = "overdue" if item.get("overdue") else item["state"]
            detail = item.get("detail", "")
            if item.get("failed_jobs"):
                detail = " / ".join(j["job"] + ": " + ", ".join(j["steps"])
                                    for j in item["failed_jobs"])[:300]
            checks.append(dict(group=group, name=key, state=state, detail=detail,
                               url=item.get("url", "")))
    for key in report["errors"]:
        checks.append(dict(group="Agent", name=key, state="error",
                           detail="Check configuration and access", url=""))
    failures = [c for c in checks if c["state"] in FAILED | {"overdue", "error"}]
    pending = [c for c in checks if c["state"] != "success"]
    status = "attention" if failures else "waiting" if pending else "healthy" if checks else "unknown"
    actions = []
    for c in failures:
        if c["group"] == "Outcome":
            action = "Check the published output and upstream source before retrying."
        elif c["state"] == "overdue":
            action = "Verify the schedule is enabled and inspect the last start."
        elif c["group"] == "Agent":
            action = "Verify access and run a CLI scan for diagnostics."
        elif c["group"] == "CI" and c["state"] == "failure":
            action = "Reproduce the failing check on this commit before proposing a fix."
        else:
            action = "Inspect the workflow run and its failed steps."
        actions.append(f"{c['name']}: {action}")
    if report.get("review", {}).get("pulls"):
        for pr in report["review"]["pulls"]:
            if pr.get("workflow_changes"):
                actions.append(f"Review workflow changes in PR #{pr['number']} before merging.")
    return dict(status=status, checks=checks, actions=actions,
                incident=[f"{c['group']} / {c['name']}" for c in failures])


def record(path, project, report, kind="scan", timestamp=None):
    if kind == "scan":
        data = supervise(report)
        review = report.get("review")
        data.update(sha=report.get("ci", {}).get("sha", "")[:12],
                    pulls=len(review["pulls"]) if review else None,
                    more=bool(review and review["more"]))
    else:
        data = {"status": report["status"], "sha": report.get("sha", "")[:12],
                "attempts": len(report.get("attempts", [])), "url": report.get("pr", "")}
    stamp = timestamp or datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY, "
                   "project TEXT, kind TEXT, stamp TEXT, data TEXT)")
        db.execute("INSERT INTO history(project,kind,stamp,data) VALUES (?,?,?,?)",
                   (project, kind, stamp, json.dumps(data)))
        db.execute("DELETE FROM history WHERE project=? AND kind=? AND id NOT IN "
                   "(SELECT id FROM history WHERE project=? AND kind=? ORDER BY id DESC LIMIT 100)",
                   (project, kind, project, kind))


def timeline(path, projects):
    result = {}
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='history'").fetchone():
            return result
        for name in projects:
            events = [dict(json.loads(data), time=stamp, kind=kind) for kind, stamp, data in
                      db.execute("SELECT kind, stamp, data FROM history WHERE project=? ORDER BY id DESC",
                                 (name,))]
            scans = [e for e in events if e["kind"] == "scan"]
            if not scans:
                continue
            latest = scans[0]
            repeat = {}
            for issue in latest["incident"]:
                count = sum(issue in s["incident"] and (i + 1 == len(scans) or
                            issue not in scans[i + 1]["incident"]) for i, s in enumerate(scans))
                if count > 1:
                    repeat[issue] = count
            result[name] = dict(latest=latest, recurring=repeat,
                                history=[dict(time=e["time"], status=e["status"], kind=e["kind"],
                                              sha=e["sha"], issues=e.get("incident", []),
                                              url=e.get("url", "")) for e in events])
    return result
