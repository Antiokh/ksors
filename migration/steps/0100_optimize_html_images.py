"""0100: read-only reconciliation of completed HTML-image optimization.

The original guarded preview/apply implementation is retained in common/storage.py.
This completed stage deliberately exposes verify only: never replay its old apply.
"""
from migration.common.runtime import MigrationError, require
from migration.pipeline import verify_proof
from migration.common.storage import Directus, StorageError, UUID, HEX64, raw_check, recheck_refs, transformed

class ReadOnlyDirectus(Directus):
    def replace(self, *args, **kwargs):
        raise StorageError("write_disabled_in_verify")

def verify_item(private, api, historical, row):
    uid = row["id"]
    require(isinstance(uid, str) and UUID.fullmatch(uid) and HEX64.fullmatch(row["sha256"]), "invalid_historical_file")
    task_id = historical["task_id"]
    require(task_id == "storage-apply-25-20261208", "unexpected_historical_task")
    prefix = "automation/journals/" + task_id + "/" + uid
    intent, intent_sha = private.read(prefix + "/intent.json")
    verified, verified_sha = private.read(prefix + "/verified.json")
    require(intent.get("id") == uid and intent.get("state") in ("ready","write_intent") and intent.get("plan") == historical["plan"] and intent.get("preview_sha") == historical["preview_sha"] and all(intent.get(k) == row[k] for k in ("before","references","sha256","source_sha256","saved_bytes","after_bytes","new_name")), "historical_intent_mismatch")
    require(verified.get("state") == "verified" and verified.get("id") == uid and all(verified.get(k) == row[k] for k in ("after","sha256","saved_bytes")), "historical_verified_journal_mismatch")
    current = api.file(uid)
    require(current == row["after"] and current["id"] == uid and current["type"] == "image/webp" and int(current["filesize"]) == row["after_bytes"], "live_metadata_drift")
    raw_check(api.asset(uid), row["sha256"], row["after_bytes"], "image/webp")
    public = raw_check(api.asset(uid, public=True), row["sha256"], row["after_bytes"], "image/webp", allow_private=True)
    require(public == row["public_status"] or {public, row["public_status"]} <= {403,404}, "live_public_access_drift")
    recheck_refs(api, row["references"])
    for ref in row["references"]:
        if ref["kind"] == "image_src":
            transformed(api, uid, ref, compare_suffix=True)
    return {"id":uid,"state":"verified","before":row["before"],"after":current,"saved_bytes":row["saved_bytes"],"sha256":row["sha256"],"references":row["references"],"public_status":public,"intent_sha":intent_sha,"verified_sha":verified_sha,"checks":{"journal":"ok","metadata":"ok","authenticated_asset":"ok","public_access":"ok","references":"ok","transformed_assets":"ok"}}

def run(ctx, spec, report):
    require(ctx.mode == "verify" and set(spec) == {"stage","mode","state_sha","proof"}, "invalid_verify_spec")
    entry = ctx.state["stages"].get("0100", {})
    require(entry.get("status") == "verified" and spec["proof"] == entry.get("proof"), "stage_proof_mismatch")
    historical = verify_proof(ctx.private, spec["proof"])
    report["proof"] = spec["proof"]
    report["plan"] = historical["plan"]
    report["historical_preview_sha"] = historical["preview_sha"]
    api = ReadOnlyDirectus(ctx.url, ctx.token)
    rows = historical["results"]
    report["results"] = results = []
    for i, row in enumerate(rows, 1):
        try:
            result = verify_item(ctx.private, api, historical, row)
        except (MigrationError, StorageError) as exc:
            result = {"id":row["id"],"state":"review","reason":str(exc),"before":row.get("before"),"expected_after":row.get("after")}
        results.append(result)
        ctx.private.write(ctx.root + "/journals/" + row["id"] + "/verify.json", result)
        print(f"0100 verify {i}/{len(rows)}: {result['state']}", flush=True)
    count = sum(r["state"] == "verified" for r in results)
    report["counts"] = {"verified":count,"review":len(rows)-count}
    report["verified_historical_savings_bytes"] = sum(r.get("saved_bytes",0) for r in results if r["state"] == "verified")
    report["new_savings_bytes"] = 0
    return count == len(rows)
