# Ordered migration pipeline

The checked-in `pipeline.json` is the ordered registry of permanent stage IDs, dependencies, proof types, concrete entrypoints and permitted modes. Unimplemented stages have a null entrypoint and cannot run. The private repository holds `MIGRATION_INDEX.json` (historical index), `migration/state.json` (SHA-bound completion proofs), requests, reports and journals. HANDOFF.md remains the semantic checkpoint.

## Current activation

Stage 0100 is already completed by the previous executor. Its numbered entrypoint supports only **verify**; historical storage preview/apply implementation is preserved byte-for-byte in `common/storage.py` (legacy import shim in `automation/storage_job.py`). Old public request pointers are rejected, including the previously completed apply. No production write mode is enabled by this release. Future stages must implement and test their own preview/apply/verify modes and proof validation before being registered; do not use a generic arbitrary command or replay the archived code. Stage 0110 supports **preview** only: review exact remaining prepared files, distinguish actual references from name/title collisions, verify backups/live bytes and image quality flags; no deletion or replacement. Stage 0120 supports **preview** only: private PDF original and candidate bytes, exact text/link/144-dpi rendering checks, protected complex PDF exclusion, and live verification of historical video conversions. Requires PyMuPDF and ffprobe.

## Historical stages (0010–0090)

The exact original Python scripts are organized in private `migration/steps/<id>_<name>/`; historical artifacts in `migration/runs/<id>/<id>-historical/legacy-import-20261208/`. Original paths are retained as compatibility evidence. Private `migration/archive_manifest.json` pins the original Git object identities and aliases. The archive metadata is explicitly retrospective, not a new production run. Archived scripts are not executable through the current runner and require individual review/porting before any replay.

## Request and evidence layout

1. Create a private `migration/requests/<stage>/<task-id>.json` with stage, mode, state_sha and stage-specific parameters. Pin the exact blob SHA of `migration/state.json`.
2. Commit only a public pointer to `automation/request.json`:
   ```json
   {"id":"0100-verify-example","stage":"0100","mode":"verify","spec_sha":"<private request blob SHA>"}
   ```
3. Actions resolves the checked-in entrypoint, verifies request and dependency proof hashes, records an immutable run directory, executes the stage and writes its private report. Public stdout contains only phase and item counters.
4. Inspect `migration/runs/<stage>/<task-id>/<run-id>-<attempt>/metadata.json`, request.json, report.json and per-item journals. A queued job or start metadata is not completion. Update HANDOFF only with observed evidence. No auto-advance.

For local read-only execution from a clean, current public main checkout, using the same environment variables and private request pointer:
```sh
python automation/runner.py --local --request automation/request.json
```
The runner checks the local Git revision against public main. It uses the same stage implementation and persists a separate timestamped private run. Keep credentials outside Git. Old evidence paths under automation/ and ksors/ remain intact; historical scripts are not default runnable stages.

## Future writes and recovery

Before enabling an apply stage, implement immutable exact-preview approval, stage/state dependency gates, durable per-item write intents and verification, a no-replay guard across attempts, detailed private results and tested rollback/reconciliation. Mode defaults to preview but must be allowed by the stage. Never auto-retry an uncertain write. Preserve originals and all historical evidence. Do not modify active runner code while a production job is outstanding.

Stage 0120 retries use a fresh state-bound private request and run directory. The manifest declares ffprobe for stage 0120 preview. The production workflow validates the pointer and provisions only missing stage tools, with bounded fallback installation. The real MP4 fixture runs in a separate CI job. PDF guards remain conservative; reports record specific structural marker names and bounded object-number samples, not PDF object contents.

Stage 0130 initially reviews known 487-post document sources and live document records/assets. It explicitly cannot close the historical page/attachment scope without a local inventory. From a local checkout run `python migration/tools/export_wp_document_inventory.py --sql D:/ksors/BAZA/hesa1117_wp.sql --archive D:/ksors/well-known.zip --out D:/ksors/document-inventory-0130.json`. The output contains public document paths/references and SHA-256 hashes only, not SQL, private document names or file bytes. Do not publish the inventory in the public code repository.

0130 follow-up preview verifies the seven local originals from a pinned private commit, rechecks previous document hashes and public access, and reports historical explicit vs attachment-only links. It never uploads or publishes them.

Stage 0140 initial preview checks only current references and possible live filename matches for the seven historical unresolved paths. No replacement is inferred. Local ZIP inventory: `python migration/tools/inventory_missing_images.py --report <historical residual report JSON> --archive <original ZIP> --out <fresh inventory JSON>`. Inventory records candidate names, full decode, dimensions, SHA-256 and CRC, with explicit ambiguity; no extraction, upload or Directus writes. Review candidate content before any apply.

0140 recovered-image follow-up checks pinned original and derivative bytes and hashes, HEIC signature, WebP full decode and 1000px limit, exact current article body/reference, and existing exact live WebP matches. It does not repeat HEIC decoding or infer the encoder quality from the bitstream; no production writes.

Guarded 0140 apply is available only from trusted main Actions, never local. It requires separate explicit approval bound to the successful recovered-image preview and current private state. The fixed create-only private guard prevents automatic replay, even across request IDs; write intents and readback journals record upload and exact single-src patch. No file deletion, no other article fields are patched. Stop on any drift or uncertain write; reconcile live state before any recovery. Directus does not provide atomic compare-and-swap here, so keep article editing paused during apply. Enabling code alone does not authorize any apply pointer.

After an uncertain 0140 apply, run a fresh state-bound read-only reconciliation of exact guard, upload verification, patch intent and current article. Ignore only actual mutable audit fields updated_at/user_updated; report every changed field. Keep the one-shot guard, never repeat the upload or patch.

0150 preview reviews three historical article duplicate candidates, one same-title pair with distinct WP IDs, two route collisions, live title/alias groups, and the known exact DOCX group with schema-driven reference inventory. No inferred merges or deletions; not a whole-storage hash audit.

0150 supplement checks all five same-title groups from pinned initial preview, actual category/gallery junctions, visible-text changes excluding script/style/template and exact authenticated media hashes. No inferred visual equivalence and no write.

0150 duplicate merge policy: preserve canonical identity, inherit duplicate's legacy URLs and redirects; choose intentional editorial revisions rather than longest body. Verify route ownership and preservation before retiring duplicates. Guarded 0150 apply currently supports only exact approved document file rewire, with full document snapshot, three exact public/authenticated asset checks and before/after relation inventory, no retries or deletion.

External tools are explicitly declared per implemented stage and mode in tools_by_mode. Non-media production jobs skip system package installation. The dedicated CI media integration job uses preinstalled tools when available and a bounded apt fallback otherwise.

0150 batch merge preview validates the pinned five-pair plan, all live route owners, live schema and incoming relations, exact article and junction snapshots, preserved asset hashes/public availability, and HTTP redirect responses without following redirects. It never modifies Directus or deploys redirects. Missing routing is a blocker, not proof of completed migration.

Guarded 0150 batch canonical content apply requires the exact approved plan and successful live preview. It rechecks all ten articles, complete junctions, route ownership and all 73 authenticated/public assets before a fixed create-only batch guard. It patches only canonical text/leader_text/legacy_urls and adds approved junctions, with per-pair intents and verified readback. Duplicate articles, aliases, statuses and all files remain unchanged. No retirement until actual redirects are verified. No cross-pair transaction; on any uncertain write reconcile journals and never blindly replay.

0160 editorial inventory is read-only. It accepts the specific verified 0150 canonical-content proof with duplicate retirement explicitly deferred; protected and deferred duplicate records excluded. Current blank leads/announcements, category/cover gaps, draft status, and historical discrepancy flags are journaled in bounded batches. Historical body hashes are not fresh source-text comparisons. No editorial overwrite, publishing, or route changes.

0160 recognizes only exact null-parent category junctions matching the pinned pre-migration backup (411 among 872). It writes full diagnostics, excludes these from editorial category counts, and blocks unexpected invalid references. No junctions are modified or deleted.

0160 source-comparison preview binds the verified inventory, every prior journal, the source-evidence decision and the exact original WordPress Git blob at a pinned private commit. It compares live normalized visible text, titles/dates, source and current media evidence, and current category taxonomy; inventory drift blocks readiness. Directus media-only assets are checked for authenticated bytes and public byte identity where published; external embeds and original-image equivalence are not inferred. Private bounded journals supply source/current evidence for editorial drafting. The editorial policy is a short semantic summary, identical for leader_text and announce_text, never a mechanically extracted prefix. Existing nonblank values are preserved pending review. No summary is generated or applied by this runner; no production edits, deletion, publication or routing changes.

0160 summary-preview binds two pinned editorial plans to the verified source-comparison report and per-article journals. It reads exact live article snapshots, checks text/lead/announce hashes, metadata and actual category/gallery relations, and previews identical short summary values. The current 48-record batch has 41 summary-only patches and seven explicit body restorations: six displaced lead prefixes and one title continuation inserted after the existing heading. It verifies reconstructed visible character sequence against WordPress, preserves existing body HTML/media/link references, and journals full before/after snapshots privately. No Directus apply is enabled for 0160. Further edits require exact preview reconciliation and separately guarded write implementation.

0160 summary-apply is enabled only on trusted main Actions and requires an explicit state-bound exact-preview authorization, with unchanged full snapshots and category/gallery relations. A create-only guard per preview SHA precedes every mutation; per-article intents are durable before PATCH, verified snapshots are recorded after. No blind retry or auto-recovery. Only leader_text, announce_text and the seven previewed body restorations may change, with audit fields exempt from content equality. No approval is implied by enabling code.

Stage 0160 evidence is spooled locally (fsync per intent and verification), not committed per item. The only remote write before Directus mutations is the existing create-only replay guard. On normal or caught-error termination the complete evidence tree and report are published in one non-force private Git commit, with exact blob readback and bounded ref-conflict rebase. A hard runner loss may lose the local spool: the remote guard and pinned preview remain; reconcile live snapshots before any further write. Never publish private evidence as a public Actions artifact.
