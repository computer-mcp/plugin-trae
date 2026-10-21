# Release

Use [`.github/workflows/release.yml`](../../.github/workflows/release.yml) to
release `trae.zip`. The workflow calls the pinned organization release workflow;
the organization's
[consumer guide](https://github.com/computer-mcp/.github/blob/master/Documentation/Reference/PluginRelease.md)
describes its verification and recovery contract, and
[VERSIONING.md](https://github.com/computer-mcp/.github/blob/master/VERSIONING.md)
owns the shared release rules. Repository-specific acceptance requirements are
in [Versioning and Release](../Architecture/VersioningAndRelease.md).

## Prerequisites

Before the first publication, the repository owner must enable GitHub release
immutability in the repository settings. Publication refuses to proceed unless
that setting is verified as enabled and the published Release is immutable.

Official catalog notification requires the owner's decision to make this
repository public, admit it to the official catalog, and configure the
`CATALOG_APP_CLIENT_ID` Actions variable and `CATALOG_APP_PRIVATE_KEY` secret.
Until then the notification workflow can run, but it fails because those
credentials are missing and the website does not admit the repository.

## Dry Run and Acceptance

1. Obtain successful `ci.yml` push CI on `master` for the reviewed candidate
   commit. The release caller selects exactly `trae-plugin-<full-commit-sha>-3.13`.
2. Dispatch `release.yml` with that commit as `ref` and `publish: false` (the
   default). Inspect the `plugin-release-<run-id>-<attempt>` Actions artifact.
   Its `assets/` directory contains the verified `trae.zip`,
   `release-receipt.json` and `SHA256SUMS`. The workflow rebuilds the archive and
   compares it byte for byte with CI. An untagged dry run reports the signed
   annotated version tag still required for publication.
3. Perform the repository's native handshake and exact archive host acceptance.
   Record the commands, archive digest, native and host versions, results and
   limits in a draft Release's notes, targeting the full candidate commit SHA.
   Distinguish fixture, non-model native, host and authenticated model evidence;
   the package checks do not establish account access or model behavior.

## Publication and Recovery

Create the signed annotated `vX.Y.Z` tag on the accepted commit, with the version
matching `computer-mcp-plugin.toml`. Dispatch `release.yml` with that tag as
`ref` and `publish: true`. The reusable workflow verifies the source, signature,
manifest and CI provenance, rebuilds and compares the archive, then completes
and publishes the draft with `trae.zip`, `release-receipt.json` and `SHA256SUMS`.
The CI builder's `package-receipt.json` remains build metadata.

Only when `publish` is true and the reusable workflow reports `published` does
the dependent job call `notify-catalog.yml`. Only that job receives the catalog
secret. Dry runs do not request catalog reconciliation.

For interrupted publication, use **Re-run failed jobs** and follow the shared
consumer guide's recovery procedure. A draft's complete receipt freezes its
provenance; resolve asset conflicts before retrying. If recorded CI artifacts
are unavailable, delete the unpublished draft, obtain fresh successful CI and
dispatch again. Public releases are verified without modification.

If catalog notification fails, rerun only that job or manually dispatch
`notify-catalog.yml`. Verify the returned central run's deployment separately.
