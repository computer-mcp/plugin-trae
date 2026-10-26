---
description: Keep the TRAE ACP adapter's protocol private and bounded, its permission responses scoped, and its validation reproducible.
---
# plugin-trae Agent Guide

## Task Route

- Read `docs/Reference/Interface.md` before editing.

## Adapter

- This repository owns an independent stdio MCP adapter for the documented TRAE
  ACP interface. Saved sessions stay user-owned.
- Keep protocol handling private to this adapter, with explicit capabilities
  and native version assertions. Do not import swift-codex schemas.
- Native permission responses require an explicit scoped operation; persistent
  permission selections are not exposed.
- Use bounded streams, events and pending requests, and clean up the processes
  it owns. Retained work and continuation metadata describe actual resources,
  including uncertain cleanup. Do not erase active work to update
  configuration.
- Use the Python standard library unless a dependency removes demonstrated
  complexity. Validate unit and process fixtures, the pinned native non-model
  protocol, the exact deterministic archive and host package integration.
  Report authenticated model evidence separately, and preserve immutable
  releases.
