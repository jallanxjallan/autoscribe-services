# Server plan lifecycle

Use the existing Cloudflare D1 administrative authority. Dispatch, Retrieve and pipeline principals have no promotion grants. The old Biznet snapshot command and the NUC promotion client do not implement this graph publication procedure.

For read-only catalogue inspection, run `plan-promotion --config /absolute/path/to/cloudflare-worker/wrangler.toml production`. The Python 3.13 command defaults to `~/.local/bin/wrangler` from the [Cloudflare administration installation](../cloudflare-admin/README.md). The explicit `--wrangler` override remains available.

The approved source row is identified by canonical plan slug and full Control commit. Its source is a UTF-8 JSON string with compiler set to asc.graph.v1, revision, the authored plan, steps keyed by identity, instructions keyed by identity and versions keyed by registered component. Each instruction carries id, label, kind and body. Each version is the lowercase SHA-256 of the executable in the selected server release. The proofreading row in migration 0009 shows the complete format. Never include executable bytes, service credentials or environment files.

For each promotion or update, review the immutable source graph and its digest, including compiler, revision and version declarations. Use the approved graph digest in the proposal evidence under graph_digest. Include label, operation, plan_id, revision, previous_revision, previous_operation and evidence in the review. Record the exact proposal SHA-256 and approving operator in plan_operations. The operation must match the approved proposal. Use a D1 batch containing the two parameterized statements below. The second statement invokes the existing atomic lifecycle and stale-state checks.

```sql
INSERT INTO approved_graphs(plan_id,revision,approval_digest,source)
VALUES(?,?,?,?);
INSERT INTO plan_operations(proposal,operation,plan_id,previous_revision,
 revision,previous_operation,label,approval,evidence)
VALUES(?,?,?,?,?,?,?,?,?);
```

For rollback or restore, use only the second statement with the original approved graph digest and the selected historical revision. Withdrawal requires only the lifecycle statement and the current revision. Never mutate a stored graph. The Worker checks the graph digest and resolves the ordered graph on first delivery. A reserved job retains its immutable runtime bytes through subsequent catalogue changes. A rejected dependency blocks queue release.

The server-only changes leave administrative proposal generation and operator approval outside the Worker. The D1 administrator must supply the reviewed proposal and source bytes. No new credentials or account grants are required.
