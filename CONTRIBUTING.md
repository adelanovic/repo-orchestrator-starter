# Contributing

Start with a small change and a test that demonstrates the behavior.
Use Python 3.10 or newer. The unit suite uses the standard library and mocked
GitHub and model calls. Run it from the repository root.

```sh
python -m unittest discover -s tests -v
python orchestrator.py scan --offline
python orchestrator.py demo
```

The last command requires Docker. Document any checks you could not run.
Use synthetic fixtures, keep scans read-only, and keep optional writes behind
explicit CLI flags. Update the example configuration and README if a setting
changes. Describe the behavior and verification in your pull request.

To test the sample dashboard, start it with docker compose up -d --build,
install playwright-core in a temporary Node environment and make it available
on NODE_PATH. Run node tests/dashboard.cjs with Edge installed or select an
installed Chromium channel via BROWSER_CHANNEL. The test exercises desktop
and mobile layouts, filters and configuration downloads.
