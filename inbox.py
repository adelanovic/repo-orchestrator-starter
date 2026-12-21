"""Render a private GitHub dashboard and track decisions across scheduled scans."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import uuid

from operations import FAILED, supervise


def clean(value):
    return re.sub(r"[^a-zA-Z0-9 /:.,_+=()-]", "?", str(value))[:300]


def observations(name, project, report):
    triage = supervise(report)
    head = report.get("ci", {}).get("sha", "")
    for check in triage["checks"]:
        group, key = check["group"], check["name"]
        if check["state"] not in FAILED | {"error", "overdue"}:
            continue
        run = report.get("monitor", {}).get(key, {}) if group == "Workflow" else {}
        if group == "CI":
            run = report["ci"]["runs"][key]
        step = check["detail"]
        if group == "Outcome":
            proposal = "Inspect the source and rebuild the published output after verifying the input."
        elif group == "Agent":
            proposal = "Check repository access and configuration, then repeat the scan."
        elif check["state"] == "overdue":
            proposal = "Check the cron schedule and restore scheduled runs before retrying."
        elif group == "CI":
            proposal = "Reproduce the failed check at the listed commit and prepare a draft fix."
        else:
            proposal = "Inspect the failed workflow, correct the reported step and retry manually."
        sha = run.get("sha") or head
        if not re.fullmatch("[0-9a-f]{40}", sha):
            sha = ""
        identity = [name, project.get("github"), project["branch"], group, key,
                    check["state"], check["url"], run.get("attempt"), sha, head, proposal,
                    project.get("outcomes", {}).get(key) if group == "Outcome" else step]
        signature = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        yield signature, dict(project=name, check=key, state=check["state"], group=group,
                              evidence=step, proposal=proposal, sha=sha, head=head)


def update(previous, projects, reports, now, decision="refresh", ticket="", actor=""):
    if not reports or set(projects) != set(reports):
        raise ValueError("Incomplete project scan")
    active = {}
    old = previous.get("active", {})
    events = previous.get("events", []).copy()
    for name, report in reports.items():
        for signature, item in observations(name, projects[name], report):
            if signature in old:
                item = {**old[signature], **item}
            else:
                item.update(id=uuid.uuid4().hex[:16], opened=now, decision="pending")
                events.insert(0, [now, name, item["check"], item["id"], "opened", "monitor"])
            active[signature] = item
    for signature, item in old.items():
        if signature not in active:
            events.insert(0, [now, item["project"], item["check"], item["id"],
                              "no longer observed", "monitor"])
    if decision != "refresh":
        matches = [item for sig, item in active.items() if sig in old and item["id"] == ticket]
        if decision not in ("approve", "decline") or len(matches) != 1 or not actor:
            raise ValueError("Unknown or stale request. Refresh the dashboard.")
        item = matches[0]
        if item["decision"] != "pending" or not item["sha"] or not item["head"]:
            raise ValueError("A pending request with verified revision is required")
        item.update(decision=decision, actor=actor, decided=now)
        events.insert(0, [now, item["project"], item["check"], ticket, decision, actor])
    scans = [[now, {name: supervise(report)["status"] for name, report in reports.items()}]]
    return dict(active=active, events=events[:100], scans=(scans + previous.get("scans", []))[:100])


def render(state, projects, reports, repo, run_id):
    base = "https://github.com/" + repo
    lines = ["# Repository operations", "",
             f"Updated {state['scans'][0][0]} | [Scan evidence]({base}/actions/runs/{run_id}) "
             f"| [Review a request]({base}/actions/workflows/monitor.yml)", "",
             "| Project | Status | Checks passed | Open PRs | Recent scans (oldest first) |",
             "| --- | --- | ---: | ---: | --- |"]
    details = []
    for name, report in reports.items():
        project = projects[name]
        target = project.get("github")
        title = f"[{clean(name)}](https://github.com/{target})" if target else clean(name)
        data = supervise(report)
        checks = data["checks"]
        passed = sum(c["state"] == "success" for c in checks)
        review = report.get("review")
        pulls = str(len(review["pulls"])) + ("+" if review["more"] else "") if review else "-"
        symbols = {"healthy": ":green_circle:", "attention": ":red_circle:",
                   "waiting": ":yellow_circle:", "unknown": ":white_circle:"}
        history = " ".join(symbols[s[name]] for _, s in reversed(state["scans"][:8]) if name in s)
        lines.append(f"| {title} | {data['status']} | {passed}/{len(checks)} | {pulls} | {history} |")
        details.extend(["", "### " + clean(name), ""])
        if not checks:
            details.append("No checks observed. Configure CI or an outcome to establish health.")
        for c in checks:
            label = clean(c["name"].replace("/dynamic", " / Pages").replace("/workflow_dispatch", " / manual"))
            if target and re.fullmatch("https://github.com/" + re.escape(target) +
                                       r"/actions/runs/[0-9]+", c["url"]):
                label = f"[{label}]({c['url']})"
            details.append(f"- {label} **{clean(c['state'])}** {clean(c['detail'])}")
        for pr in (review or {}).get("pulls", []):
            if pr["workflow_changes"]:
                details.append(f"- Review workflow edits in PR {int(pr['number'])}")
    lines.extend(["", "## Incident inbox", "",
                  "Use **Review a request** above. Choose **Run workflow** on the default branch, "
                  "select approve or decline and paste the request ID. Decisions record intent only. "
                  "No code changes, reruns or deployments are triggered.", ""])
    if not state["active"]:
        lines.append("No active failures. Waiting and unknown checks appear below.")
    for item in state["active"].values():
        lines.extend(["", f"### {clean(item['project'])} / {clean(item['check'])}", "",
                      f"**{item['decision']}** | Opened {item['opened']} | Request `{item['id']}`", "",
                      f"- Evidence: {clean(item['state'])} {clean(item['evidence'])}",
                      "- Proposed response: " + item["proposal"],
                      "- Revision: " + (item["sha"] or "unverified, review blocked")])
        if item.get("actor"):
            lines.append(f"- Decision by {clean(item['actor'])} at {item['decided']}")
    lines.extend(["", "## Check details", *details, "", "## Recent activity", ""])
    for stamp, project, key, ticket, action, actor in state["events"][:20]:
        lines.append(f"- {stamp} / {clean(project)} / {clean(key)} / {ticket} / {action} / {clean(actor)}")
    if not state["events"]:
        lines.append("No incidents recorded yet.")
    return "\n".join(lines) + "\n"


def publish():
    repo = os.environ["GITHUB_REPOSITORY"]
    reports = json.loads(Path("report.json").read_text())
    projects = json.loads(Path("projects.json").read_text(encoding="utf-8-sig"))
    for project in projects.values():
        if project.get("github") == "@self":
            project["github"] = repo
    with tempfile.TemporaryDirectory() as tmp:
        def git(*args):
            return subprocess.check_output(["git", "-c", "credential.helper=", "-c",
                "credential.helper=!gh auth git-credential", *args], cwd=tmp, text=True).strip()

        git("init", "-q", "-b", "operations")
        git("remote", "add", "origin", f"https://github.com/{repo}.git")
        previous = {}
        if git("ls-remote", "--heads", "origin", "refs/heads/operations"):
            git("fetch", "--depth=1", "origin", "refs/heads/operations")
            if set(git("ls-tree", "--name-only", "FETCH_HEAD").splitlines()) != {"README.md", "state.json"}:
                raise ValueError("The operations branch is already used by another project")
            git("reset", "--soft", "FETCH_HEAD")
            previous = json.loads(git("show", "HEAD:state.json"))
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        state = update(previous, projects, reports, now, os.getenv("DECISION") or "refresh",
                       os.getenv("TICKET", "").strip(), os.environ["GITHUB_ACTOR"])
        page = render(state, projects, reports, repo, os.environ["GITHUB_RUN_ID"])
        Path(tmp, "README.md").write_text(page, encoding="utf8")
        Path(tmp, "state.json").write_text(json.dumps(state, indent=2))
        git("add", "README.md", "state.json")
        git("-c", "user.name=Operations monitor", "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
            "commit", "-qm", "Refresh repository health and incident inbox")
        git("push", "origin", "HEAD:refs/heads/operations")
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
            stream.write(f"[Open the private dashboard](https://github.com/{repo}/tree/operations)\n")


if __name__ == "__main__":
    publish()
