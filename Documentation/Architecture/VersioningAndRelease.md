# Versioning and Release

The organization's
[VERSIONING.md](https://github.com/computer-mcp/.github/blob/master/VERSIONING.md)
owns shared version, plugin API, tag, release-content, provenance and recovery
rules. This document owns plugin-trae's version sources, package boundaries and
acceptance requirements. [Release](../Reference/Release.md) describes the
repository's release procedure.

## Version Authority and Package Contents

| Shipped component | Authoritative source | Derived fields | Update and check |
| --- | --- | --- | --- |
| `trae.zip` plugin package | `version` in `computer-mcp-plugin.toml` | adapter `--version`, MCP server version, builder receipt | Edit the manifest; the adapter reads it at launch; run `python3 -m unittest discover -s Tests -p 'test_*.py'` |

The archive contains the manifest, `bin/`, `skills/`, the README, license,
notices and `Documentation/`. Any change to those files ships only under a new
package version. Tests, scripts and workflows are outside the archive.

## Dependencies and Verified Combinations

The package uses the Python standard library only and requires Python 3.13 or
newer on the host launch PATH. CI runs the tests on Python 3.13 and 3.14 and
checks that 3.11 and 3.12 are rejected before any vendor process starts.

`bin/plugin_runtime.py` is a byte-identical copy of the organization's canonical
runtime. Its reusable CI workflow pin and the copied file are updated together,
with the adapter tests passing.

`bin/trae_acp.py` pins the exact TRAE CLI version output and ACP agent identity,
and the adapter checks both before creating or reconnecting a session. A
different vendor version requires a reviewed update of those constants, verified
with `Scripts/validate_native.py` against the real executable.

`Scripts/validate_host.py` accepts only the reviewed Computer MCP host release
it names. Supporting a newer host requires validating against it and updating
that check.

## Candidate and Acceptance

The candidate is the CI artifact for a reviewed `master` commit. CI uploads
`trae-plugin-<full-commit-sha>-<python-version>` containing `trae.zip` and
`package-receipt.json`. The release workflow selects the Python 3.13 artifact
and rebuilds with `python3 Scripts/build_package.py`, requiring byte-identical
archives. `Tests/test_package.py` checks package determinism, runtime closure
and the packaged manifest.

Manual acceptance requires the native handshake check with
`Scripts/validate_native.py` and the isolated host check with
`Scripts/validate_host.py` against the exact candidate archive. Neither check
sends a model prompt; authenticated model execution is separate evidence.
Record manual results and their limits in the Release notes.

An archive whose digest matches the accepted one keeps its archive acceptance.
Changes to packaged files, the pinned TRAE CLI or the reviewed host require the
affected checks again.

## Entry Points and Local Outputs

| Operation | Entry point |
| --- | --- |
| Tests and candidate build | `.github/workflows/ci.yml`; `python3 -m unittest discover -s Tests -p 'test_*.py'`; `python3 Scripts/build_package.py dist` |
| Native acceptance | `python3 Scripts/validate_native.py --executable <trae-cli> --output <new-directory>` |
| Exact archive host acceptance | `python3 Scripts/validate_host.py --host <computer-mcp> --archive dist/trae.zip --output <new-directory>` |
| Dry run, publication and recovery | `.github/workflows/release.yml`; [Release procedure](../Reference/Release.md) |

The builder refuses to overwrite a different archive, and both validation
scripts require a new output directory. Use ignored `dist/` or `.build/` paths
for local outputs, and remove them after acceptance unless retained evidence is
needed.
