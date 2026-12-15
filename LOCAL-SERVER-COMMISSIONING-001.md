# LOCAL-SERVER-COMMISSIONING-001

16 December 2026. Essential commissioning review; no reinstall, rebuild, paid call,
production pipeline, public deployment or reboot performed.

## Authority and remaining blocker

The NUC (`server_id: local`) is the designated production execution host. The
client registry selects Local, retains historical Biznet job origins, and has no
automatic failover. This does not fence the old host. Deployment remains
`production_writes: false` because provider-side fencing has not been demonstrated.
Do not enable shared production writes on the strength of a local selector or
Biznet being unreachable. No credential was revoked or rotated during this review.

Operator actions, independent of Biznet availability:

1. Revoke the Dropbox OAuth authorization/refresh credentials formerly available
   to Biznet, then authorize the existing NUC rclone remote afresh. Merely unlinking
   the old desktop device is insufficient for an independent rclone OAuth grant.
   If the grant is shared, its revocation also interrupts NUC access until renewed.
2. Roll the Cloudflare API key formerly held by Biznet (the local credential uses
   CLOUDFLARE_API_KEY), or revoke every old deployment token if separately used.
   Provision the replacement only on the NUC through the existing owner-only
   ~/.config/autoscribe/credentials.env. Account-wide key rotation affects other
   consumers; update legitimate consumers too. Remove any old-host deployment
   grants that remain independently valid.
3. Remove GitHub SSH/deploy keys or tokens held by Biznet that can write Control,
   publishing-config or application repositories. Preserve NUC access with a new
   NUC-only credential if the old key was copied/shared. Revoke the old OpenAI key
   and install a NUC-only replacement to prevent the old host running paid jobs.
   Any additional provider credentials independently retained on Biznet require
   equivalent revocation; only local OpenAI and Cloudflare variable names were
   inspected, never secret values.
4. Record provider confirmation that the old grants are revoked. Check the NUC's
   replacement Dropbox/GitHub access without publishing. Only then change
   /opt/autoscribe/deployment.json production_writes to true, preserving schema,
   server_id, legacy_server_id and services_policy; update reason with the fencing
   evidence. Restart the credential-consuming user service with
   `systemctl --user restart biznet-workbench.service`. Keep Local selected.

These external revocations, rather than a file on either host, prevent Biznet
from automatically reclaiming write authority. Public/configuration production
remains blocked pending those actions. Existing local read/review operations may
be used subject to their existing operation-specific safeguards; this review did
not exercise Bali Blues production.

## Installer and updater readiness

Examined the authoritative repository register, fresh autoscribe-services main
5f598a10aed8c3951d7a0b315fd4d9757d603295, and installed release code from
biznet-agent, biznet-common, publish and post. GitHub main for those four matches
the installation report exactly: a363d94c49f5, e1ce4103ca4a, e8c05cdf587b,
d935ded3dff9 respectively. Installed bootstrap provenance remains 47605f8ae26f;
the newer services main adds the installation report, not a replacement runtime.
No source was reported missing.

Existing deployment code exports actual files from exact GitHub commits and
records fingerprints. Publish configuration validates templates/targets before
atomic selection. Publish application deployment verifies releases and restores
its previous pointer/submission entry on activation failure. Post retains verified
release activation and guards against unsafe historical rollback. Finite jobs use
pinned releases rather than requiring an idle worker restart.

Readiness limitations (deferred, no substantial updater development):

- Fresh-host bootstrap requires pre-fetched clean pushed source checkouts. Its
  origin/main equality check is not itself a fresh fetch. It switches component
  selections during the run and has no whole-install transaction, automatic
  rollback, or Workbench restart/health activation step. It is not a qualified
  transactional Local updater; do not rerun it as a routine update.
- The older Workbench manual_deploy.py does fetch exact revisions, validate,
  restart, health-check and restore previous selections, but targets the system
  unit /etc/systemd/system/biznet-workbench.service and /var/backups. The installed
  NUC uses a user unit. deploy-agent also retains a deployment-tool placeholder.
  Do not use that legacy wrapper for unattended Local activation. A future Local
  updater needs explicit user-unit activation and rollback qualification.

No redundant installation, update or rollback test was run.

## Failure handling and persistence verified

One synthetic failed-outcome smoke check used the installed biznet_common.outcomes
record function. It fsynced an owner-only JSON receipt and retained readable
isolated diagnostics under /var/lib/autoscribe/outcomes. The real notify-send call
returned 0; the desktop D-Bus service identifies MATE Notification Daemon 1.26.0.
This verifies notification delivery acceptance, not that a human saw the banner.
The user systemd environment contains DISPLAY=:0 and the session bus address.
No new notification infrastructure was added. Durable upload was deliberately
disabled for the synthetic fixture; prior installation Dropbox checks were reused.

Receipt:
/var/lib/autoscribe/outcomes/commissioning-0a1f01349713af938a48fdfb439a13643559d95624cca6a2fa76bd4c7a37a79a-dc06a97421447f62c89c0c769980820f903805202cee6058c751861cfe56fdec.json

Diagnostics: /var/lib/autoscribe/outcomes/commissioning-isolated-failure.log

Reused installation interruption-reporting checks; no second failure scenario ran.
An abruptly killed operation can retain a nonterminal original receipt and be
reported interrupted/indeterminate on inspection; this is not a claim that every
kill immediately creates a terminal notification. No recovery watcher was added.

systemctl reports Redis and user Workbench both enabled and active. loginctl
reports Linger=yes, so the user service can start at boot without desktop login;
visible desktop alerts require the normal logged-in graphical session. No reboot
was needed. Existing Post/Publish recovery timers remain retired per installation.

## Operational result

Local client selection was read again and confirmed. Reused the installation's
successful loopback health, 17-plan catalogue, three publication registrations,
all manager backend reads and configuration/font checks. Python 3.13.18 was
reverified at /home/jeremy/Python3.13Env/bin/python. No dependencies were installed.
The existing production gate is intentional, not removed pending fencing.

Outstanding: external credential fencing/replacement and safe Local Workbench
updater activation. No implementation changes were necessary within this bounded
review. This report is the sole repository change. Stop here; production exercise
begins through ordinary operator work after the credential requirements are met.
