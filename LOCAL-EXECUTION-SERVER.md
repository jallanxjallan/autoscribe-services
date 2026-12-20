# Fresh execution-server bootstrap

GitHub ownership is defined by autoscribe-client/REPOSITORIES.md. Use git.py for
all Git operations. The same bootstrap serves a NUC, restored Biznet host or VPS;
no connection to the former execution server is needed.

The operator creates `/opt/autoscribe`, `/opt/agents`, `/var/lib/autoscribe` owned
by the application user and installs Redis, redis-tools, build-essential,
pkg-config and libssl-dev. Redis must bind loopback, use noeviction and persist
accepted runtime state with AOF. Use the existing Python 3.13 environment, pinned
Workbench requirements and a modern Rust toolchain supporting Cargo.lock v4.
Temporary compiler toolchains and build output belong in `/tmp`.

Obtain clean current-main source checkouts from the register with git.py. Fetch
the independent publish/publishing-config revision. Install the pinned
biznet-agent/requirements-workbench.txt into the existing Python environment.
Restore the existing owner-only rclone credential and
`~/.config/autoscribe/credentials.env` securely. Never include credentials in
source, deployment manifests or ordinary Dropbox data.

Run with explicit absolute source, cargo and build paths:

```text
/home/jeremy/Python3.13Env/bin/python /absolute/autoscribe-services/scripts/bootstrap-execution-server.py \
  --sources /absolute/source-checkouts \
  --cargo /absolute/modern/cargo \
  --build-root /tmp/execution-build \
  --server-id local \
  --configuration FULL_PUBLISHING_CONFIGURATION_COMMIT
```

The bootstrap requires clean pushed source, compiles retained native components,
exports exact source releases, compiles Post, installs pinned Node dependencies,
installs configuration/fonts and builds the Workbench descriptor. To also install
clients from committed archives, pass
`--client-python /home/jeremy/Python3.13Env/bin/python`. The bootstrap verifies
that the interpreter is the existing Python 3.13 virtual environment, installs
client dependencies there and binds managed public launchers to its executables.
Server processes use the provisioned interpreter under `/opt/autoscribe/.venv`.
Runtime manifests record exact sources and generated artifacts. Existing
non-symlink selections and conflicting
releases are preserved for explicit reconciliation. A partially completed fresh
bootstrap may need targeted reconciliation rather than a blind rerun.

No server runtime contains a Git repository. Control is materialized at exact revisions under `/opt/autoscribe/control/releases`, with a checksummed source manifest. Plan Manager uses temporary GitHub checkouts for explicit reconciliation and approved edits, removes them afterward, and compiles the deployed catalogue from those exact commits. No persistent mirror or Git receive hook is installed.

No recovery timer is installed. Workbench is a user request-serving service:

```text
systemctl --user daemon-reload
systemctl --user enable --now biznet-workbench.service
execution-server --list
execution-server local
plans --server local
```

`execution-server` uses the existing interactive chooser when no server is given.
Selection persists in one owner-controlled registry. Shared `--server NAME`
overrides do not change that selection. Existing-job operations follow recorded
origin authority. Jobs predating the registry retain Biznet authority; there is
no silent connection-error failover. Local transport is explicit process execution
as the authenticated local OS user. SSH transport retains authenticated SSH.

Local execution is authorized by the installation order. The new deployment's
shared production-write gate remains closed until old external credentials are
revoked or rotated and competing production writers are fenced. It is not a
substitute for fencing the old host. This bootstrap does not claim that an owner
changing a local setting can fence a remote server.

Essential installation checks: source/artifact fingerprints, Redis readiness and
persistence, loopback Workbench health with all three managers, local catalogue,
Dropbox metadata access, configuration/font resolution, and absence of recovery
timers. Use isolated fixtures for failure/rerun checks. Do not run paid models,
real book rendering or public deployment as installation tests.

The generic Website lifecycle transaction combines card removal and withdrawal,
or restoration, under one exact approval and one public deployment. It retains
source and reference history; unrelated prose and raw frontmatter are preserved.
Unknown reference forms, stale state, descendant-page conflicts and changed
restoration dependencies fail closed. The current transaction handles one page
and its dependent presentation; route moves and general metadata editing are not
exposed. Existing body/create/configuration capabilities remain available.

Accepted-job rerun development was explicitly deferred by the operator. The
installed dispatch --retry remains a pre-acceptance rejection retry. Do not
advertise it as rerunning an accepted failed job. Deferred source is preserved
separately in /home/jeremy/Codex; it is not installed.
