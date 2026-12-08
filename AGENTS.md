# KSORS agent protocol

The live migration checkpoint is in the private companion repository Antiokh/ksors-data, file HANDOFF.md. Read it and its AGENTS.md at the start of every migration session. If private access is missing, obtain authorized access before production work; do not guess the checkpoint.

Check the latest request pointer, Actions runs, private reports and journals before proceeding. After each material step, update and verify the private HANDOFF with actual results, evidence, blockers, outstanding work and exact next action. Never infer completion from submission. Do not blindly retry uncertain mutations.

Keep this public repository limited to reusable code and nonsensitive documentation. No private reports, media, credentials or private task contents. Follow the private checkpoint's approval boundaries; do not submit production writes merely because the runner supports them.

## Execution reporting
Produce detailed local-terminal-equivalent execution reports for Anton, using private results and journals as the authoritative source. Record per-item checks, outcomes, before/after sizes and formats, reasons for skips/errors, totals, and verification. Public Actions logs must remain sanitized: only safe phase/progress counters and aggregate statistics; put item-level details in the private repository. Do not modify the runner while a production operation is outstanding. See the private AGENTS.md for the full reporting protocol.
