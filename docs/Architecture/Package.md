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

A supervisor pins each vendor process group until cleanup and returns a
positive cleanup receipt. Vendor processes receive neither private host
descriptors nor reserved Computer MCP environment metadata. User-owned vendor
environment and configuration remain available; this mechanism is process
ownership, not an operating-system sandbox against deliberately escaped work.

The host supplies the working directory and admits risky operations. Every
retained session/turn acquisition binds its host work-invocation identity;
continuations retain the original runtime. Native permission selections must
remain explicit, scoped and transient. The adapter cannot grant persistent
host trust or approve its own host operation ticket.
