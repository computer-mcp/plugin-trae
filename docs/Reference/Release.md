# Release

Release status: [CI](https://github.com/computer-mcp/plugin-trae/blob/master/.github/workflows/ci.yml)
builds candidate archives on pull requests, `master` pushes and manual runs.
[`release.yml`](https://github.com/computer-mcp/plugin-trae/blob/master/.github/workflows/release.yml)
implements dry runs and publication. It first runs the exact-pair Host interop
gate for the release source. Native handshake and standalone archive extraction
are manual acceptance checks.

The organization [VERSIONING](https://github.com/computer-mcp/.github/blob/master/VERSIONING.md)
owns version rules, including tags, version choice and the changelog. This
reference records this repository's version sources, compatibility, release
procedure and checks. The shared
[release workflow guide](https://github.com/computer-mcp/github-workflows/blob/master/docs/plugin-release.md)
describes workflow verification and recovery.

## Components and Version Sources

| Shipped component | Version meaning | Version source | Mirrors and derived fields | Update and read-only check |
| --- | --- | --- | --- | --- |
| `trae.zip` plugin package | Package version | `version` in [`computer-mcp-plugin.toml`](../../computer-mcp-plugin.toml) | adapter `--version`, MCP server version, builder receipt, release tag, `release-receipt.json`, catalog entry | Edit the manifest; the adapter reads it at launch; run the Python tests |

The archive contains the manifest, `bin/`, `skills/`, the README, license,
notices, `CONTRIBUTING.md`, `docs/`, and the README images
`.github/assets/logo/logo-light.png` and `.github/assets/logo/logo-dark.png`.
Tests, build scripts and workflows are excluded
from the archive.

## Compatibility Surface

The package contributes a stdio MCP adapter and Skills.
[Interface](Interface.md) owns its MCP tools and resources, ACP contract, session
and turn handles, permission responses, bounded events and cleanup behavior.
The manifest owns `plugin_api` and the minimum host, platform and architecture
declarations in `[compatibility]`. Validate changes to those bounds against
the selected host.

## Dependencies and Verified Combinations

The package uses the Python standard library only and requires Python 3.13 or
newer on the host launch PATH. CI runs the tests on Python 3.13 and 3.14 and
checks that 3.11 and 3.12 are rejected before any vendor process starts.

`bin/trae_acp.py` pins the exact TRAE CLI version output and ACP agent identity,
and the adapter checks both before creating or reconnecting a session. A
different vendor version requires a reviewed update of those constants, verified
with `scripts/validate_native.py` against the real executable.

`scripts/validate_host.py` validates exact archive extraction with an explicit
host binary and records the host version and binary SHA-256, archive SHA-256,
manifest-byte identity and executable mode. It does not enforce a named host
release or establish reviewed provider authority.

`scripts/validate_host_source.py` separately exercises package/provider authority
through the deterministic source companion. It requires explicit clean host and
plugin checkouts at full 40-character SHAs and records the actual pair, input
hashes and fresh case evidence. Fixture protocol, source-consumer authority,
native handshake, exact-package extraction and authenticated model behavior
remain separate evidence classes.

## Derived Metadata and Drift Checks

`scripts/build_package.py` verifies the plugin ID and produces the same archive
bytes from the same source. Its builder receipt prints the ID, version and
SHA-256. `tests/test_package.py` checks package determinism, runtime closure and
the packaged manifest.

`bin/plugin_runtime.py` is a byte-identical copy of the organization's canonical
runtime. The `runtime` job in `ci.yml` verifies its digest against the pinned
`plugin-runtime.yml`; runtime updates and that workflow pin move together, with
the adapter tests passing.

## Candidate, Acceptance and Publication

The release workflow verifies the package against the tagged source and accepted
CI artifact. After the workflow finishes, maintainers can replace release
attachments under this repository's [versioning policy](https://github.com/computer-mcp/plugin-trae/blob/master/VERSIONING.md).
Consumers that pin an archive digest must approve the replacement digest.

### Dry run and acceptance

1. Obtain successful `ci.yml` push CI on `master` for the reviewed candidate
   commit. CI uploads `trae-plugin-<full-commit-sha>-<python-version>` containing
   `trae.zip` and `package-receipt.json`; the release caller selects exactly
   `trae-plugin-<full-commit-sha>-3.13`.
2. Dispatch `release.yml` with that commit as `ref` and `publish: false` (the
   default). The release build must match the commit verified by Host interop.
   The workflow rebuilds with `python3 scripts/build_package.py` and requires
   byte-identical archives. Inspect the `plugin-release-<run-id>-<attempt>`
   Actions artifact: `assets/` contains the verified `trae.zip`,
   `release-receipt.json` and `SHA256SUMS`. An untagged dry run reports the
   signed annotated version tag still required for publication.
3. Run `scripts/validate_native.py` for the native handshake and
   `scripts/validate_host.py` for extraction validation of that exact archive.
   Preserve the exact-pair interop receipt from the release run for package and
   provider authority acceptance. These checks send no model prompt.
   Record commands, archive digest, source SHAs, native and host versions, results and limits
   in a draft Release's notes, targeting the full candidate commit SHA.
   Distinguish fixture, non-model native, host and authenticated model evidence;
   these package checks do not establish account access, model behavior or
   production installation.

### Publish

Create the version tag that [VERSIONING](https://github.com/computer-mcp/.github/blob/master/VERSIONING.md) requires on the accepted commit, with the version matching
`computer-mcp-plugin.toml`. Dispatch `release.yml` with that tag as
`ref` and `publish: true`. The reusable workflow verifies the source, signature,
manifest and CI provenance, rebuilds and compares the archive, then completes
and publishes the draft with `trae.zip`, `release-receipt.json` and `SHA256SUMS`.
The CI builder's `package-receipt.json` remains build metadata.

## Evidence Reuse and Invalidation

The CI artifact name identifies the source commit and Python version. The release
workflow verifies CI provenance and artifact digests; `release-receipt.json`
records the commit, CI run and attempt, artifact digest and archive SHA-256.

An archive with the accepted digest keeps its archive acceptance for the tested
combination. Reuse of manual results is reviewed against the native dependency,
selected host, check definitions and relevant environment recorded with them.
Changes to packaged files produce a new archive and require the affected checks
again. A check-only change can reuse unchanged archive bytes with fresh affected
checks. Source tests do not replace installation, native or authenticated
execution evidence. Keep failed-check output and result limits with the manual
acceptance record.

## Entry Points and Artifact Retention

| Operation | Existing command or explicit manual procedure | Required access |
| --- | --- | --- |
| Version update and check | Edit `computer-mcp-plugin.toml`; `sh scripts/test_plugin.sh "$(mktemp -d)"` | Local checkout |
| Candidate validation and build | `ci.yml`; locally `sh scripts/test_plugin.sh dist` | CI or local checkout |
| Native acceptance | `python3 scripts/validate_native.py --executable <trae-cli> --output <new-directory>` | User-installed native executable |
| Exact archive extraction | `python3 scripts/validate_host.py --host <computer-mcp> --archive dist/trae.zip --output <new-directory>` | Reviewed host binary and candidate archive |
| Source-consumer authority acceptance | `python3 scripts/validate_host_source.py --host-source <absolute-host-checkout> --host-sha <full-host-SHA> --plugin-source <absolute-plugin-checkout> --plugin-sha <full-plugin-SHA> --output <fresh-absolute-directory>` | Clean reviewed source pair and host Swift test toolchain |
| Acceptance and publication | Manual checks above; dispatch `release.yml`, dry run first | Repository Actions; publication also needs a signing key and release write access |
| Status and interrupted-run recovery | Inspect CI or `release.yml`; follow [Retry](#retry) | Repository Actions |
| Cleanup | Delete obsolete local output and evidence directories | Local checkout |

The builder refuses to overwrite a different archive, and the validation
scripts require a new output directory. Use ignored `dist/` or `.build/` paths
for native and archive outputs. Choose a fresh absolute source-consumer output
directory outside both source checkouts and their ancestors. Remove outputs after
acceptance unless retained evidence is needed. The [interop workflow](../../.github/workflows/interop.yml)
sets the retention period for registered-consumer evidence.

### Retry

For interrupted publication, use **Re-run failed jobs** and follow the shared
[recovery guide](https://github.com/computer-mcp/github-workflows/blob/master/docs/plugin-release.md#run-and-recover)
for frozen provenance, asset conflicts and unavailable source artifacts.
