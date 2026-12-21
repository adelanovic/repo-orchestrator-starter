# Repo Orchestrator Starter

Check several GitHub repositories from one place. See which workflows failed,
which scheduled jobs stopped running, and which pull requests touch CI.
Try a repair loop in Docker before connecting a model or granting write access.

**Python 3.10+ · Standard library · GitHub Actions · MIT**

## Private cloud dashboard and incident inbox

Use a private copy with Actions enabled. Set repository variables ENABLE_MONITOR and ENABLE_CLOUD_DASHBOARD to true. The publisher skips public repositories.

Run **Monitor managed repositories** on the default branch. The scan reads
the targets. A separate job publishes the report to the **operations** branch
in this repository, including when a check fails. Reserve that branch for
generated files. Open its README on GitHub for status, evidence and requests.
Check the timestamp if a run fails before publishing.

To record a decision, copy the request ID, choose **Run workflow** on the
default branch, select approve or decline and paste the ID. Anyone with
workflow dispatch access can decide. A fresh scan must match the original
request. A decision records the actor and proposal only. It grants no permission
to edit, deploy or rerun target workflows. Review any actual patch separately.
A missing revision blocks decisions. Refresh after a stale-request error.

The current snapshot shows eight scans and twenty events. Git history retains
earlier evidence, including job and step names. Keep the repository private.
Disable ENABLE_CLOUD_DASHBOARD to stop publication. The local SQLite dashboard
has its own history.

## Start the dashboard

Clone the repository and run `docker compose up -d --build`. Open
[localhost:8787](http://127.0.0.1:8787). The sample shows a scheduled job
that succeeded while its published data went stale, including three separate
incidents. Filter by status, search by project or select a row for details.

1. Select **Connect repositories** and enter one GitHub owner/repository per line.
2. Download projects.local.json to the folder containing compose.yaml.
3. Start live monitoring with the command below.

```sh
docker compose -f compose.yaml -f compose.live.yaml up -d --build
```

The dashboard scans on startup and every 30 minutes after each scan finishes.
Refresh the config by restarting the service. Public targets work without
credentials, subject to GitHub API limits. For larger sets or private targets,
export GH_TOKEN with read access to contents, Actions and pull requests before
starting live mode. The live Compose file forwards that variable if set.
Use explicit repository names in Docker. The @self shortcut needs GitHub CLI
or Actions. The container requires neither a Docker socket nor AI keys.

Run `docker compose down` to stop it. The history volume survives restarts.
The dashboard needs a running host. The GitHub Actions monitor runs separately
and does not synchronize its history to your computer.

For a local Python process, run `python dashboard.py` for sample data or
`python dashboard.py --config projects.local.json --history history.db` for
live results using GitHub CLI. Add `--history history.db` to an online CLI scan
or repair to record its result in the same local timeline. Use a different
database for unrelated project sets. History uses the project key as identity
and retains 100 scans and 100 repair summaries per project. Repeated failed
scans of one check count as one incident until that failure disappears.
The supervisor combines worker results and suggests next steps. It cannot
execute those suggestions.

## Check the published result

Add an outcomes object inside a project. Use stable, trusted public HTTPS
endpoints with responses of at most 1 MiB and no redirects.

```json
"outcomes": {
  "Homepage": {"url": "https://example.org/", "contains": "Example Domain"},
  "Freshness": {"url": "https://example.org/status.json", "field": "data.updated_at", "max_age_hours": 36},
  "Rows": {"url": "https://example.org/status.json", "field": "data.rows", "minimum": 1}
}
```

Replace the example URLs before running. A URL alone checks HTTP success.
A dotted field selects a JSON object property. Age checks expect ISO 8601
timestamps with a timezone and reject future dates. Minimum checks accept
numbers or array lengths. A failed outcome fails the scan and blocks deployment.
Choose checks appropriate for the current release to avoid blocking a recovery
deployment. A successful HTTP response alone cannot establish data freshness.

## Try the CLI

Choose **Use this template** on GitHub, create a repository with a main branch,
and clone it. From the checkout, run these commands with Python and Git.

```sh
python orchestrator.py scan --offline
python -m unittest discover -s tests
```

The first command reports the local branch, commit and working tree state.
Deployment is disabled by default. For a hosted scan, wait for **Orchestrator
checks** to finish, then select **Actions → Monitor managed repositories →
Run workflow**. Open the run summary for results and download
**repository-report** for the JSON evidence.

### Watch a repair happen

With Docker running, execute `python orchestrator.py demo`. The first run
may download the Python image. A temporary Git repository contains a broken
addition function. Scripted responses suggest two patches, and real container
tests decide which one works.

| Attempt | Proposed expression | Test result |
| --- | --- | --- |
| 1 | a * b | Failed, original restored |
| 2 | a + b | Passed, reviewed and committed in the temporary repository |

Look for `"status": "verified"` in the output. The demo deletes its checkout
on exit. It needs no API key and pushes nothing.

## Monitor your projects

For online CLI use, install GitHub CLI and sign in with `gh auth login`.
Run `python orchestrator.py scan --remote-only`. The included
[configuration](projects.json) resolves `@self` to the current GitHub repository
in Actions or the repository selected by GitHub CLI in the config directory.
Change the branch if your default differs.

To add two repositories, copy [the example](examples/projects.json) to
`projects.local.json`, replace the example owners, branches and filenames,
then run the following commands.

```sh
python orchestrator.py scan --config projects.local.json --remote-only
python orchestrator.py scan web --config projects.local.json --remote-only
```

For hosted runs, put public targets in projects.json. Set the Actions repository
variable `ENABLE_MONITOR` to `true` to enable scans every six hours at minute
17 UTC. The workflow uses read-only permissions. **Treat run summaries and
artifacts in public repositories as public.** Keep private targets in a private
checkout with restricted access. Reports are retained for seven days.

| Setting | Meaning |
| --- | --- |
| path | Optional local checkout relative to the config file |
| github | GitHub owner/repo or @self. Omit for local-only projects |
| branch | Branch to inspect |
| required_ci | Workflow filenames whose push runs must pass on the current commit for deployment |
| monitor | Workflow filename or numeric ID mapped to triggers. Supports schedule, workflow_dispatch, dynamic and push |
| schedule_max_hours | Optional time limit since the latest scheduled start, or workflow creation before its first run |

Each project runs independent workers concurrently. The PR worker samples up
to ten open PRs and 100 files per PR. The CI worker checks the remote branch
tip. With no required workflows, it discovers up to 100 push runs for that
commit. Trigger monitoring looks across commits, so a manual success cannot
hide a scheduled failure. An overdue schedule measures workflow activity,
not the freshness of its output.

Scans exit 1 on agent errors, failed, cancelled, timed-out, stale or
action-required runs, and overdue schedules. Pending or missing checks can
still leave a scan green. Only successful required push checks count toward
deployment. See the JSON deployment_blockers field for details.

## Review one pull request locally

With GitHub CLI signed in, a configured projects.local.json and a signed-in
Claude Code CLI, run the following in PowerShell. Replace web and 1 with the
project key and PR number. Other providers below also work.

```powershell
$env:AI_PROVIDER = "claude-cli"
$env:AI_MODEL = "sonnet"
python review_pr.py web 1
```

The command sends up to 100 file patches (32,000 serialized characters) to the
selected provider. Missing or truncated diffs can limit its findings. Claude
Code runs from a temporary directory in safe mode with tools disabled. Usage
counts against your provider account. The command prints advice and stores it
under .reviews in this checkout. Treat those files as private. No GitHub
review, approval or merge is submitted.

Select the project in the live Compose dashboard. It mounts .reviews read-only
and shows advice matching the head and base revisions from the last scan.
Rebuild older containers using the live Compose command above. Run the command
again for a new revision. The dashboard and cloud scans never invoke the model.

## Automatic Sonnet reviews on Windows

Enable `"auto_review": true` only for approved projects in projects.local.json.
Run `.\schedule_reviews.ps1` once from the checkout with GitHub CLI and Claude
Code signed in. Use `.\schedule_reviews.ps1 -Remove` to stop. The Windows task
runs immediately and every ten minutes while signed in. Keep this trusted
checkout in place. Changes to its scripts will run as your user.

Open PRs including drafts and forks against each configured branch are eligible.
New head or base commits trigger a new review. Errors retry on the next pass.
The local automatic worker allows 12 attempts per UTC day across projects
and 3 per PR, including unsuccessful attempts. Further reviews wait until the
next UTC day. Cached results cost no attempts. Manual reviews are separate.
These limits count requests, not tokens or dollars. The same data limits and
sharing rules as a manual review apply. Nothing is posted or merged.
The dashboard reads the latest local results from .reviews. Docker is optional
for the worker. Run `python auto_review.py` for a single pass.

## Optional AI and write operations

The hosted workflows never invoke a model, publish patches or deploy.
For local model calls, set AI_PROVIDER and AI_MODEL in the environment.
Use the provider's model identifier. OpenAI is the default and OPENAI_MODEL
is still accepted for it.

| AI_PROVIDER | Credential |
| --- | --- |
| openai | OPENAI_API_KEY |
| anthropic | ANTHROPIC_API_KEY |
| gemini | GEMINI_API_KEY |
| ollama | Local service at 127.0.0.1:11434 with a downloaded model |

Optionally set both REVIEW_PROVIDER and REVIEW_MODEL for a separate repair
reviewer. Otherwise the same model receives a separate review request.
The reviewer receives the original source, diagnosis, patch and test output.
Only an exact APPROVE response after passing tests can verify a candidate.
A rejection goes back to the writer for another attempt, up to three total.
Exhaustion requires human intervention. Provider tests use simulated responses.
Review [the data and execution boundaries](SECURITY.md) first.

- `python orchestrator.py scan web --config projects.local.json --ai` adds
  PR review and CI suggestions. Model responses are advisory.
- `python orchestrator.py repair library --config projects.local.json --ai`
  requires a failing required push check. Adapt the example image, editable
  files and test command to your project. Use a trusted image with dependencies
  already installed. Tests must exit 0 on success and 1 on failure.
  The worker reproduces the problem, tries up to three edits and requests a
  model review after passing tests. Inspect the JSON patch.
- Adding `--publish` to repair runs a fresh attempt and can push a new branch
  and open a draft PR. It never merges. Review the actual draft before merging.
- To delegate deployment, configure a deploy workflow filename and nonempty
  required_ci list. Run `python orchestrator.py deploy web --config projects.local.json --approve-sha FULL_COMMIT_SHA`.
  The target workflow must accept a sha input, validate it and deploy that exact
  revision. Protect its environment separately. The CLI checks the branch tip
  again before dispatch. GitHub accepting the request does not confirm deployment.

## Build on it

[agents.py](agents.py) collects evidence. [orchestrator.py](orchestrator.py)
coordinates workers, exit status and deployment policy. [repair.py](repair.py)
handles candidate validation, testing and optional publication.

To add a check, implement a read-only worker, register it in inspect_project,
and test its success, failure and unavailable states. Decide explicitly whether
it affects scan_failed or gate. The repair loop accepts injected model and
test functions for offline tests. See [the contributor guide](CONTRIBUTING.md).

Released under the [MIT License](LICENSE).
