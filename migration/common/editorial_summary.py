"""0160 exact editorial patch preview; no Directus mutation."""
import collections
import html
import re
from urllib.parse import urlsplit
import unicodedata
from migration.common.runtime import require
from migration.common.storage import Directus, sha
from migration.common.duplicate_supplement import Content
from migration.common.editorial_source import prose, Media, write_batches, youtube_id
from migration.common.editorial_shortcode import KIND as SHORTCODE_KIND, load_history, check as check_shortcode
from migration.pipeline import verify_proof

MERGED_KIND = "verified_merged_canonical"

def load_merge_history(ctx,plan):
    if not any(x.get("source_review")==MERGED_KIND for x in plan["rows"]):
        return None
    pin=ctx.state["stages"]["0150"]["proof"]
    require(plan.get("merge_proof")==pin,"summary_merge_proof_binding")
    proof=verify_proof(ctx.private,pin)
    return {r["ids"][0]:r for r in proof["results"]}


def letters(value):
    return "".join(c for c in unicodedata.normalize("NFKC",value or "").lower() if c.isalnum())

def digest(value):
    return sha((value or "").encode())

def body_patch(live, source, operation):
    old=live.get("text") or ""
    lead=live.get("leader_text") or ""
    a=letters(source)
    b=letters(prose(old))
    l=letters(prose(lead))
    if operation=="summary_only":
        require(a==b,"summary_body_not_source_equivalent")
        require(not l or l in b,"existing_lead_not_in_body")
        return old
    require(bool(l) and l not in b and "<" not in lead and ">" not in lead,"unsafe_moved_lead")
    fragment="<p>"+html.escape(lead,quote=False)+"</p>\n"
    if operation=="restore_lead_prefix":
        require(l+b==a,"moved_prefix_not_source_equivalent")
        new=fragment+old
    elif operation=="restore_lead_after_heading":
        require(live["id"]==741,"unexpected_heading_restoration")
        marker='<p style="text-align: center;"><strong>ПОЛОЖЕНИЕ</strong></p>'
        require(old.startswith(marker) and old.count(marker)==1,"heading_anchor_drift")
        new=marker+"\n"+fragment+old[len(marker):]
    else:
        require(False,"unknown_body_operation")
    require(letters(prose(new))==a,"restored_body_not_source_equivalent")
    require(Content(old).media==Content(new).media and Content(old).links==Content(new).links and Media(old).items==Media(new).items,"restoration_media_or_links_changed")
    return new

def check_live(live, expected, category_ids):
    for k in ("id","status","title","alias","date","updated_at"):
        require(live.get(k)==expected[k],"summary_snapshot_drift")
    for field,key in (("text","body_sha256"),("leader_text","leader_sha256"),("announce_text","announce_sha256")):
        require(digest(live.get(field))==expected[key],"summary_field_hash_drift")
    require(category_ids==expected["category_ids"],"summary_category_drift")

def build_patch(live, item, evidence):
    require(item["id"]==evidence["id"] and item["wp_id"]==evidence["wp_id"] and item["expected"]==evidence["inventory"],"summary_evidence_mismatch")
    require(live.get("leader_text")==evidence["current_lead"] and live.get("announce_text")==evidence["current_announce"] and prose(live.get("text"))==evidence["comparison"]["current_visible"],"summary_live_evidence_mismatch")
    summary=item["summary"]
    require(isinstance(summary,str) and summary==summary.strip() and 30<=len(summary)<=500 and "<" not in summary and ">" not in summary and "\n" not in summary and item["patch"]=={"leader_text":summary,"announce_text":summary},"invalid_shared_summary")
    operation=item.get("body_operation","summary_only")
    if "body_operation" not in item:
        require(evidence["summary_state"]=="draft_shared_summary","original_batch_nonblank")
    else:
        require(evidence["summary_state"]!="draft_shared_summary","correction_expected_existing_summary")
    new=body_patch(live,evidence["comparison"]["source_visible"],operation)
    patch=dict(item["patch"])
    if new!=(live.get("text") or ""): patch["text"]=new
    require(any(live.get(k)!=v for k,v in patch.items()),"empty_summary_patch")
    return patch,operation

def reviewed_patch(live,item,evidence,history=None,merge_history=None):
    require(item["review"]=="reviewed_ready_for_preview" and "body_operation" not in item,"reviewed_summary_scope")
    require(item["id"]==evidence["id"] and item["wp_id"]==evidence["wp_id"] and item["expected"]==evidence["inventory"],"summary_evidence_mismatch")
    require(evidence["summary_state"]=="draft_shared_summary" and not prose(live.get("leader_text")) and not prose(live.get("announce_text")),"reviewed_summary_nonblank")
    c=evidence["comparison"]
    require(live.get("leader_text")==evidence["current_lead"] and live.get("announce_text")==evidence["current_announce"] and prose(live.get("text"))==c["current_visible"],"summary_live_evidence_mismatch")
    media=Media(live.get("text")).items
    require(media==c["current_media"],"reviewed_media_drift")
    kind=item["source_review"]
    if kind=="alphanumeric_equivalent":
        require(letters(c["source_visible"])==letters(c["current_visible"]),"reviewed_prose_drift")
    elif kind==SHORTCODE_KIND:
        check_shortcode(item,evidence,media,history,letters)
    elif kind==MERGED_KIND:
        require(c["classification"]=="merged_content_preserve" and merge_history is not None and item["id"] in merge_history,"summary_merge_evidence_missing")
        merged=merge_history[item["id"]]
        require(merged["state"]=="canonical_content_verified" and merged["ids"][0]==item["id"] and merged["ids"]==item.get("merged_ids") and merged["canonical_after"]==live,"summary_merge_snapshot_drift")
    elif kind=="youtube_embed_equivalent":
        urls=re.findall(r"https?://[^\s<>]+",c["source_visible"])
        ids={youtube_id(x) for x in urls if youtube_id(x)}
        frame_ids={youtube_id(m["url"]) for m in media if m["tag"]=="iframe" and youtube_id(m["url"])}
        require(bool(ids) and ids==frame_ids==set(c["source_youtube_ids"])==set(c["current_youtube_ids"]),"reviewed_video_drift")
        stripped=re.sub(r"https?://[^\s<>]+",lambda m:"" if youtube_id(m.group()) else m.group(),c["source_visible"])
        require(letters(stripped)==letters(c["current_visible"]),"reviewed_video_prose_drift")
    elif kind=="external_embed_preserve":
        src=urlsplit(c["source_visible"])
        require(src.scheme in ("http","https") and bool(src.hostname) and not any(ch.isspace() for ch in c["source_visible"]),"reviewed_external_source_invalid")
        require(letters(c["current_visible"])==letters(prose(live["title"])) and any(m["tag"]=="iframe" and urlsplit(m["url"]).scheme==src.scheme and urlsplit(m["url"]).netloc==src.netloc and urlsplit(m["url"]).path.rstrip("/")==src.path.rstrip("/")+"/embed" for m in media),"reviewed_external_embed_drift")
    else:
        require(False,"unknown_source_review")
    summary=item["summary"]
    require(isinstance(summary,str) and summary==summary.strip() and 30<=len(summary)<=500 and "<" not in summary and ">" not in summary and "\n" not in summary and item["patch"]=={"leader_text":summary,"announce_text":summary},"invalid_shared_summary")
    return dict(item["patch"]),"summary_only"

def run(ctx,spec,report):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","operation","source_comparison","plans"} and spec["operation"]=="summary_preview","invalid_summary_preview_spec")
    state=ctx.state["stages"]["0160"]
    reviewed=state["status"]=="summary_reviewed_batch_pending"
    require(reviewed or state["status"]=="source_comparison_verified","invalid_summary_state")
    pin={k:state["source_comparison"][k] for k in ("path","sha")}
    require(spec["source_comparison"]==pin,"summary_report_binding")
    proof,_=ctx.private.read(pin["path"],pin["sha"])
    require(proof["status"]=="ok" and proof["directus_write"] is False and proof["editorial_scope_count"]==485 and proof["inventory_drift_count"]==0,"summary_source_report_invalid")
    batch=state["summary_drafts"].get("active_reviewed_batch") if reviewed else None
    plan_pins=[{k:p[k] for k in ("path","sha")} for p in (batch["plans"] if reviewed else state["summary_drafts"]["batches"])]
    require(spec["plans"]==plan_pins and (bool(plan_pins) if reviewed else len(plan_pins)==2),"summary_plan_binding")
    journal_pins={p["path"]:p["sha"] for p in state["source_comparison"]["journals"]}
    cache={}
    items=[]
    histories={}
    merge_histories={}
    for pp in plan_pins:
        plan,_=ctx.private.read(pp["path"],pp["sha"])
        require(plan["stage"]=="0160" and plan["status"]==("partial_editorial_review" if reviewed else "editorial_draft_pending_review") and plan["directus_write"] is False and plan["source_report"]==pin and (bool(plan["rows"]) if reviewed else len(plan["rows"])==24),"summary_plan_invalid")
        histories[pp["sha"]]=load_history(ctx,plan)
        merge_histories[pp["sha"]]=load_merge_history(ctx,plan)
        for item in plan["rows"]:
            jp=item.get("source_journal",plan.get("source_journal"))
            require(jp["path"] in journal_pins and journal_pins[jp["path"]]==jp["sha"],"summary_journal_binding")
            if jp["path"] not in cache:
                data,_=ctx.private.read(jp["path"],jp["sha"])
                cache[jp["path"]]={r["id"]:r for r in data["rows"]}
            require(item["id"] in cache[jp["path"]],"summary_missing_evidence")
            items.append((item,cache[jp["path"]][item["id"]],pp,jp))
    ids={item["id"] for item,_,_,_ in items}
    require(len(items)==len(ids) and (1<=len(ids)<=100 and sorted(ids)==batch["ids"] if reviewed else len(ids)==48) and not ids.intersection(proof["protected_ids"]+proof["deferred_duplicate_ids"]),"summary_batch_scope")
    if reviewed:
        require(not ids.intersection(state["summary_drafts"]["applied_ids"]),"summary_already_applied")
    api=Directus(ctx.url,ctx.token)
    cats=api.many("/items/article_article_category","id,article_id,article_category_id,sort")
    gallery=api.many("/items/article_files","id,article_id,directus_files_id")
    category_map=collections.defaultdict(list)
    gallery_map=collections.defaultdict(list)
    for row in cats:
        category_map[row["article_id"]].append(row)
    for row in gallery:
        gallery_map[row["article_id"]].append(row)
    results=[]
    for item,evidence,pp,jp in sorted(items,key=lambda pair:pair[0]["id"]):
        aid=item["id"]
        live=api.get("/items/article/"+str(aid),{"fields":"*"})
        cat=category_map[aid]; gal=gallery_map[aid]
        check_live(live,item["expected"],sorted({row["article_category_id"] for row in cat}))
        require(sorted(live["categories"])==sorted(row["id"] for row in cat) and sorted(live["gallery"])==sorted(row["id"] for row in gal) and sorted(gal,key=lambda x:x["id"])==sorted(evidence["current_gallery"],key=lambda x:x["id"]) and live["image"]==evidence["current_cover"],"summary_relation_or_cover_drift")
        patch,operation=reviewed_patch(live,item,evidence,histories[pp["sha"]],merge_histories[pp["sha"]]) if reviewed else build_patch(live,item,evidence)
        if item.get("source_review")==SHORTCODE_KIND:
            for uid in check_shortcode(item,evidence,Media(live.get("text")).items,histories[pp["sha"]],letters):
                file=api.file(uid)
                require(file["id"]==uid and (file.get("type") or "").startswith("image/") and int(file.get("filesize") or 0)>0,"shortcode_live_file_missing")
        results.append({"id":aid,"wp_id":item["wp_id"],"title":live["title"],"operation":operation,"plan":pp,"source_journal":jp,
                        "before":live,"patch":patch,"after_expected":dict(live,**patch),"category_relations":cat,"gallery_relations":gal,
                        "changed_fields":sorted(k for k,v in patch.items() if live.get(k)!=v),
                        "before_body_bytes":len((live.get("text") or "").encode()),"after_body_bytes":len((patch.get("text",live.get("text")) or "").encode()),
                        "state":"exact_patch_preview"})
    counts=dict(collections.Counter(r["operation"] for r in results))
    require(counts==({"summary_only":len(ids)} if reviewed else {"summary_only":41,"restore_lead_prefix":6,"restore_lead_after_heading":1}),"summary_operation_counts")
    report.update(reviewed_batch=reviewed,source_comparison=pin,plans=plan_pins,scope_count=len(results),counts=counts,ready_ids=sorted(ids),
                  body_restoration_ids=[r["id"] for r in results if "text" in r["patch"]],
                  summary_only_ids=[r["id"] for r in results if "text" not in r["patch"]],
                  before_body_bytes=sum(r["before_body_bytes"] for r in results),after_body_bytes=sum(r["after_body_bytes"] for r in results),
                  journal_count=write_batches(ctx,results,"summary-preview"),articles_modified=0,files_uploaded=0,file_records_deleted=0,documents_modified=0,
                  scope_limitations=["Exact preview only; no write approval implied.","Alphanumeric comparison confirms recovered character sequence, not exact original WordPress HTML.","Existing title/status/alias/category/gallery/cover and current body HTML are preserved except the seven explicit text insertions."])
    print("0160 exact summary patches previewed: "+str(len(results)),flush=True)
    return True
