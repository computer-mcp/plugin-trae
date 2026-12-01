# Contributing

Follow the organization's [contribution flow](https://github.com/computer-mcp/.github/blob/master/CONTRIBUTING.md).
Contributions are provided under this repository's [license](LICENSE).

Run the same package and adapter suite as CI with Python 3.13 and 3.14 on PATH.
Choose an output directory for each run:

```sh
sh scripts/test_plugin.sh "$(mktemp -d)"
```

The suite builds the archive and runs the extracted adapter with a deterministic
ACP peer and a Host carrier double. It retains the archive and builder receipt
in the output directory.

Run `python3 tests/check_runtime_rejection.py` separately with Python 3.11 and
3.12 to verify refusal before native execution. Run `actionlint` for workflow
changes. CI aggregates package, unsupported-runtime and shared runtime checks
in `validate`. Source policy and exact-pair Host interop run separately.

[Release verification](docs/Reference/Release.md) describes native and host
acceptance. Use ignored `dist/` or `.build/` directories for local output and
remove it after verification. For source-consumer runs, choose a fresh absolute
output directory outside both source checkouts and their ancestors. Keep account
credentials and private native output out of contributions.


Use the [source consumer](docs/Architecture/Package.md#source-consumer) for the
reviewed package authority contract. Its CLI requires explicit clean host/plugin
paths and full SHAs. The interop workflow runs the Swift companion on relevant
changes and before release. Local case and driver coverage uses deterministic peers
and process fixtures. [Package architecture](docs/Architecture/Package.md#validation-boundaries)
describes their responsibilities and the pending common Host smoke.
