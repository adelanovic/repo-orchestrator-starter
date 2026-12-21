# Repo Orchestrator Starter

Check several GitHub repositories from one place. See which workflows failed,
which scheduled jobs stopped running, and which pull requests touch CI.
Try a repair loop in Docker before connecting a model or granting write access.

**Python 3.10+ · Standard library · GitHub Actions · MIT**

## Try it in a minute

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

## Optional AI and write operations

The hosted workflows never invoke a model, publish patches or deploy.
For local model calls, set OPENAI_MODEL and OPENAI_API_KEY in the environment.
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
