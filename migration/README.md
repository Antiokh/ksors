# Ordered migration pipeline

`pipeline.json` defines stable stage IDs, dependencies, and target entrypoints. It is currently a design registry, not an executable dispatch table; null entrypoints must never run. The private companion MIGRATION_INDEX.json maps historical scripts and evidence. HANDOFF.md and verified run journals remain authoritative for current progress.

## Execution contract (to implement after the outstanding production job is reconciled)

- One numbered stage, one concrete checked-in Python entrypoint. Reusable API, storage, logging and verification code belongs in common/; the runner is orchestration only.
- Resolve stage ID exclusively through a trusted, version-controlled allowlist. Never accept arbitrary paths, shell commands or imports from a request. Pin the code revision, request blob, input plan and preview hashes in the run record.
- Stage modes: preview (default, read-only), apply (explicit approval of an exact preview), verify (read-only reconciliation). Do not auto-advance or replay an apply after interruption. Resume only after checking durable intents, verified results and live state.
- Check dependencies against verified evidence; historical stages with exceptions require documented acceptance of the specific exceptions, not blanket success. External prerequisites must be independently confirmed. Do not run unimplemented stages.
- Private evidence layout for new stage-aware tasks: migration/runs/<stage-id>/<task-id>/<run-id>/ (request, metadata, report, per-item intent/verified journals). Keep existing automation/requests, automation/results, automation/journals and ksors/ paths unchanged until compatible readers and migration tests exist. Never move or delete original evidence just to tidy the tree.
- Every attempt records stage, mode, code SHA, input SHA, start/end, checks, item outcomes, before/after, errors and next safe action. Detailed private output; sanitized public progress counters only.
- Local and Actions execution should call the same entrypoint with the same validation. Dry-run and regression tests must precede any production switch. No secrets or private data in public repo.

## Transition

1. Reconcile active legacy storage apply (stage 0100).
2. Port the existing storage implementation to the numbered entrypoint without changing its semantics; add stage-aware dispatch, dependency checks, detailed logging and tests. Keep old paths/requests readable.
3. Verify a read-only stage-aware execution end to end; only then switch subsequent production jobs to the new contract.
4. Port old scripts individually after checking dependencies, input paths and whether they contain private constants. Do not publish raw archival scripts wholesale. Keep historical scripts as evidence, not default runnable stages.

Future scripts must be added to the registry before use. A target entrypoint in the registry is a planned path, not a claim the file exists.
