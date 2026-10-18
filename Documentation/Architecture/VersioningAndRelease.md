# Versioning and Release

Release status: not yet released. CI builds and checks candidate archives on
every pull request and `master` push; tagging, acceptance and publication are
manual steps.

This document owns the current version and release rules for plugin-trae.

## Components and Version Authority

| Shipped component | Version meaning | Authoritative source | Derived fields | Update and read-only check |
| --- | --- | --- | --- | --- |
| `trae.zip` plugin package | SemVer 2.0.0 package version | `version` in `computer-mcp-plugin.toml` | adapter `--version`, MCP server version, builder receipt, tag `vX.Y.Z` | Edit the manifest; the adapter reads it at launch |

While the version is `0.x`, compatible fixes advance the patch number, and new
features or incompatible changes advance the minor number. Compatibility is
established by review and tests, not by comparing version numbers.

The archive contains the manifest, `bin/`, `skills/`, the README, license,
notices and `Documentation/`. Any change to those files ships only under a new
version; a published version is never rebuilt from different bytes. Changes to
tests, scripts or workflows alone do not change the archive and do not require
a release.

## Dependencies and Verified Combinations

The package uses the Python standard library only and requires Python 3.13 or
newer on the host launch PATH. CI runs the tests on Python 3.13 and 3.14 and
checks that 3.11 and 3.12 are rejected before any vendor process starts.

`bin/trae_acp.py` pins the exact TRAE CLI version output and ACP agent identity,
and the adapter checks both before creating or reconnecting a session. A
different vendor version requires a reviewed update of those constants, verified
with `Scripts/validate_native.py` against the real executable.

`Scripts/validate_host.py` accepts only the reviewed Computer MCP host release
it names. Supporting a newer host requires validating against it and updating
that check.

## Derived Metadata and Drift Checks

`Scripts/build_package.py` verifies the plugin ID and produces the same archive
bytes from the same source; `Tests/test_package.py` checks determinism and the
packaged manifest. The builder's receipt prints the ID, version and SHA-256.
Agreement between the manifest version and the release tag is checked manually
when tagging.

## Candidate, Acceptance and Publication

The candidate is the CI artifact for a reviewed `master` commit. Acceptance
requires a byte-identical local rebuild, the native handshake check with
`Scripts/validate_native.py`, and the isolated host check with
`Scripts/validate_host.py` against the exact archive. Neither check sends a
model prompt; authenticated model execution is a separate check and is never
implied by these results.

A signed annotated `vX.Y.Z` tag binds the accepted commit, and the GitHub
Release publishes that exact `trae.zip` with the CI run's `package-receipt.json`.
Published tags and archives are immutable; a defect is fixed in a new version.

## Evidence Reuse and Invalidation

The CI artifact name binds the source commit and Python version, and the receipt
binds the archive SHA-256. An archive whose digest matches the accepted one
keeps its acceptance. Any change to a packaged file, the pinned TRAE CLI or the
host produces inputs that need the affected checks again.

## Entry Points and Artifact Retention

| Operation | Existing command or explicit manual procedure | Required access |
| --- | --- | --- |
| Version update and check | Edit `computer-mcp-plugin.toml`; `python3 -m unittest discover -s Tests -p 'test_*.py'` | Local checkout |
| Candidate validation and build | `ci.yml`; locally `python3 Scripts/build_package.py <new directory>` | CI or local checkout |
| Status and interrupted-run recovery | Rerun the failed CI job or check; outputs go to new directories | Repository Actions |
| Acceptance and publication | Manual steps above | Signing key and release write access |
| Cleanup | Delete local output and evidence directories | Local checkout |

The builder refuses to overwrite a different archive, and both validation
scripts require a new output directory, so earlier results stay intact. Keep
local evidence outside the repository.
