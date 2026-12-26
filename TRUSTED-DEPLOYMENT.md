# Biznet trusted source deployment

IDENTITY-004B accepts the source reconciliation in IDENTITY-004A as a baseline.
The source deployment tool prepares immutable, independently verified source
inputs for component installers. It leaves active release pointers untouched.
It does not run application builders, package hooks or application tests.
Deployment of runnable component releases requires a reviewed component recipe
and an independent check of its output.

Run the installed /usr/local/sbin/biznet-deploy through the existing
administrative SSH route with sudo. The supported commands are:

- permissions checks the transient build sandbox.
- access REPOSITORY [--independent] checks canonical main accessibility.
- build REPOSITORY FULL_COMMIT accepts zero or more --dependency REPO=FULL_COMMIT
  pins and prints the protected manifest SHA-256. Specify the complete input set
  for the intended component. The tool reads the Biznet Common pin from Agent,
  Services, Publish and Post and rejects any conflicting supplied pin. Each
  selected revision must be on canonical main.
- install REPOSITORY FULL_COMMIT MANIFEST_SHA256 independently fetches the
  authorized input set and compares artifact bytes by SHA-256 under a fresh
  dynamic identity. It installs immutable source under the existing qualified
  release root and publishes a receipt. It never activates that source.

Git fetches and clean checkouts run through deployment-git.py in transient
systemd sandboxes. Build uses the non-login biznet-build account. Verification
uses a fresh dynamic UID with a private workspace. Root collects the archives
directly into root-only staging. The installer refuses symlinks, hard links,
special files, traversal, duplicate paths and privilege-bearing modes. Releases
use a fixed protected destination with an atomic rename and no overwrite.

Public repositories use unauthenticated HTTPS. For each private repository,
authorize a unique read-only GitHub deploy key for that repository. Root installs
the private half as /etc/biznet-deploy/REPOSITORY.key, mode 0600. Install verified
GitHub SSH host keys as /etc/biznet-deploy/github_known_hosts, mode 0600. Obtain
the host keys through GitHub's published fingerprints and verify them out of
band. The specific credential pair is mounted by systemd for the duration of
each fetch. Never reuse personal or Plan Manager credentials.

A source bundle is not a deployable application artifact. Application adapters
must resolve declared dependencies, run the appropriate build as an unprivileged
identity, and independently verify the resulting executable or package. The
current Workbench/capabilities, fresh-host, Publish, Post and maintenance
activation paths still require adapter migration. Keep the legacy commands
available only for a separately authorized operation until verified replacements
exist. In particular, do not route unattended administration through the old
Jeremy-owned build workspace.

Install these tools from an administrator-controlled export of an exact main
commit using scripts/install-trusted-deploy.sh FULL_COMMIT. The installer prints
a rollback snapshot. Restore the previous saved wrapper if one existed, or
withdraw the new wrapper if it was the first installation. Source releases are
immutable inactive inputs. Retain active/historical application release pointers
for their normal rollback. Private inbox contents and credentials are outside Git.
