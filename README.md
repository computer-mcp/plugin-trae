<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/logo/logo-dark.png">
    <img src=".github/assets/logo/logo-light.png" width="128" height="128" alt="">
  </picture>
</p>

<h1 align="center">TRAE</h1>

<p align="center">Computer MCP family plugin for TRAE sessions through ACP.</p>

<p align="center">
  <a href="https://github.com/computer-mcp/plugin-trae/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/computer-mcp/plugin-trae/ci.yml?branch=master&label=CI&style=flat"></a>
  <a href="computer-mcp-plugin.toml"><img alt="Python 3.13 or newer" src="https://img.shields.io/badge/Python-3.13%2B-blue?style=flat"></a>
  <a href="computer-mcp-plugin.toml"><img alt="Platform: macOS arm64" src="https://img.shields.io/badge/platform-macOS%20arm64-lightgrey?style=flat"></a>
  <a href="LICENSE"><img alt="License: FSL-1.1-ALv2" src="https://img.shields.io/badge/license-FSL--1.1--ALv2-blue?style=flat"></a>
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#usage">Usage</a> ·
  <a href="docs/Reference/Interface.md">Interface</a> ·
  <a href="docs/Architecture/Package.md">Architecture</a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

## Overview

This independent plugin connects [Computer MCP](https://computer-mcp.github.io/) to a
user-installed TRAE CLI through its documented Agent Client Protocol (ACP) stdio interface.
Native conversation storage, tools, configuration and account authentication belong to TRAE.
Computer MCP owns admission, projects, approval policy and runtime generation selection.

The supported native baseline is TRAE CLI `0.207.1-tob`. Its version command reports
`traecli 0.207.1 (public edition)` and its ACP agent identity reports `traecli-acp` version
`0.207.1-tob`; both are checked before a session is used.

## Quick look

| Contribution | What it adds |
| --- | --- |
| `acp` MCP server | `trae.session.*` tools to open, list, inspect, prompt, close and release sessions; `trae.turn.*` tools for results, paged events, cancellation and release; `trae.permissions.list` and `respond` for native permission requests |
| `trae` skill | How to use TRAE sessions with explicit permission responses and bounded events |

Install the plugin in the host, provide `traecli` and Python 3.13 or newer, then open a session in
a project.

## Install

1. Install TRAE CLI, obtain its entitlement and log in yourself. The vendor executable and
   credentials are never included in the plugin package.
2. Build the archive with `python3 scripts/build_package.py dist`, which writes `dist/trae.zip`.
3. Install it through Computer MCP and provide the declared dependencies: `traecli` and
   `python3` (3.13 or newer).

The tested enterprise distribution requires an authenticated account before a session can be
created.

## Usage

Select the intended project, open a TRAE session and check its status, then start a prompt. Read
bounded events and the retained turn result, and review native permission requests through the
host's approval flow. Close the session and confirm cleanup before releasing retained handles.
The host may prefix tool names; discover the actual tools.

For a direct stdio client, run:

```sh
bin/trae-mcp-adapter --executable /absolute/path/to/traecli
```

The executable can also come from `TRAE_CLI_EXECUTABLE`; otherwise `traecli` is resolved on the
launch `PATH`. `--help` and `--version` neither start the native CLI nor authenticate an account.

## Requirements

- Computer MCP on macOS arm64.
- TRAE CLI `0.207.1-tob`, installed and logged in separately.
- Python 3.13 or newer.

## Documentation

See the [interface contract](docs/Reference/Interface.md), the
[package architecture](docs/Architecture/Package.md) and the
[release process](docs/Reference/Release.md). To validate a checkout:

```sh
python3 -m unittest discover -s tests -p 'test_*.py'
python3 scripts/build_package.py dist
python3 scripts/validate_native.py --executable /absolute/path/to/traecli --output "$(mktemp -d)/native-check"
python3 scripts/validate_host.py --host /absolute/path/to/computer-mcp --archive dist/trae.zip --output "$(mktemp -d)/host-check"
```

Each acceptance attempt needs new output directories. Native validation uses isolated
unauthenticated state; archive validation checks exact extraction. Neither establishes reviewed package/provider authority.

For source/development authority acceptance, use explicit clean source commits:

```sh
python3 scripts/validate_host_source.py \
  --host-source /absolute/path/to/host --host-sha FULL_40_CHARACTER_HOST_SHA \
  --plugin-source /absolute/path/to/plugin --plugin-sha FULL_40_CHARACTER_PLUGIN_SHA \
  --output "$(mktemp -d)/source-run"
```

Choose a fresh absolute output directory outside both source checkouts and their
ancestors. The driver stages isolated snapshots, builds the exact plugin archive and
selects it in an isolated Host using a deterministic ACP fixture.
It requires macOS and the host Swift test toolchain, records the exact pair and
fresh case evidence, and removes its source/build exports. It never contacts an
installed App, a production control socket or the native vendor. Source runtime,
native handshake, exact-package and authenticated model results are separate
acceptance evidence. The final reviewed host pin and remote CI acquisition remain
pending coordinated integration.

The manifest requests provider Project write; callers need Plugin use plus
Project read for inspection or Project write for execution and retained-state
mutation. Skill consumption also requires Skills. The current offline sandbox
draft declares no config reads or network access. Native login/config/network
needs and the owner's final execution-mode choice remain unresolved; this draft
does not claim authenticated model suitability.

## Contributing

See the [contributor guide](CONTRIBUTING.md).

## License

Computer MCP-owned code and resources use the
[Functional Source License 1.1, Apache 2.0 Future License](LICENSE) (FSL-1.1-ALv2).
[Third-party notices](THIRD_PARTY_NOTICES.md) identify the separate rights covering the runtime,
the TRAE executable and ACP.
