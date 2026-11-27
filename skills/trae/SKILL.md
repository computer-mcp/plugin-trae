---
name: trae
description: Use the Computer MCP TRAE plugin to open or resume native sessions, send prompts, inspect streamed events, handle explicit permission requests, cancel work and release confirmed retired handles.
---

# TRAE sessions

Use the discovered `trae.*` tools when the user requests TRAE execution. The
host may add a prefix. The supported CLI and Python runtime must be installed
separately. The user signs in with `traecli login` and checks the sign-in with
`traecli login status` in the provider's TRAE state. CLI entitlement comes from
TRAE or the user's organization.
Do not install, log in, create credentials or invoke a model merely to check
package availability.

1. Open a session in the host-selected project. Use `new`, or provide the
   explicit native session ID for `load`, `resume` or `fork`. Poll status until
   ready. If status reports native code `-32000` and `Authentication required`,
   relay the error and direct the user to sign in and check CLI entitlement.
   Open another session after the user has signed in.
2. Start the requested prompt and retain both the adapter session handle and
   turn ID. Only one turn runs per session. Use result and cursor-based events
   to observe it; missed events are explicit, not a complete transcript.
3. Inspect pending permissions. Describe the requested action to the user and
   honor the host's approval flow before selecting an offered one-time option.
   Omit the option to cancel. Never select or emulate a persistent grant, infer
   approval from a timeout, or treat native sandbox settings as host authority.
4. Cancel a turn when requested, then inspect its outcome. `completed` means
   settled; check the native stop reason, error and cleanup fields.
5. Close the session and verify cleanup before releasing retained handles.
   Release discards adapter results, not the saved native conversation. Preserve
   the native session ID if the user will resume it later.

A failed or uncertain operation is never automatically replayed. Active or
cleanup-uncertain handles must remain owned. Fixtures and an unauthenticated
handshake do not establish authenticated model behavior.
