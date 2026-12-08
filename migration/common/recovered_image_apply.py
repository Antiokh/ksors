"""One-shot recovered-image apply. Never repeat a POST/PATCH after an intent."""
import hashlib
import requests
from pathlib import PurePosixPath
from migration.common.runtime import require, MigrationError, HEX40
from migration.common.storage import Directus, Client, FIELDS, UUID, HEX64, private_bytes, blob_sha, sha

OPERATION="upload_one_webp_and_replace_one_img_src"
AUDIT_FIELDS={"date_updated","updated_at","user_updated"}

def stable_fields(article):
    return {k:v for k,v in article.items() if k not in AUDIT_FIELDS and k!="text"}

def checked_body(article,row,Links):
    body=article.get("text")
    refs=row["current_references"]
    require(isinstance(body,str) and article.get("id")==row["article_id"] and article.get("status")==row["article_status"]=="published" and article.get("alias")==row["article_alias"] and sha(body.encode())==row["body_sha256"],"article_snapshot_drift")
    require(len(refs)==1 and refs[0]["tag"]=="img" and refs[0]["attribute"]=="src" and refs[0]["path"]==row["path"],"invalid_approved_reference")
    observed=[r for r in Links(body).refs if r["path"]==row["path"]]
    old=refs[0]["url"]
    require(observed==refs and body.count(old)==1,"reference_drift_or_ambiguous")
    return body,old

def verify_asset(api,uid,item,filename):
    require(isinstance(uid,str) and UUID.fullmatch(uid),"invalid_uploaded_uuid")
    file=api.file(uid)
    require(file.get("id")==uid and file.get("filename_download")==filename and file.get("type")=="image/webp" and str(file.get("filesize"))==str(item["bytes"]) and file.get("width")==item["width"] and file.get("height")==item["height"],"uploaded_file_metadata_mismatch")
    for public in (False,True):
        status,mime,raw=api.asset(uid,public=public)
        require(status==200 and mime=="image/webp" and len(raw)==item["bytes"] and sha(raw)==item["expected_sha256"],"uploaded_asset_readback_mismatch")
    return file

def single_request(call,operation,**kwargs):
    try:
        response=call(timeout=(30,180),allow_redirects=False,**kwargs)
    except requests.RequestException:
        raise MigrationError(operation+"_transport_uncertain_do_not_retry") from None
    require(200<=response.status_code<300,operation+"_http_"+str(response.status_code)+"_do_not_retry")
    return response

def apply_recovered(ctx,spec,report,Links,check_webp):
    require(ctx.mode=="apply" and set(spec)=={"stage","mode","state_sha","preview","approval"} and spec["stage"]=="0140" and spec["mode"]=="apply","invalid_apply_spec")
    pin=spec["preview"]
    state=ctx.state["stages"]["0140"]
    expected=state["recovered_verification"]
    require(state["status"]=="recovered_asset_verified" and pin=={"path":expected["path"],"sha":expected["sha"]} and spec["approval"]=={"operation":OPERATION,"preview_sha":pin["sha"]},"exact_preview_approval_required")
    preview,_=ctx.private.read(pin["path"],pin["sha"])
    require(preview["stage"]=="0140" and preview["mode"]=="preview" and preview["status"]=="ok" and preview["directus_write"] is False and preview["checks"]=={"request":"ok","dependencies":"ok","directus_auth":"ok","stage":"ok"} and preview["counts"]=={"recovered_asset_verified":1,"unresolved":6} and len(preview["results"])==1 and preview["source_commit"]==expected["source_commit"],"invalid_approved_preview")
    row=preview["results"][0]
    require(row["state"]=="recovered_asset_verified" and row["article_id"]==expected["article_id"] and row["body_sha256"]==expected["body_sha256"] and row["current_references"]==[expected["reference"]] and row["matching_live_assets"]==[],"preview_scope_mismatch")
    require(set(row["binaries"])=={"original","derivative"},"unexpected_binary_scope")
    gh=Client(ctx.private.token,pace=0.04)
    for key,item in row["binaries"].items():
        require(item["verified"] is True and HEX40.fullmatch(item["sha"]) and HEX64.fullmatch(item["expected_sha256"]),"invalid_binary_evidence")
        raw=private_bytes(gh,preview["source_commit"],item["path"])
        require(len(raw)==item["bytes"] and sha(raw)==item["expected_sha256"] and blob_sha(raw)==item["sha"],"binary_drift")
        if key=="original":
            require(item["format"]=="HEIC" and raw[4:12]==b"ftypheic","unexpected_original_format")
        else:
            require(item["format"]=="WEBP" and item["full_decode"] is True and item["width"]==item["height"]==1000,"unexpected_derivative_profile")
            check_webp(raw,item["width"],item["height"])
            webp=raw
    item=row["binaries"]["derivative"]
    filename="ksors-wp-"+item["expected_sha256"]+".webp"
    api=Directus(ctx.url,ctx.token)
    aid=row["article_id"]
    article_path="/items/article/"+str(aid)
    before=api.get(article_path,{"fields":"*"})
    body,old=checked_body(before,row,Links)
    files=api.many("/files",FIELDS)
    for f in files:
        require(f.get("filename_download")!=filename,"deterministic_filename_already_present_reconcile")
        if f.get("type")=="image/webp" and str(f.get("filesize"))==str(item["bytes"]):
            status,mime,data=api.asset(f["id"])
            require(not(status==200 and mime=="image/webp" and sha(data)==item["expected_sha256"]),"new_exact_live_match_repreview")
    # One fixed create-only lock per numbered stage. If any prior apply started,
    # even under a different request id, this write fails before any Directus mutation.
    ctx.private.read("migration/state.json",spec["state_sha"])
    guard="migration/guards/0140/recovered-image-apply.json"
    intent={"operation":OPERATION,"run_root":ctx.root,"preview":pin,"article_id":aid,"body_sha256":row["body_sha256"],"old_url":old,"filename":filename,"expected_sha256":item["expected_sha256"],"before":before}
    ctx.private.write(guard,intent)
    ctx.private.write(ctx.root+"/journals/upload-intent.json",intent)
    report.update(preview=pin,guard=guard,article_id=aid,file_records_deleted=0,files_uploaded=0,articles_modified=0,upload_attempted=False,patch_attempted=False,counts={"unresolved":6},scope_limitations=["Directus has no conditional compare-and-swap for article text in this runner; a narrow concurrent-edit race remains between final GET and PATCH. Do not edit the article manually during apply.","A failed or interrupted mutation is not automatically retried. Reconcile the fixed guard, journals and live state first."])
    require(api.get(article_path,{"fields":"*"})==before,"article_drift_before_upload")
    report["directus_write"]=True
    report["upload_attempted"]=True
    response=single_request(lambda **kw:api.auth.session.post(api.base+"/files",**kw),"upload",data={"title":PurePosixPath(row["path"]).stem,"filename_download":filename},files={"file":(filename,webp,"image/webp")})
    payload=response.json()["data"]
    if isinstance(payload,list):
        require(len(payload)==1,"unexpected_upload_response")
        payload=payload[0]
    uid=payload["id"]
    require(isinstance(uid,str) and UUID.fullmatch(uid),"invalid_upload_response")
    report["uploaded_id"]=uid
    ctx.private.write(ctx.root+"/journals/upload-response.json",{"id":uid,"filename":filename})
    file=verify_asset(api,uid,item,filename)
    report["files_uploaded"]=1
    ctx.private.write(ctx.root+"/journals/upload-verified.json",{"id":uid,"file":file,"sha256":item["expected_sha256"],"public_verified":True})
    current=api.get(article_path,{"fields":"*"})
    require(current==before,"article_drift_after_upload_reconcile")
    checked_body(current,row,Links)
    new_url=api.base+"/assets/"+uid
    updated=body.replace(old,new_url,1)
    require(updated!=body and updated.count(new_url)==1 and updated.replace(new_url,old,1)==body and [r for r in Links(updated).refs if r["path"]==row["path"]]==[],"unsafe_rewrite")
    patch_intent={"article_id":aid,"id":uid,"old_url":old,"new_url":new_url,"before_body_sha256":sha(body.encode()),"after_body_sha256":sha(updated.encode()),"expected_text":updated}
    ctx.private.write(ctx.root+"/journals/patch-intent.json",patch_intent)
    require(api.get(article_path,{"fields":"*"})==before,"article_drift_before_patch_reconcile")
    ctx.private.read("migration/state.json",spec["state_sha"])
    report["patch_attempted"]=True
    single_request(lambda **kw:api.auth.session.patch(api.base+article_path,**kw),"article_patch",json={"text":updated})
    after=api.get(article_path,{"fields":"*"})
    require(after.get("text")==updated and stable_fields(after)==stable_fields(before),"article_readback_mismatch_reconcile")
    verify_asset(api,uid,item,filename)
    result=dict(patch_intent,state="verified",file=file,public_verified=True,other_fields_unchanged=True,bytes_before_original=row["binaries"]["original"]["bytes"],bytes_after=item["bytes"],sha256=item["expected_sha256"])
    ctx.private.write(ctx.root+"/journals/verified.json",result)
    report.update(results=[{k:v for k,v in result.items() if k!="expected_text"}],counts={"verified":1,"unresolved":6},articles_modified=1)
    print("0140 single recovered image uploaded and exact reference verified.",flush=True)
    return True
