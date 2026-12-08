# Migration runner

The runner now resolves numbered stages from [migration/pipeline.json](../migration/pipeline.json). See [the execution contract](../migration/README.md) for request format, evidence layout and local usage.

Current release: read-only stage 0100 verification and stages 0110 and 0120 preview; old task pointers including storage_apply are rejected. Previous results and journals remain in the private repository. Secrets/variables: DATA_ACCESS (private Contents read/write), DIRECTUS_TOKEN, DIRECTUS_URL. No secret values or private item details in public logs.
