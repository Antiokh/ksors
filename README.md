# KSORS migration toolkit

Python tools for backing up Directus content and planning recovery of the former WordPress site.

The repository is public. Never commit API tokens, database exports, private media, or migration results. Store those locally under `data/`.

## Setup (PowerShell)

```powershell
git clone https://github.com/Antiokh/ksors.git
cd ksors
py -m pip install -r requirements.txt
$env:DIRECTUS_URL = 'https://your-cms-host'
$env:DIRECTUS_TOKEN = Read-Host 'Directus API token'
py sync.py export
```

Use the API base URL without `/admin`. The initial release is read-only: it does not modify the production CMS.

## Commands

- `py sync.py export --out data/current` — schema, content collections, junction tables and file metadata; optional `--media` downloads original assets. Use a dedicated read-only token with access to the needed collections (schema snapshot requires admin access; alternatively supply `--schema` with an existing snapshot). Export is an API-level copy, not a transactional PostgreSQL backup.
- `py sync.py plan --wxr data/wordpress.xml --snapshot data/current --out data/plan` — compare an original WordPress XML export against Directus, flag ambiguous/missing articles, propose aliases and redirects for matched articles. No writes to CMS. WordPress attachments are not imported yet.

The plan preserves current numeric aliases until the frontend can serve real 301 redirects. The redirect CSV is a proposal, not deployed routing. Review all matches before any import or update.

Reference: https://directus.com/docs/api/items and https://directus.com/docs/api/schema.
