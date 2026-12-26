# Biznet service definition recovery

These definitions record the named Biznet system units and bridge entrypoints
observed during IDENTITY-004A. They are reference inputs for reconciling the
existing IDENTITY-004 migration scripts and fresh-host installer. They have not
been installed from this directory. The Workbench unit is parameterized for its
local account, interpreter, release, and credential file.

The bridge JSON example covers both environments. Staging currently names its
JSON document cloudflare.yaml. Supply the approved origin, credential references,
spool, project mapping, plan IDs and deployment policy on the host. Keep actual
configuration values, secrets, jobs and databases out of Git.

The source for both bridge trees is autoscribe-server recovery/biznet-bridge-583145f
with Biznet Common 06afd89ad33f65f5d59dc79861f23e33f51f4acf.
Python, cloudflared, Pandoc and Redis are runtime dependencies.
