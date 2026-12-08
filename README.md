# KSORS migration toolkit

Python tools for backing up Directus content and planning recovery of the former WordPress site. The live migration follows the [numbered pipeline](migration/README.md); the private companion repository contains organized historical scripts, reports and evidence. The legacy standalone utilities below are not the production execution path.

The repository is public. Never commit API tokens, database exports, private media, or migration results. Store those locally under `data/`.

## Setup (PowerShell)

```powershell
git clone https://github.com/Antiokh/ksors.git
cd ksors
py -m pip install -r requirements.txt
$env:DIRECTUS_URL = 'https://sunarodnici.rs/data'
$env:DIRECTUS_TOKEN = Read-Host 'Directus API token' -MaskInput
py sync.py export
```

The expected API base is `https://sunarodnici.rs/data` (without `/admin`). Verify with `GET /server/ping`. `-MaskInput` requires PowerShell 7.2+. The initial release is read-only: it does not modify the production CMS.

## Commands

- `py sync.py export --out data/current` — schema, content collections, junction tables and file metadata; optional `--media` downloads original assets. Use a dedicated read-only token with access to the needed collections (schema snapshot requires admin access; alternatively supply `--schema` with an existing snapshot). Export is an API-level copy, not a transactional PostgreSQL backup.
- `py sync.py plan --wxr data/wordpress.xml --snapshot data/current --out data/plan` — compare an original WordPress XML export against Directus, flag ambiguous/missing articles, propose aliases and redirects for matched articles. No writes to CMS. WordPress attachments are not imported yet.

The plan preserves current numeric aliases until the frontend can serve real 301 redirects. The redirect CSV is a proposal, not deployed routing. Review all matches before any import or update.

## Media preparation (local only)

```powershell
py sync.py export --media --out data/current
py media.py --snapshot data/current --out data/optimized --quality 82 --max-side 1000
py -m unittest discover -s tests -v
```

The optimizer reads downloaded originals by UUID. JPEG photos are resized proportionally to a maximum of 1000 pixels on the longest side by default and encoded as WebP; PNGs are converted losslessly without resizing, preserving transparency. Animated images, existing WebP, SVG and documents remain unchanged. Derivatives are used only if smaller. Original bytes are never modified. The manifest records old UUIDs, filenames, SHA-256 hashes, candidate paths and errors. Identical derivatives share a file. The command does not upload anything. A later importer will use the manifest to upload only selected files and map references to new UUIDs. Use a fresh output directory for each run. Current-site asset access, reverse proxy routing, permissions and upload acceptance must be verified separately.

Reference: https://directus.com/docs/api/items and https://directus.com/docs/api/schema.

## Activity audit (read-only)

```powershell
py sync.py audit --users
```

Exports `/activity` with explicit fields (no IP addresses, user agents or revision payloads) and optionally `/users` with non-secret identity/role/status fields. Output is local under `data/audit`. `summary.json` includes counts per UTC month, user, collection and action, and the longest observed gaps. `monthly.csv` includes zero-activity months between the first and last retained event. Do not publish raw logs or user lists. Access depends on token permissions; retained Directus activity does not measure frontend development time or prove inactivity outside Directus.
