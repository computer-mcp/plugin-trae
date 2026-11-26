# Contributing

Follow the organization's [contribution flow](https://github.com/computer-mcp/.github/blob/master/CONTRIBUTING.md).
Contributions are provided under this repository's [license](LICENSE).

Run validation with Python 3.13 and 3.14:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_*.py'
python3 scripts/build_package.py dist
```

Run `python3 tests/check_runtime_rejection.py` separately with Python 3.11 and
3.12 to verify refusal before native execution. Run `actionlint` for workflow
changes. CI aggregates package, unsupported-runtime and shared runtime checks
in `validate`; source policy runs separately.

[Release verification](docs/Reference/Release.md) describes native and host
acceptance. Use ignored `dist/` or `.build/` directories for local output and
remove it after verification. For source-consumer runs, choose a fresh absolute
output directory outside both source checkouts and their ancestors. Keep account
credentials and private native output out of contributions.


Use the [source consumer](docs/Architecture/Package.md#source-consumer) for the
reviewed package authority contract. Its CLI requires explicit clean host/plugin
paths and full SHAs; a dirty development draft cannot produce exact-commit
acceptance. Python unit/process tests cover deterministic peers and driver
failure handling. The Swift companion must also compile and execute on the
coordinator's serialized host acceptance path. Do not substitute formatter lint,
mocked driver evidence or archive extraction tests for that run. Native,
archive/package, authenticated account and signed-App evidence remain separate.
