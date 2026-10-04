# TRAE adapter guide

Read README.md, computer-mcp-plugin.toml and Documentation/Reference/Interface.md before editing.

This repository owns an independent stdio MCP adapter for the documented TRAE ACP interface. Keep vendor installation, credentials, account entitlement and saved sessions user-owned. Do not bundle the vendor binary, automatically log in, or use model prompts for package validation.

Keep protocol handling private to this adapter, with explicit capabilities and native version assertions. Do not import swift-codex schemas. Keep host risk admission, workspace selection, runtime generations and approval authority at the Computer MCP boundary. Native permission responses require an explicit scoped operation; persistent permission selections are not exposed.

Use bounded streams, events, pending requests and owned process cleanup. Retained work and continuation metadata must describe actual resources, including uncertain cleanup. Do not erase active work to update configuration.

Use Python standard library unless a dependency removes demonstrated complexity. Validate unit and process fixtures, pinned native non-model protocol, exact deterministic archive and host package/doctor integration. Report authenticated model evidence separately. Preserve immutable releases.

## Brand delivery

The organization `.github` repository owns the design system and renders every
image; the main Computer MCP repository owns ProductIdentity. Imported
`Documentation/Brand/header-light.png` and `header-dark.png` travel with the
packaged manual; `.github/brand/social.png` supplies the repository preview.
`.github/brand/brand.lock.json` binds them to the organization exports, and CI
verifies it with the shared brand-check workflow. Update imports with the
organization repository's `python3 Brand/brand.py sync`.
