# Interface contract

## Protocol and native baseline

The adapter uses newline-delimited ACP 1 over a dedicated owned native process.
Before creating or reconnecting a session it checks the exact native version
output and ACP agent identity. Optional load, resume, fork and close operations
require their advertised capabilities. Authentication failures remain explicit;
the adapter never invokes ACP authentication or vendor login automatically.

The native process starts with an explicit `read-only` or `workspace-write`
sandbox and `on-request` approval policy. Bypass, automatic reviewer, hook-trust
bypass, arbitrary command/config overrides and persistent permission outcomes
are not exposed. Native settings and capabilities are not a host-enforced
sandbox; operations capable of invoking native tools require `full-shell` host
admission even when the selected native sandbox is read-only.

## Tools

| Tool | Contract |
| --- | --- |
| `trae.session.open` | Start a new native session, or load, resume or fork an explicit native ID; return an adapter session handle |
| `trae.session.list` / `status` | Inspect retained adapter ownership and native identity |
| `trae.session.events` | Read bounded setup and idle session updates |
| `trae.session.prompt` | Start one text prompt and return a turn handle immediately |
| `trae.session.close` | Cancel the active turn and join native process cleanup |
| `trae.session.release` | Release a closed, confirmed session and its retained results |
| `trae.turn.result` / `events` | Inspect native completion and paged streaming events |
| `trae.turn.cancel` | Request cancellation; inspect result until it settles |
| `trae.turn.release` | Discard a completed turn's retained result |
| `trae.permissions.list` / `respond` | Inspect pending native permission requests and explicitly select one transient outcome |

The host may prefix names; discover the actual tools. Open/prompt/permission
response declare the `full-shell` risk floor. Inspection is read-only, and
cancel/close/release are destructive. Annotations are not authorization.

`session_handle` and `turn_id` are adapter-owned UUIDs. `native_session_id` is a
distinct vendor identity for a saved conversation. Open returns while setup is
in progress; inspect status before prompting. An authentication error is retained
after cleanup. At most four sessions may be live or cleanup-uncertain; at most
16 session handles and eight turns per session are retained. Capacity evicts
only confirmed retired sessions or completed turns. Explicit release never
deletes native persistence.

The work resource `computer-mcp://runtime/work/v1` reports each session and
retained turn with its creating call's host work-invocation UUID. Unbound
ordinary clients can use the tools, but their work cannot be reported as a
complete host-bound snapshot. Continuation selectors bind session/turn handles
to the original connection; they grant no authority. Completed results remain
owners until release or safe capacity eviction. Cleanup uncertainty is retained.

## Streaming and cleanup

A native process belongs to one adapter session. Only one ACP transaction may
run on that process at a time. Prompt streaming and permission requests remain
serviceable while the originating prompt waits. JSON preserves exact integers,
rejects duplicate keys and nonfinite numbers, and bounds each frame to 1 MiB.
Event pages retain at most 256 events and 256 KiB, reporting omitted events and
stale cursors. Negotiation metadata is limited to 8 KiB and terminal prompt
metadata to 64 KiB. A malformed response, unknown correlation, identity mismatch or
unconfirmed cleanup cannot become a successful result.

Permission requests expose a bounded review record and opaque adapter request
ID. An explicit response can choose only an offered `allow_once` or
`reject_once` option, or cancel. Persistent options are never selected.
Cancellation and permission expiry return ACP's `cancelled` outcome. An
operation is consumed before its response is written; an uncertain write must
not be automatically replayed. Host authorization applies independently to the
response tool. Merely reading a request grants nothing. Bounded turn events
retain the reviewed request and whether its response was written to the native
pipe. A successful write does not itself prove the native operation executed.

ACP client filesystem and terminal capabilities are not advertised. Unrecognized
agent requests receive a method-not-found response. Native TRAE tools remain
subject to the selected native policy and host admission of the originating
operation. Arbitrary MCP server injection and additional filesystem roots are
not supplied through prompt arguments.

## Sources and evidence

- [TRAE ACP interface](https://docs.trae.cn/cli_agent-client-protocol)
- [ACP initialization](https://agentclientprotocol.com/protocol/v1/initialization)
- [ACP session setup](https://agentclientprotocol.com/protocol/v1/session-setup)
- [ACP prompt and cancellation](https://agentclientprotocol.com/protocol/v1/prompt-turn)

Fixture protocol, real native handshake, package interoperability and
authenticated model behavior are separate acceptance classes.
