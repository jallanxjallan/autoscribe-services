# AutoScribe production Worker

This source matches the deployed AutoScribe Worker modules from recovered revision
bb1b75b251ac92e7202760e97dfee0ab0cf9ef17. The production bundle from deployment
336e2f1d-21f7-4218-a55a-812a9ca24cb6 has SHA-256
5e9d5ea2639d13652294bf80527b1819a90c863b2cca17b3cb6f688127281748.
The bundle comparison normalizes deployment build path comments.

Use the sole production configuration in wrangler.toml. The four existing
secret bindings remain managed by Cloudflare. Reconcile deployment settings
and confirm that the credentials and secret bindings will be retained before
an authorized deployment. Do not run migrations against an already migrated
production database solely to check it.

The Worker notifies the production tunnel at asc.jeremyallan.com on the
existing input-available path. D1 and R2 keep the existing bindings and the
30-day forensic lifecycle. The active vault route uses the registered
project and origin in the deployed authorization and catalogue. Development
configuration is historical in recovery/cloudflare-worker-004.
