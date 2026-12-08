"""0110: audit remaining prepared files; never mutate Directus or delete files."""
import collections
import io
import json
import re
from PIL import Image
from migration.common.runtime import MigrationError, require
from migration.pipeline import verify_proof
from migration.common.storage import (
    Client, Directus, StorageError, UUID, HEX40, HEX64, ROOT,
    private_bytes, blob_sha, sha, inventory, picture, raw_check, probe, ready,
)

class ReadOnlyDirectus(Directus):
    def replace(self, *args, **kwargs):
        raise StorageError("write_disabled_in_preview")

def select_candidates(plan, batch, applied, expected_ids):
    require(isinstance(plan, list) and len({r["file"]["id"] for r in plan}) == len(plan), "invalid_plan_rows")
    prepared = [r for r in plan if r["state"] == "prepared"]
    used = [r["id"] for r in batch["files"]] + [r["id"] for r in applied["results"]]
    require(len(prepared) == 151 and len(used) == len(set(used)) == 100, "historical_count_mismatch")
    require(set(used) <= {r["file"]["id"] for r in prepared}, "completed_ids_not_in_plan")
    candidates = [r for r in prepared if r["file"]["id"] not in set(used)]
    ids = [r["file"]["id"] for r in candidates]
    require(isinstance(expected_ids, list) and ids == expected_ids and len(ids) == 51 and all(UUID.fullmatch(x) for x in ids), "selection_mismatch")
    require(all(r["references"] and all(x["collection"] == "directus_files_metadata" and x["filename_reference"] for x in r["references"]) for r in candidates), "unexpected_historical_reference_kind")
    return candidates

def backup_paths(row):
    uid = row["file"]["id"]
    original, converted = row["source_sha256"], row["sha256"]
    require(UUID.fullmatch(uid) and HEX64.fullmatch(original) and HEX64.fullmatch(converted), "invalid_backup_hash")
    typ = row["file"]["type"]
    require(typ in ("image/jpeg","image/png") and row["new_type"] == "image/webp", "unsupported_format")
    source = row["original"].replace("\\","/")
    dest = row["optimized"].replace("\\","/")
    allowed = (".jpg",".jpeg") if typ == "image/jpeg" else (".png",)
    require(source in {f"originals/{uid}-{original}{ext}" for ext in allowed} and dest == f"optimized/{converted}.webp", "unexpected_backup_path")
    return ROOT + source, ROOT + dest

def classify(row, refs, blockers):
    label = (row["file"].get("filename_download","") + " " + (row["file"].get("title") or "")).casefold()
    if re.search(r"logo|логотип|favicon|герб|emblem", label):
        return "protected_review", "possible_brand_asset"
    if blockers:
        return "blocked_reference", "unclassified_live_reference"
    if not refs:
        return "retention_review", "no_confirmed_reference_in_scanned_scope"
    if row["file"]["type"] != "image/jpeg":
        return "referenced_review", "png_requires_separate_quality_review"
    return "referenced_jpeg", "eligible_for_guarded_preview_checks"

def metadata_peers(file, files):
    names = {str(file.get(k) or "").casefold() for k in ("filename_download","title")} - {""}
    peers = []
    for other in files.values():
        if other["id"] == file["id"]:
            continue
        fields = [k for k in ("filename_download","title") if str(other.get(k) or "").casefold() in names]
        if fields:
            peers.append({"id":other["id"],"fields":fields,"filename_download":other.get("filename_download"),"title":other.get("title")})
    return sorted(peers,key=lambda x:x["id"])

def png_review(original, optimized):
    with Image.open(io.BytesIO(original)) as a, Image.open(io.BytesIO(optimized)) as b:
        x, y = a.convert("RGBA"), b.convert("RGBA")
        same_size = x.size == y.size
        return {"dimensions_preserved":same_size,"original_has_transparency":x.getchannel("A").getextrema()[0]<255,
                "optimized_has_transparency":y.getchannel("A").getextrema()[0]<255,
                "alpha_exact":same_size and x.getchannel("A").tobytes()==y.getchannel("A").tobytes(),
                "rgba_exact":same_size and x.tobytes()==y.tobytes()}

def inspect_item(api, gh, commit, row, files, refs, blockers, names, hash_groups, probe_ok):
    uid = row["file"]["id"]
    current = files.get(uid)
    result = {"id":uid,"state":"verification_error","before":row["file"],"current":current,
              "planned_after":{"type":row["new_type"],"bytes":row["after_bytes"],"dimensions":row["after_dimensions"],"sha256":row["sha256"]},
              "potential_savings_bytes":row["before_bytes"]-row["after_bytes"],"historical_references":row["references"],
              "references":refs,"blockers":blockers,"metadata_name_peers":metadata_peers(row["file"],files),
              "identical_source_ids_in_prepared_plan":hash_groups[row["source_sha256"]],
              "checks":{}}
    try:
        require(current is not None and all(current.get(k)==v for k,v in row["file"].items()) and api.file(uid)==current, "live_metadata_drift")
        result["checks"]["metadata"]="ok"
        original_path, optimized_path = backup_paths(row)
        original = private_bytes(gh, commit, original_path)
        optimized = private_bytes(gh, commit, optimized_path)
        require(len(original)==row["before_bytes"] and sha(original)==row["source_sha256"], "original_backup_mismatch")
        require(len(optimized)==row["after_bytes"] and sha(optimized)==row["sha256"] and len(optimized)<len(original), "optimized_backup_mismatch")
        result["checks"]["backups"]="ok"
        require(picture(original)[0]==row["before_dimensions"], "original_dimensions_mismatch")
        picture(optimized,row["after_dimensions"])
        result["checks"]["image_decode"]="ok"
        raw_check(api.asset(uid),row["source_sha256"],len(original),row["file"]["type"])
        result["checks"]["authenticated_asset"]="ok"
        result["public_status"]=raw_check(api.asset(uid,public=True),row["source_sha256"],len(original),row["file"]["type"],allow_private=True)
        result["checks"]["public_asset"]="ok" if result["public_status"]==200 else "not_public"
        result["source_sha256"]=row["source_sha256"]
        result["original_path"],result["optimized_path"]=original_path,optimized_path
        if row["file"]["type"]=="image/png":
            result["png_review"]=png_review(original,optimized)
        state, reason = classify(row, refs, blockers)
        if state=="referenced_jpeg":
            try:
                candidate,_=ready(api,gh,commit,row,current,refs,blockers,names,probe_ok)
                result["candidate"]=candidate
                state,reason="ready","guarded_jpeg_preview_passed"
            except StorageError as exc:
                state,reason="referenced_review",str(exc)
        result["state"],result["reason"]=state,reason
    except (MigrationError,StorageError) as exc:
        result["reason"]=str(exc)
    except (OSError,ValueError,TypeError,KeyError):
        result["reason"]="invalid_image_or_plan_data"
    return result

def run(ctx,spec,report):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","plan","expected_count","ids"} and spec["expected_count"]==51, "invalid_review_spec")
    plan_spec=spec["plan"]
    require(isinstance(plan_spec,dict) and set(plan_spec)=={"plan_commit","plan_path","plan_blob","probe_id"}, "invalid_plan_spec")
    require(plan_spec["plan_path"]=="ksors/storage-cleanup/plan-20261208T122959982472Z.json" and HEX40.fullmatch(plan_spec["plan_commit"]) and HEX40.fullmatch(plan_spec["plan_blob"]) and UUID.fullmatch(plan_spec["probe_id"]), "unexpected_plan_identity")
    state=ctx.state["stages"]
    require(state["0090"]["status"]=="verified" and state["0100"]["status"]=="verified", "prior_stage_not_verified")
    batch=verify_proof(ctx.private,state["0090"]["proof"])
    applied=verify_proof(ctx.private,state["0100"]["proof"])
    latest=state["0100"]["last_verification"]
    require(latest["verified_count"]==25 and latest["review_count"]==0 and latest["directus_write"] is False, "previous_live_verification_missing")
    last,_=ctx.private.read(latest["path"],latest["sha"])
    require(last["stage"]=="0100" and last["mode"]=="verify" and last["status"]=="ok" and last["directus_write"] is False and last["counts"]=={"verified":25,"review":0} and len(last["results"])==25 and all(r["state"]=="verified" for r in last["results"]), "previous_live_verification_failed")
    gh=Client(ctx.private.token,pace=0.04)
    raw=private_bytes(gh,plan_spec["plan_commit"],plan_spec["plan_path"])
    require(blob_sha(raw)==plan_spec["plan_blob"],"plan_blob_mismatch")
    plan=json.loads(raw)
    selected=select_candidates(plan,batch,applied,spec["ids"])
    report["plan"]=plan_spec
    report["previous_live_verification"]=latest
    report["scope_limitations"]=["custom_collections_all_statuses_and_selected_system_collections", "filename_matches_and_legacy_paths_do_not_prove_identity","external_links_frontend_code_revision_history_storage_only_objects_not_fully_scanned","no_deletion_or_replacement_authorized"]
    report["historical_potential_savings_bytes"]=sum(r["before_bytes"]-r["after_bytes"] for r in selected)
    api=ReadOnlyDirectus(ctx.url,ctx.token)
    print("0110: scanning live references",flush=True)
    files,refs,blockers,counts=inventory(api,selected)
    report["collections_scanned"]=counts
    report["file_records_scanned"]=len(files)
    names=collections.defaultdict(set)
    for f in files.values():
        names[f["filename_download"]].add(f["id"])
    hash_groups=collections.defaultdict(list)
    for r in plan:
        if r["state"]=="prepared":
            hash_groups[r["source_sha256"]].append(r["file"]["id"])
    probe_row=next(r for r in plan if r["file"]["id"]==plan_spec["probe_id"])
    try:
        probe(api,probe_row)
        probe_ok=True
    except StorageError as exc:
        report["suffix_probe_error"]=str(exc)
        probe_ok=False
    report["suffix_probe"]=probe_ok
    report["results"]=results=[]
    for n,row in enumerate(selected,1):
        uid=row["file"]["id"]
        result=inspect_item(api,gh,plan_spec["plan_commit"],row,files,refs.get(uid,[]),blockers.get(uid,[]),names,hash_groups,probe_ok)
        results.append(result)
        ctx.private.write(ctx.root+"/journals/"+uid+"/review.json",result)
        print(f"0110 preview {n}/{len(selected)}: {result['state']}",flush=True)
    report["counts"]=dict(collections.Counter(r["state"] for r in results))
    report["potential_savings_by_state"]={s:sum(r["potential_savings_bytes"] for r in results if r["state"]==s) for s in report["counts"]}
    report["ready_ids"]=[r["id"] for r in results if r["state"]=="ready"]
    report["new_savings_bytes"]=0
    report["file_records_deleted"]=0
    report["articles_modified"]=0
    return not report["counts"].get("verification_error")
