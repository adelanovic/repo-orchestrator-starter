"""Central Git and GitHub Actions coordinator."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import sys

import agents
import operations
import outcomes
import repair


def load(path, offline=False):
    projects = json.loads(path.read_text(encoding="utf-8-sig"))
    for name, p in projects.items():
        if "path" in p:
            p["path"] = str(path.parent / p["path"])
        if p.get("github") == "@self":
            if offline:
                del p["github"]
            elif os.getenv("GITHUB_ACTIONS") == "true":
                p["github"] = os.environ["GITHUB_REPOSITORY"]
            else:
                p["github"] = agents.command("gh", "repo", "view", "--json", "nameWithOwner",
                                             "--jq", ".nameWithOwner", cwd=path.parent)
        if "github" in p and not re.fullmatch(r"[\w.-]+/[\w.-]+", p["github"]):
            raise ValueError(f"Invalid GitHub repository for {name}")
        if not re.fullmatch(r"[\w][\w./-]*", p["branch"]):
            raise ValueError(f"Invalid branch for {name}")
        outcomes.validate(p.get("outcomes", {}))
        monitor = p.get("monitor", {})
        if not isinstance(monitor, dict):
            raise ValueError("monitor must map workflows to events")
        for workflow, events in monitor.items():
            if (not re.fullmatch(r"(?:[0-9]+|[\w][\w.-]*\.ya?ml)", workflow)
                    or not isinstance(events, list) or not events
                    or any(e not in ("dynamic", "schedule", "workflow_dispatch", "push")
                           for e in events)):
                raise ValueError(f"Invalid monitor for {name}")
        hours = p.get("schedule_max_hours", 36)
        if type(hours) is not int or hours < 1:
            raise ValueError("schedule_max_hours must be a positive integer")
        required = p.get("required_ci", [])
        if not isinstance(required, list):
            raise ValueError("required_ci must be a list")
        for workflow in required + ([p["deploy"]] if p.get("deploy") else []):
            if not re.fullmatch(r"[\w][\w.-]*\.ya?ml", workflow):
                raise ValueError(f"Invalid workflow for {name}")
    return projects


def gate(p, report):
    reasons = []
    if report["errors"]:
        reasons.append("Agent errors")
    if "github" not in p:
        reasons.append("No GitHub repository configured")
    if not p.get("deploy"):
        reasons.append("Deployment disabled")
    if not p.get("required_ci"):
        reasons.append("No required CI configured")
    for workflow in p.get("required_ci", []):
        run = report.get("ci", {}).get("runs", {}).get(workflow, {})
        if run.get("state") != "success":
            reasons.append(f"{workflow} is {run.get('state', 'unverified')}")
    for name in p.get("outcomes", {}):
        if report.get("outcomes", {}).get(name, {}).get("state") != "success":
            reasons.append(f"Outcome {name} unverified or failed")
    return reasons


def inspect_project(p, offline=False, remote_only=False, ai=False):
    report = {"errors": {}}

    def check_ci():
        return agents.ci_agent(p, agents.remote_head(p), ai)

    with ThreadPoolExecutor(max_workers=5) as pool:
        tasks = {}
        if not remote_only and p.get("path"):
            tasks["git"] = pool.submit(agents.git_agent, p)
        if not offline and p.get("github"):
            tasks["review"] = pool.submit(agents.review_agent, p, ai)
            tasks["ci"] = pool.submit(check_ci)
            for workflow, events in p.get("monitor", {}).items():
                for event in events:
                    tasks[f"{workflow}/{event}"] = pool.submit(
                        agents.monitor_run, p, workflow, event, ai)
        if not offline:
            for name, check in p.get("outcomes", {}).items():
                tasks["outcome/" + name] = pool.submit(outcomes.probe, check)
        for name, task in tasks.items():
            try:
                result = task.result()
                if name.startswith("outcome/"):
                    report.setdefault("outcomes", {})[name[8:]] = result
                elif "/" in name:
                    report.setdefault("monitor", {})[name] = result
                else:
                    report[name] = result
            except Exception as exc:
                report["errors"][name] = str(exc)
    report["deployment_blockers"] = gate(p, report)
    report["triage"] = operations.supervise(report)
    return report


def dispatch(p, report, approval):
    if gate(p, report):
        raise ValueError("Deployment blocked by policy")
    if not re.fullmatch("[0-9a-f]{40}", approval) or approval != report["ci"]["sha"]:
        raise ValueError("Approve the full SHA inspected by CI")
    if agents.remote_head(p) != approval:
        raise ValueError("Branch moved since CI inspection")
    return agents.command("gh", "workflow", "run", p["deploy"], "--repo",
                          "github.com/" + p["github"], "--ref", p["branch"],
                          "-f", "sha=" + approval)


def scan_failed(report):
    return operations.supervise(report)["status"] == "attention"


def summary(reports, projects):
    def clean(value):
        return re.sub(r"[^a-zA-Z0-9 ._:/+-]", "?", str(value))[:120]

    lines = ["## Repository monitor", "",
             "| Project | Open PRs | Workflow / trigger | Latest result | Started (UTC) |",
             "| --- | --- | --- | --- | --- |"]
    for name, report in reports.items():
        repo = projects[name].get("github", "")
        review = report.get("review")
        pulls = "-" if review is None else str(len(review["pulls"])) + ("+" if review["more"] else "")
        title = f"[{clean(name)}](https://github.com/{repo})" if repo else clean(name)
        prefix = f"| {title} | {pulls} |"
        rows = [(key + " / push at HEAD", run)
                for key, run in report.get("ci", {}).get("runs", {}).items()]
        rows.extend(report.get("monitor", {}).items())
        rows.extend(("Outcome / " + key, value) for key, value in report.get("outcomes", {}).items())
        rows.extend((key, {"state": "agent error"}) for key in report["errors"])
        if not rows:
            lines.append(f"{prefix} No checks observed | - | - |")
        for key, run in rows:
            label = clean(run["state"])
            if run.get("overdue"):
                label = "OVERDUE, last result " + label
            url = run.get("url", "")
            if re.fullmatch(r"https://github.com/" + re.escape(repo) + r"/actions/runs/[0-9]+", url):
                label = f"[{label}]({url})"
            key = key.replace("/dynamic", " / Pages").replace("/workflow_dispatch", " / manual")
            lines.append(f"{prefix} {clean(key)} | {label} | {clean(run.get('created_at', '-'))} |")
    lines.extend(["", "No history means no run was found for that trigger. "
                  "See repository-report for failed steps and deployment blockers.", ""])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["scan", "deploy", "repair", "demo"], nargs="?", default="scan")
    parser.add_argument("project", nargs="?")
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("projects.json"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true")
    mode.add_argument("--remote-only", action="store_true")
    parser.add_argument("--history", type=Path, help="SQLite history for online scans and repairs")
    parser.add_argument("--ai", action="store_true")
    parser.add_argument("--approve-sha")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    if args.publish and args.action != "repair":
        parser.error("--publish requires repair")
    if args.action == "demo":
        state = repair.demo()
        print(json.dumps(state, indent=2))
        return int(state["status"] != "verified")
    if args.action == "repair":
        if args.offline or not args.ai or not args.project:
            parser.error("repair requires one project, --ai and online access")
    projects = load(args.config.resolve(), args.offline)
    if args.project and args.project not in projects:
        parser.error("Unknown project")
    if args.ai:
        try:
            agents.model_config()
            if args.action == "repair":
                agents.model_config(review=True)
        except ValueError as exc:
            parser.error(str(exc))
    if args.action == "deploy" and (not args.project or not args.approve_sha or args.offline):
        parser.error("deploy requires an online scan, one project and --approve-sha")
    reports = {}
    failed = False
    for name, project in projects.items():
        if args.project and args.project != name:
            continue
        if args.action == "repair":
            try:
                result = repair.repair(project, args.publish)
            except Exception as exc:
                result = {"status": "error", "message": str(exc)}
            reports[name] = result
            if args.history:
                operations.record(args.history, name, result, "repair")
            failed |= result["status"] in ("error", "exhausted", "not_reproduced")
            continue
        report = inspect_project(project, args.offline, args.remote_only, args.ai)
        reports[name] = report
        if args.action == "scan" and args.history and not args.offline:
            operations.record(args.history, name, report)
        if args.action == "deploy":
            try:
                dispatch(project, report, args.approve_sha)
                report["dispatched"] = args.approve_sha
            except Exception as exc:
                report["errors"]["deploy"] = str(exc)
        failed |= scan_failed(report)
    if args.action == "scan" and os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf8") as out:
            out.write(summary(reports, projects))
    print(json.dumps(reports, indent=2))
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
