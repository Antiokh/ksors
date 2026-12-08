# KSORS migration runner

This workflow uses GitHub-hosted Actions to perform **read-only** Directus requests and write results to the private `Antiokh/ksors-data` repository. No migration or deletion is performed by this version.

## Configuration

Repository Actions secrets: `DATA_ACCESS` (fine-grained PAT with Contents read/write only for ksors-data), `DIRECTUS_TOKEN` (prefer a narrowly scoped, revocable token). `DIRECTUS_URL` is a repository variable or secret, exactly `https://sunarodnici.rs/data` (optional trailing slash).

## Submit a request

1. In the private repository, commit `automation/requests/<unique-id>.json`, e.g.:

```json
{
  "queries": [
    {
      "path": "/items/article",
      "params": {
        "fields": "id,status,alias",
        "limit": 100,
        "sort": "id"
      }
    }
  ]
}
```

2. Obtain the Git **blob SHA** of that file (not the commit SHA). Update the public repository's `automation/request.json` on main with only the pointer:

```json
{"id":"example-unique-id","task":"read","spec_sha":"<40-character blob SHA>"}
```

3. Check the Actions run for that commit. Read the private result at `automation/results/<id>-<run_id>-<run_attempt>.json`. Verify its status and spec_sha before using the data. Query indexes match the order of queries in the request. Do not submit another task before checking the previous result. For connectivity testing alone, use `{"id":"unique-smoke-id","task":"smoke"}`.

## Boundaries

- Only main of Antiokh/ksors is allowed. The workflow also supports manual dispatch on main. Code checkout is pinned, credentials are not persisted, and public GITHUB_TOKEN permissions are read-only.
- The runner supports GET of the project's allowlisted content collections and file metadata, including a single numeric or UUID item. Explicit fields are mandatory; wildcard and common sensitive fields are rejected. Parameters: fields, filter (JSON object), sort, limit, offset, page, search, meta.
- Up to 10 queries per request, 200 records per query, 700,000 bytes per final report. Split large exports into separate tasks; select small sets of fields, use stable sorting and pagination. The result is not a transactional snapshot.
- No arbitrary shell/Python execution, no arbitrary URL, no Directus writes, no public artifacts with private data, no tokens or response data in public logs. A job may fail when private repository commits race another writer; inspect current state, then resubmit with a new ID if necessary.
- GitHub Actions concurrency is not a durable queue: pending runs can be replaced. Keep a single task outstanding. Avoid changing the runner while a task is outstanding because changes can also trigger the current pointer.
- Do not force push the data repository; pull/rebase if a concurrent report commit makes a local push non-fast-forward.
- A future write executor must use separately approved plans, optimistic drift checks, journals, explicit apply mode, and verification after every mutation. Coordinate with any parallel migration chat before enabling writes.
