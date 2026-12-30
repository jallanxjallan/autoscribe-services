# NUC Cloudflare administration

Run `./cloudflare-admin/install.sh` from a checkout of autoscribe-services. The installer uses the NUC’s existing Python 3.13 at `/home/jeremy/Python3.13Env/bin/python`, Node.js 20.20.2 at `/usr/bin/node`, npm 11.12.1 at `/usr/bin/npm` and the committed npm lockfile. Wrangler stays at 4.50.0, the production deployment pin. Dependencies live under `~/.local/share/cloudflare-admin`. The entry points are `wrangler`, `cfadmin` and `cfadmin-save-token` in `~/.local/bin`. No global npm install is needed.

## Human OAuth

Run `wrangler whoami` to check the existing OAuth session and account. Wrangler attempts its supported refresh automatically. Use `wrangler login` if a browser authorization is necessary. The launcher clears API credentials inherited from the shell, forces an empty dotenv file and disables metrics. Use an absolute Wrangler config path for project operations from arbitrary directories. Plan promotion defaults to the permanent launcher. Its `--config` and optional `--wrangler` arguments retain their usual meaning.

## Dedicated inspection identity

Create an [account-owned custom API token](https://developers.cloudflare.com/fundamentals/api/get-started/account-owned-tokens/) named `system-infrastructure-audit`. Verify the policy in the dashboard before creation.

| Scope | Read permissions |
|---|---|
| Intended Cloudflare account | Account Settings, Workers Scripts, D1, Workers R2 Storage, Cloudflare Tunnel |
| Intended zone only | Zone, DNS, Workers Routes |

Narrow resources wherever the required inventory endpoints support it. Leave an unavailable inspection unresolved if Cloudflare requires an Edit, Write or unrelated grant. For an endpoint that does not accept account-owned tokens, verify support and scope before choosing a separate user-owned token.

On the NUC, invoke `cfadmin-save-token --account ACCOUNT_ID` and paste the token into its hidden terminal input. The optional `--dialog` opens a masked local desktop prompt. The helper uses the supported token verification endpoint and saves to `~/.config/cloudflare-admin/audit-token` with mode 0600 in a mode-0700 directory. For a user-owned token, pass `--user-owned` to the helper and to the inspection commands. The inspection client always uses the dedicated file. It loads the bearer as `CLOUDFLARE_API_TOKEN` within its own process and ignores any ambient credential. Do not store the token in Git, shell startup, a synchronized directory or this document.

Check expiry with `cfadmin status --account ACCOUNT_ID`. To rotate, verify the new dashboard policy against the table, create a replacement, and move the current file to a private backup within the same directory. Run the masked helper for the replacement and verify it with `cfadmin audit`. Restore the backup if the new token fails. After verification and with authorization, revoke the superseded token in the dashboard and remove the private backup.

## Command reference

Every command requires an explicit account ID. Use `--json` for structured output. IDs can be copied from Cloudflare’s resource metadata.

| Command | Additional arguments and output |
|---|---|
| `status` | Optional `--zone`. Shows token status and expiry, account and selected zone. |
| `workers` | Optional `--worker`. Lists Workers and shows the selected Worker’s active deployment, traffic allocation, subdomain and schedules. |
| `bindings` | Requires `--worker`. Shows binding metadata and safe configuration fields. Repeat `--boolean-flag NAME` for a named plain-text boolean. Binding credentials are excluded. |
| `routes` | Requires `--zone`. Lists zone routes and Worker custom domains. |
| `dns` | Requires `--zone`. Repeat `--dns-name HOST` to limit the displayed records. Only A, AAAA and CNAME targets are displayed. |
| `d1` | Optional `--database UUID`. Lists database identities and reads selected schema and migration history. |
| `r2` | Optional `--bucket NAME`. Lists buckets and selected lifecycle rules. No objects are read. |
| `tunnels` | Optional `--tunnel UUID`. Lists live and deleted Tunnels and shows selected connector and ingress metadata. No connector credential is read. |
| `audit` | Requires `--zone` and `--worker`. Runs all sections. Add the D1, R2 and Tunnel identifiers for detailed verification. |

Exit code 0 means every requested section succeeded. Exit code 2 means command usage or local credential failure. Exit code 3 means one or more sections failed. The audit continues through independent sections. API errors retain numeric HTTP and Cloudflare codes and omit provider messages. HTTP 401/403 indicates authentication or permission denial. HTTP 404 means the resource is absent or concealed from the caller. A successful list with no named match establishes absence from that listing’s authorized scope.

D1 uses the documented POST query endpoint with two fixed SELECT statements against SQLite schema metadata and the Wrangler migration ledger. There is no arbitrary SQL input. Other inspection requests are GET. [D1 Query API](https://developers.cloudflare.com/api/d1/methods/query/)
