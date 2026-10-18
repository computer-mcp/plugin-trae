<picture>
  <source media="(prefers-color-scheme: dark)" srcset="Documentation/Brand/header-dark.png">
  <img alt="Computer MCP — TRAE" src="Documentation/Brand/header-light.png">
</picture>

# Computer MCP — TRAE

Part of the [Computer MCP](https://computer-mcp.github.io/) family.
**Wherever you chat, your computer is there.**

This independent plugin connects Computer MCP to a user-installed TRAE CLI
through its documented Agent Client Protocol (ACP) stdio interface. Native
conversation storage, tools, configuration and account authentication belong
to TRAE. Computer MCP owns admission, workspaces, approval policy and runtime
generation selection.

The supported native baseline is TRAE CLI `0.207.1-tob` on macOS arm64 with
Python 3.13 or newer. Its native version command reports
`traecli 0.207.1 (public edition)`; its ACP agent identity reports
`traecli-acp` version `0.207.1-tob`. Both are checked before session use.

See [the interface contract](Documentation/Reference/Interface.md) and
[package architecture](Documentation/Architecture/Package.md). Vendor CLI
installation, entitlement and login remain separate user operations. The
vendor executable and credentials are never included in a plugin package.

The tested enterprise distribution requires an authenticated account before
session creation. Native handshake, fixture, exact-package and authenticated
model results are separate evidence; package validation does not establish
account access.

## Use

Install the plugin through Computer MCP, provide the declared external
dependencies, and select the intended workspace. Open a TRAE session, inspect
its status, then start a prompt. Read bounded events and the retained turn
result. Review native permission requests through the host's approval flow.
Close the session and confirm cleanup before releasing retained handles.

For a direct stdio client, run `bin/trae-mcp-adapter --executable /absolute/path/to/traecli`.
The executable can also be selected through `TRAE_CLI_EXECUTABLE`; otherwise it
is resolved as `traecli` on the launch PATH. `--help` and `--version` do not
start the native CLI or authenticate an account.

## Validation

```sh
python3 -m unittest discover -s Tests -p 'test_*.py'
python3 Scripts/build_package.py dist
python3 Scripts/validate_native.py --executable /absolute/path/to/traecli --output "$(mktemp -d)/native-check"
python3 Scripts/validate_host.py --host /absolute/path/to/computer-mcp --archive dist/trae.zip --output "$(mktemp -d)/host-check"
```

Output directories must be new for each acceptance attempt. Native validation
uses isolated unauthenticated state; host validation uses controlled fixtures
through the actual archive and standalone host. Neither replaces a running App
or sends a real model prompt. The package includes no vendor executable.

## License

Computer MCP-owned code and resources use the
[Functional Source License 1.1, Apache 2.0 Future License](LICENSE)
(FSL-1.1-ALv2). [Third-party notices](THIRD_PARTY_NOTICES.md) identify the
separate rights covering the runtime, the TRAE executable and ACP.
