#!/usr/bin/env bash
set -euo pipefail

REPO="/home/jeremy/Repos/control.git"
GIT="/home/jeremy/.local/bin/git.py"
REMOTE="https://github.com/jallanxjallan/autoscribe-control.git"
INGEST="/opt/autoscribe/services/current/bin/srv-control-ingest"

# Fetch latest instructions
"$GIT" --git-dir="$REPO" fetch --no-tags "$REMOTE" main

OLD=$("$GIT" --git-dir="$REPO" rev-parse refs/heads/main)
NEW=$("$GIT" --git-dir="$REPO" rev-parse FETCH_HEAD)

# Reject divergent histories
"$GIT" --git-dir="$REPO" merge-base --is-ancestor "$OLD" "$NEW" || {
    echo "Error: Control history has diverged" >&2
    exit 1
}

# Validate before updating
"$INGEST" --repo "$REPO" --commit "$NEW" --check-only

# Update the Control branch
if [[ "$OLD" != "$NEW" ]]; then
    "$GIT" --git-dir="$REPO" update-ref refs/heads/main "$NEW" "$OLD"
fi

# Rebuild the catalogue
if ! "$INGEST" --repo "$REPO" --commit "$NEW"; then
    if [[ "$OLD" != "$NEW" ]]; then
        "$GIT" --git-dir="$REPO" update-ref refs/heads/main "$OLD" "$NEW" || true
    fi
    exit 1
fi

echo "Control catalogue synchronized successfully."
/home/jeremy/.local/bin/asc control plans
