# Security and privacy

Use trusted configuration, checkouts, images and runners. Review changes to
workflows and policy before granting any credentials. Keep keys in the
environment and local overrides in projects.local.json. Never commit secrets.

Online scans use GitHub CLI credentials. The optional AI path can send PR
patches, filenames, workflow details, editable source contents, diffs and test
output to the OpenAI API. Model calls can incur charges. Only enable them for
data you are authorized to share. Treat model output as untrusted.

Repair runs tests in a network-disabled, read-only Linux container with a
non-root user and resource limits. The test process can read the copied
repository and emit arbitrary output. Use disposable runners for trusted
targets. Docker and automated review cannot guarantee that a change is safe.
Do not include tests, secrets or deployment logic in the editable file list.

A published branch may trigger workflows with additional permissions.
Restrict tokens to intended repositories and operations. Require human review,
branch protection and deployment approvals in the target repository.

Report vulnerabilities privately to the repository maintainer. Omit credentials,
private patches and raw logs from public issues and pull requests.
