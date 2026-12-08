"""Read-only reconciliation after a guarded image upload and PATCH attempt."""
from migration.common.runtime import require
from migration.common.storage import Directus, sha
from migration.common.recovered_image_apply import verify_asset

# These are the actual mutable audit fields of the article collection.
AUDIT={"updated_at","user_updated"}

def compare_article(before,current,patch):
    expected=patch["expected_text"]
    old,new=patch["old_url"],patch["new_url"]
    body=before["text"]
    require(body.count(old)==1 and body.replace(old,new,1)==expected and sha(body.encode())==patch["before_body_sha256"] and sha(expected.encode())==patch["after_body_sha256"],"invalid_patch_intent")
    changed=sorted(k for k in set(before)|set(current) if k not in before or k not in current or before[k]!=current[k])
    audit=sorted(k for k in changed if k in AUDIT and k in before and k in current)
    unexpected=sorted(set(changed)-set(audit)-{"text"})
    actual=current.get("text")
    return {"changed_fields":changed,"audit_changes":{k:{"before":before[k],"after":current[k]} for k in audit},"unexpected_fields":unexpected,"text_matches_intent":actual==expected,"text_matches_before":actual==body,"current_body_sha256":sha(actual.encode()) if isinstance(actual,str) else None,"keys_equal":set(before)==set(current),"expected_new_url_count":expected.count(new),"current_new_url_count":actual.count(new) if isinstance(actual,str) else 0,"current_old_url_count":actual.count(old) if isinstance(actual,str) else 0}

def reconcile(ctx,spec,report):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","failed_apply"},"invalid_reconciliation_spec")
    stage=ctx.state["stages"]["0140"]
    evidence=stage["apply_failure"]
    require(stage["status"]=="apply_reconciliation_required" and spec["failed_apply"]=={"path":evidence["path"],"sha":evidence["sha"]},"reconciliation_state_mismatch")
    failure,_=ctx.private.read(evidence["path"],evidence["sha"])
    require(failure["status"]=="failed" and failure["error"]=="article_readback_mismatch_reconcile" and failure["files_uploaded"]==1 and failure["patch_attempted"] is True and failure["directus_write"] is True,"unexpected_failure_scope")
    guard,_=ctx.private.read(evidence["guard"]["path"],evidence["guard"]["sha"])
    upload,_=ctx.private.read(evidence["upload_verified"]["path"],evidence["upload_verified"]["sha"])
    patch,_=ctx.private.read(evidence["patch_intent"]["path"],evidence["patch_intent"]["sha"])
    preview,_=ctx.private.read(failure["preview"]["path"],failure["preview"]["sha"])
    row=preview["results"][0]
    item=row["binaries"]["derivative"]
    uid=upload["id"]
    require(uid==failure["uploaded_id"]==patch["id"]==evidence["uploaded_id"] and guard["article_id"]==patch["article_id"]==row["article_id"] and guard["preview"]==failure["preview"] and guard["body_sha256"]==patch["before_body_sha256"]==row["body_sha256"] and guard["old_url"]==patch["old_url"] and guard["expected_sha256"]==upload["sha256"]==item["expected_sha256"] and upload["public_verified"] is True,"journal_binding_mismatch")
    api=Directus(ctx.url,ctx.token)
    require(patch["new_url"]==api.base+"/assets/"+uid,"unexpected_asset_url")
    file=verify_asset(api,uid,item,guard["filename"])
    require(file==upload["file"],"uploaded_metadata_drift")
    current=api.get("/items/article/"+str(patch["article_id"]),{"fields":"*"})
    diff=compare_article(guard["before"],current,patch)
    ok=diff["text_matches_intent"] and diff["keys_equal"] and not diff["unexpected_fields"] and diff["current_new_url_count"]==diff["expected_new_url_count"]==1 and diff["current_old_url_count"]==0
    result={"state":"verified" if ok else "manual_review_required","article_id":patch["article_id"],"id":uid,"old_url":patch["old_url"],"new_url":patch["new_url"],"file":file,"sha256":item["expected_sha256"],"public_verified":True,"diff":diff,"other_fields_unchanged":not diff["unexpected_fields"] and diff["keys_equal"],"bytes_before_original":row["binaries"]["original"]["bytes"],"bytes_after":item["bytes"]}
    ctx.private.write(ctx.root+"/journals/reconciled.json",result)
    report.update(results=[result],failed_apply=spec["failed_apply"],counts={"verified":int(ok),"unresolved":6},prior_files_uploaded=1,prior_articles_modified=int(diff["text_matches_intent"]),files_uploaded=0,articles_modified=0,file_records_deleted=0,scope_limitations=["Read-only verification of previous mutations; no retry, guard remains."])
    print("0140 reconciliation: "+result["state"],flush=True)
    return ok
