"""Bounded CI remediation. Only the coordinator can write files or publish."""
import difflib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import uuid

import agents


def test_agent(root, config):
    if not re.fullmatch(r"[a-z0-9][a-z0-9./:@_-]*", config["image"]):
        raise ValueError("Expected a Docker image reference")
    name = "repair-" + uuid.uuid4().hex
    cmd = ["docker", "run", "--rm", "--name", name, "--network=none", "--read-only",
           "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user=65534:65534",
           "--memory=512m", "--cpus=1", "--pids-limit=128", "--tmpfs=/tmp:size=64m",
           "--mount", f"type=bind,src={root},dst=/src,readonly", "--workdir=/src",
           config["image"], *config["test"]]
    try:
        result = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=120)
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=15)
        raise
    output = result.stdout.decode("utf8", "replace")[-3500:]
    if result.returncode not in (0, 1):
        raise RuntimeError(f"Test infrastructure or unexpected exit {result.returncode}: {output}")
    return result.returncode == 0, output


def sources(root, files):
    if not isinstance(files, list) or not files:
        raise ValueError("List editable source files explicitly")
    result = {}
    for name in files:
        if not re.fullmatch(r"(?:[\w-]+/)*[\w-]+\.(py|js|ts|jsx|tsx|go|rs|java)", name):
            raise ValueError(f"Invalid source path: {name}")
        path = root / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Expected regular source file: {name}")
        result[name] = path.read_bytes().decode("utf8")
    if len(json.dumps(result)) > 14000:
        raise ValueError("Narrow the editable file list to 14000 serialized characters")
    return result


def candidate(original, raw):
    edits = json.loads(raw)
    if not isinstance(edits, list) or not 1 <= len(edits) <= 8:
        raise ValueError("Expected 1 to 8 edits")
    updated = original.copy()
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) != {"file", "old", "new"}:
            raise ValueError("Invalid edit structure")
        name, old, new = edit["file"], edit["old"], edit["new"]
        if not all(isinstance(v, str) for v in (name, old, new)) or name not in original:
            raise ValueError("Invalid edit or unapproved path")
        if not old or updated[name].count(old) != 1 or "\x00" in new:
            raise ValueError("Each edit must match exactly once")
        updated[name] = updated[name].replace(old, new, 1)
    if updated == original or len(json.dumps(updated)) > 18000:
        raise ValueError("Empty or oversized change")
    return updated


def repair_loop(root, config, failures, ask, test=test_agent, reviewer=None):
    original = sources(root, config["files"])
    passed, output = test(root, config)
    state = {"attempts": [], "status": "not_reproduced"}
    if passed:
        return state
    diagnosis = ask("Diagnose the failing tests. Suggest a minimal source fix.",
                    {"ci": failures, "output": output, "sources": original})
    state.update(status="exhausted", diagnosis=diagnosis)
    feedback = ""
    for number in range(1, 4):
        attempt = {"number": number}
        state["attempts"].append(attempt)
        raw = ask('Fix the original sources. Return only a JSON array of edits with '
                  'string keys file, old, new. Each old must occur exactly once. '
                  'Do not bypass tests or add side effects.',
                  {"sources": original, "test": output, "diagnosis": diagnosis[:1500],
                   "previous_attempt": feedback})
        try:
            updated = candidate(original, raw)
        except ValueError as exc:
            feedback = str(exc)
            attempt["invalid"] = feedback
            continue
        diff = "".join("".join(difflib.unified_diff(
            original[f].splitlines(True), updated[f].splitlines(True),
            "a/" + f, "b/" + f)) for f in original)
        if len(json.dumps(diff)) > 10000:
            feedback = "Patch too large for review. Make a smaller edit."
            attempt["invalid"] = feedback
            continue
        for f, content in updated.items():
            (root / f).write_bytes(content.encode())
        passed, log = test(root, config)
        attempt["passed"] = passed
        feedback = {"patch": diff[:5000], "result": log}
        if passed:
            review = reviewer or ask
            answer = review("Review the fix for correctness, regressions and test bypasses. "
                            "Return exactly APPROVE if safe, otherwise explain the rejection.",
                            {"patch": diff, "original": original, "diagnosis": diagnosis[:1500],
                             "baseline": output, "retest": log})
            attempt["review"] = answer[:1500]
            if answer.strip() == "APPROVE":
                state.update(status="verified", patch=diff)
                return state
            feedback["review"] = answer[:1500]
        for f, content in original.items():
            (root / f).write_bytes(content.encode())
    return state


def git(repo, *args):
    return agents.command("git", "-C", str(repo), *args)


def prepare(repo, root):
    if any(path.is_symlink() for path in repo.rglob("*")):
        raise ValueError("Symlinks are unsupported")
    shutil.copytree(repo, root, ignore=shutil.ignore_patterns(".git"))
    root.chmod(0o755)


def commit(repo, root, config, branch):
    git(repo, "switch", "-c", branch)
    for name in config["files"]:
        shutil.copyfile(root / name, repo / name)
    git(repo, "add", "--", *config["files"])
    git(repo, "diff", "--cached", "--check")
    git(repo, "-c", "user.name=Repo Orchestrator", "-c",
        "user.email=orchestrator@users.noreply.github.com",
        "commit", "-m", "Fix reproduced CI failure")
    return git(repo, "rev-parse", "HEAD")


def publish_fix(p, repo, branch, sha):
    if agents.remote_head(p) != sha:
        raise ValueError("Target branch moved. Discarding stale repair")
    runs = agents.ci_agent(p, sha, False)["runs"]
    if not any(run["state"] == "failure" for run in runs.values()):
        raise ValueError("CI failure no longer present")
    git(repo, "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
        "push", "--force-with-lease=refs/heads/" + branch + ":",
        "origin", "HEAD:refs/heads/" + branch)
    return agents.command("gh", "pr", "create", "--repo", p["github"], "--draft",
                          "--base", p["branch"], "--head", branch,
                          "--title", "Repair CI failure on " + sha[:12],
                          "--body", "Reproduced the failure and passed the configured "
                          "container tests and automated review. Human review required.")


def repair(p, publish=False):
    config = p.get("repair")
    if not config or not p.get("github") or not p.get("required_ci"):
        raise ValueError("Configure repair, github and required_ci first")
    if not isinstance(config["test"], list) or not config["test"]:
        raise ValueError("Provide the test command as an argument list")
    sha = agents.remote_head(p)
    runs = agents.ci_agent(p, sha, False)["runs"]
    failures = {k: v for k, v in runs.items() if v["state"] == "failure"}
    if not failures:
        return {"status": "no_failure", "sha": sha}
    branch = "repair/ci-" + sha[:12]
    if agents.api(p, "git/matching-refs/heads/" + branch):
        return {"status": "branch_exists", "branch": branch}
    with tempfile.TemporaryDirectory() as temp:
        repo, root = Path(temp).resolve() / "repo", Path(temp).resolve() / "src"
        agents.command("gh", "repo", "clone", "github.com/" + p["github"], str(repo),
                       "--", "--depth=1", "--branch", p["branch"], "--no-tags")
        git(repo, "remote", "set-url", "origin", f"https://github.com/{p['github']}.git")
        if git(repo, "rev-parse", "HEAD") != sha:
            raise ValueError("Branch changed before reproduction")
        prepare(repo, root)

        def review(role, evidence):
            return agents.advise(role, evidence, review=True)

        state = repair_loop(root, config, failures, agents.advise, reviewer=review)
        state["sha"] = sha
        if state["status"] == "verified" and publish:
            state["commit"] = commit(repo, root, config, branch)
            state["pr"] = publish_fix(p, repo, branch, sha)
            state["status"] = "draft_opened"
        return state


def demo():
    """A scripted model with real Git and Docker, no external writes."""
    with tempfile.TemporaryDirectory() as temp:
        repo, root = Path(temp).resolve() / "repo", Path(temp).resolve() / "src"
        repo.mkdir()
        git(repo, "init", "-b", "main")
        (repo / "maths.py").write_text("def add(a, b):\n    return a - b\n")
        (repo / "test_add.py").write_text(
            "from maths import add\nassert add(3, 2) == 5\nassert add(-1, 1) == 0\n")
        git(repo, "add", ".")
        git(repo, "-c", "user.name=Demo", "-c", "user.email=demo@example.org",
            "commit", "-m", "Broken addition")
        prepare(repo, root)
        config = {"files": ["maths.py"], "image": "python:3.12-slim",
                  "test": ["python", "-B", "test_add.py"]}
        responses = iter(["Addition subtracts the second operand.",
                          json.dumps([{"file": "maths.py", "old": "a - b", "new": "a * b"}]),
                          json.dumps([{"file": "maths.py", "old": "a - b", "new": "a + b"}]),
                          "APPROVE"])
        state = repair_loop(root, config, {}, lambda role, data: next(responses))
        if state["status"] == "verified":
            state["temporary_commit"] = commit(repo, root, config, "repair/demo")
        return state
