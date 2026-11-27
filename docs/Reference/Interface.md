# Interface contract

## Protocol and native baseline

The adapter uses newline-delimited ACP 1 over a dedicated owned native process.
Before creating or reconnecting a session it checks the exact native version
output and ACP agent identity. Optional load, resume, fork and close operations
require their advertised capabilities. Authentication failures remain explicit;
the adapter never invokes ACP authentication or vendor login automatically.

The installed contribution uses the reviewed Host launch signature with the
native `read-only` sandbox. A standalone caller can select `read-only` or
`workspace-write`. Both use the native `on-request` approval policy. Bypass,
automatic reviewer, hook-trust
bypass, arbitrary command/config overrides and persistent permission outcomes
are not exposed. Native settings and capabilities do not replace host
enforcement. Local stdio
`full-shell` metadata does not itself select host Full access; the host applies
the reviewed project requirements and its additive effect requirements.

## Tools

| Tool | Contract |
| --- | --- |
| `trae.session.open` | Start a new native session, or load, resume or fork an explicit native ID; return an adapter session handle |
| `trae.session.list` / `status` | Inspect retained adapter ownership, native identity, startup errors and cleanup |
| `trae.session.events` | Read bounded setup and idle session updates |
| `trae.session.prompt` | Start one text prompt and return a turn handle immediately |
| `trae.session.close` | Cancel the active turn and join native process cleanup |
| `trae.session.release` | Release a closed, confirmed session and its retained results |
| `trae.turn.result` / `events` | Inspect native completion and paged streaming events |
| `trae.turn.cancel` | Request cancellation; inspect result until it settles |
| `trae.turn.release` | Discard a completed turn's retained result |
| `trae.permissions.list` / `respond` | Inspect pending native permission requests and explicitly select one transient outcome |

The host may prefix names; discover the actual tools. Open/prompt/permission
response report `full-shell` native risk metadata. Inspection is read-only, and
cancel/close/release are destructive. Annotations are not authorization.

`session_handle` and `turn_id` are adapter-owned UUIDs. `native_session_id` is a
distinct vendor identity for a saved conversation. A managed handle is bound to
its Host acquisition before open returns. Native setup can still be in progress,
so inspect status before prompting. You can close the handle immediately and
check its cleanup receipt. For the pinned CLI's `-32000` / `Authentication required`
startup response, `trae.session.status` retains the native code and message
after cleanup. Follow the sign-in steps below before opening another session.
At most four sessions may be live or cleanup-uncertain; at most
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
A queued prompt can settle locally without a native write. A stop after
dispatch cancels pending permission requests, sends `session/cancel` once, and
waits for the original correlated response. A settled stop leaves the session
available for a fresh turn. A stop that fails to settle retires the affected
session. Explicit close uses native `session/close` when advertised before
requesting and confirming process retirement.

Cancellation of a pending permission request and permission expiry return ACP's
`cancelled` outcome. An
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

## Reviewed host authority

The manifest requests provider Project write for owner-selected projects. The
`acp` contribution requires caller Project write by default. Exact inspection
names `trae.session.list`, `trae.session.status`, `trae.session.events`,
`trae.turn.result`, `trae.turn.events` and `trae.permissions.list` replace that
default with Project read. Close, cancellation, release and native permission
responses retain write requirements. Requirements live only in the reviewed
manifest; runtime metadata cannot lower them. Plugin use alone grants no project
access, and caller authority does not supply a missing provider grant.

Reading the shipped skill requires caller Skills and Plugin use. It neither
executes a native operation nor grants the provider Skills access. This package
has no CLI contribution or host lifecycle service declaration. Host-selected
worktree creation/removal and provider teardown belong to the host.

The shipped package uses sandbox execution with Full access off. It requests
these exact outbound hosts for the public enterprise TRAE CLI deployment.
[Volcengine domain access reference](https://docs.volcengine.com/docs/trae-cn/domain-access-control?lang=zh)

- `console.enterprise.trae.cn`
- `lf-cdn.trae.com.cn`
- `lf-trae.toscdn.com`
- `p11-market.byteimg.com`

Computer MCP uses the reviewed list as the maximum for the owner's outbound
selection, subject to applicable policy limits. The declaration uses
`include_trusted = false`. Native one-time permission responses still require a
separate explicit operation.

## TRAE account and network setup

TRAE owns account sign-in and CLI entitlement. Run `traecli login` yourself,
run `traecli login status` to check sign-in, and confirm CLI entitlement with
TRAE or your organization. Run both commands against the state used by the
session. The adapter starts `traecli acp serve` through the reviewed Host launch
signature. Session status inspects the retained setup result and runs no account
command. [TRAE CLI commands](https://docs.trae.cn/cli_command-line-parameters)

Computer MCP gives the registered provider a persistent private home shared
across its projects and launches. TRAE's default configuration is
`$HOME/.trae/traecli.toml` in that home. If your deployment sets `TRAE_HOME`,
keep it in the provider's private state and use the same directory for sign-in,
status and ACP. Signing in with your normal shell's default home prepares a
separate TRAE state. [TRAE environment variables](https://docs.trae.cn/cli_environment-variables)

For a deployment with custom endpoints, obtain the API base URL and any required
login base URL from your TRAE deployment. Set `TRAECLI_HOST` for the vendor
process when the deployment requires a custom API base. TRAE documents
`trae_login_base_url` in `traecli.toml` for the TUI `/login` flow.
[TRAE configuration reference](https://docs.trae.cn/cli_config-file)

If the deployment requires hosts outside the shipped list, use a package that
declares the exact deployment hosts in `[sandbox].network` as a custom list
with `include_trusted = false` and an accompanying purpose. Submit the changed
declaration for Computer MCP owner review before using the added access.
