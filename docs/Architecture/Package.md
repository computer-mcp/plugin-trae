# Package architecture

The adapter implements an ACP client behind a standard stdio MCP contribution.
`bin/trae_acp.py` owns TRAE protocol framing, capability negotiation, correlation,
permission requests and event delivery. The adapter owns session and turn
handles; TRAE owns native session persistence. No shared Agent abstraction or
Codex protocol projection is involved.

The private `bin/plugin_runtime.py` provides bounded MCP I/O, schema validation,
event retention and POSIX process supervision. It is copied from the
organization's first-party canonical runtime in
[`plugin-runtime/`](https://github.com/computer-mcp/github-workflows/tree/master/plugin-runtime)
and is shipped within this package. CI checks it against the pinned organization
workflow. It does not import another installed plugin.
Python's standard library provides these mechanisms without a new dependency
graph. ACP transport remains private to this adapter rather than introducing
an SDK or protocol authority in the host.

The installed `acp` contribution negotiates the Host vendor execution channel
before executable lookup. Its manifest binds the launch signature and adapter
runtime files by SHA-256. Host resolves the vendor dependency and owns the
version probe, workload and retirement receipt for each acquisition. The adapter
owns ACP framing, native correlation and its session and turn records. A direct
standalone launch supervises its own vendor process group and requires positive
cleanup confirmation.

The host supplies the working directory and admits risky operations. Every
retained session/turn acquisition binds its host work-invocation identity;
continuations retain the original runtime. Native permission selections must
remain explicit, scoped and transient. The adapter cannot grant persistent
host trust or approve its own host operation ticket.


## Validation boundaries

The standard plugin suite builds the archive, launches its MCP contribution
with explicit dependency bindings, and checks its catalog, declarations and
adapter behavior. The ACP peer drives native startup, streaming, errors and
permission responses. A Host carrier double exercises the adapter's side of
managed invocation, cancellation and retirement. The exact-pair source consumer
checks the real Host's package installation, authority, worktree containment and
scoped writer revocation against the pinned source.

The common Host smoke is pending Host-side integration. Its minimal TRAE
scenario uses package `trae`, contribution `acp` and tool
`trae.session.list` with `{}`. Expect structured result `{"sessions":[]}` with
a successful tool response in a fresh runtime. Bind `python-runtime` to an
absolute Python 3.13+ interpreter and `trae-cli` to the executable
`tests/Fixtures/acp.py`. Stage the fixture where the Host can bind it, with
`python3` on its clean launch PATH or with the bound interpreter as its
shebang. Use the existing exact-pair fixture grants for this call: caller
Plugin use and Project read, provider Project write in the selected project.
The installed declaration sets the inspection tool's requirement to read.

## Source consumer

`scripts/validate_host_source.py` takes explicit absolute host/plugin source
paths and their full 40-character commit SHAs. Both checkouts must match and be
clean, including untracked files. The driver exports isolated Git snapshots into a
fresh absolute directory outside both source checkouts and their ancestors. In
the Host export it scopes the SwiftPM test product to the companion and its
Host fixtures and builds the native worker and execution bootstrap from that
export. SwiftPM uses the dependency versions pinned by the Host.
It never connects to an App or production control socket and has no archive
fallback or moving reference.

The driver builds and hashes the archive from the staged plugin commit. The
companion installs and selects it through the Host plugin store, checks the
installed inventory against the staged source, reviews its declarations and
grants the provider separately from two consumer profiles. A separate
lifecycle generation creates and removes host worktrees; consumer setup preserves
that generation's stored authority. Explicit interpreter/native fixture bindings
run only the repository ACP peer. Cases check admission, Skills, native transient
responses, filesystem effects, persistent container markers, retained continuation,
cancellation, scoped caller revocation and host-owned writer removal.

Independent scenarios use fresh harnesses and run concurrently under the Host's
native integration capacity limit. Container persistence, session reuse
and caller isolation keep shared ownership within their respective cases. Each
case records its result after teardown, which the test joins even if its task is
cancelled. The driver requires one fresh record per expected case and verifies
cleanup before it writes the aggregate result. It records the actual source pair
and input hashes, bounds command duration and output, and owns its subprocess
group. It removes exported sources and build output while preserving the tested
archive, per-case evidence, logs and a receipt. Failed fixture runs retain
cleanup uncertainty explicitly.
Source acceptance requires execution against the exact clean Host and plugin commits.

The packaged `validate_host.py` driver separately owns archive extraction evidence. Archive extraction cannot prove
package-principal declaration review, provider grants or container authority.
