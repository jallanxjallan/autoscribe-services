# Release provenance

Keep the release manifest with the immutable artifact and its GitHub source.
Identify the canonical repository URL and full source commit, the exact
commits of bundled shared components, the dependency lockfile SHA-256, the
build artifact SHA-256, the installation tooling revision and checksum, and
the UTC deployment timestamp. Use an installation receipt for fields known
only during activation. Include the source tree dirty flag. When a field does
not apply or is unavailable for an older release, record that explicitly.

New installers must resolve approved GitHub source to an exact commit, verify
the selected checkout and reject unknown revisions or unexpected tracked or
untracked changes. Verify released payload digests before activation. Preserve
historical manifests. Add reconciliation evidence beside an existing record
when the recorded identifier is unavailable or its payload has drifted.

Recovery provenance identifies the historical claim and the independently
verified recovery commit or artifact digest. An installed source snapshot
preserves evidence and requires review before integration into main. Treat
external runtime binaries and assets as dependencies with an upstream source,
version and digest. Actual environment configuration, credentials and
operational state belong outside source Git.
