"""Guarded exact editorial apply. No automatic replay; one-shot per preview."""
import collections
from migration.common.runtime import require
from migration.common.storage import Directus
from migration.common.recovered_image_apply import single_request
from migration.common.duplicate_supplement import Content
from migration.common.editorial_source import Media
from migration.common.editorial_summary import body_patch, prose, reviewed_patch, load_merge_history
from migration.common.editorial_shortcode import load_history

OP="summary_apply"
AUDIT={"updated_at","user_updated"}
CAT="article_article_category"
GAL="article_files"
REL_FIELDS={CAT:"id,article_id,article_category_id,sort",GAL:"id,article_id,directus_files_id,sort"}
# article_files has no sort in the verified inventory schema.
REL_FIELDS[GAL]="id,article_id,directus_files_id"

def pin(value):
    return {k:value[k] for k in ("path","sha")}

def normalize(row):
    return dict(row,categories=sorted(row["categories"]),gallery=sorted(row["gallery"]))

def relation_rows(api):
    return {k:api.many("/items/"+k,v) for k,v in REL_FIELDS.items()}

def article(api,aid):
    return api.get("/items/article/"+str(aid),{"fields":"*"})

def verify_relations(rels,row):
    aid=row["id"]
    for coll,key in ((CAT,"category_relations"),(GAL,"gallery_relations")):
        require(sorted((r for r in rels[coll] if r["article_id"]==aid),key=lambda r:r["id"])==sorted(row[key],key=lambda r:r["id"]),"editorial_relation_drift")

def validate_row(row,plan,evidence,history=None,merge_history=None):
    aid=row["id"]
    require(row["state"]=="exact_patch_preview" and aid==plan["id"]==evidence["id"] and row["wp_id"]==plan["wp_id"]==evidence["wp_id"],"editorial_row_identity")
    before,patch=row["before"],row["patch"]
    require(before["id"]==aid and row["after_expected"]==dict(before,**patch),"editorial_preview_corrupt")
    require(set(patch) in ({"leader_text","announce_text"},{"leader_text","announce_text","text"}) and patch["leader_text"]==patch["announce_text"]==plan["summary"] and plan["patch"]=={"leader_text":plan["summary"],"announce_text":plan["summary"]},"editorial_patch_scope")
    op=plan.get("body_operation","summary_only")
    require(op==row["operation"],"editorial_operation_mismatch")
    if plan.get("review")=="reviewed_ready_for_preview":
        require(reviewed_patch(before,plan,evidence,history,merge_history)==(patch,op),"editorial_reviewed_patch_mismatch")
    else:
        new=body_patch(before,evidence["comparison"]["source_visible"],op)
        require(new==patch.get("text",before.get("text") or "") and ("text" in patch)==(op!="summary_only"),"editorial_body_patch_mismatch")
    require(sorted(k for k,v in patch.items() if before.get(k)!=v)==row["changed_fields"],"editorial_changed_fields_mismatch")
    return row

def verify_after(row,actual):
    expected=normalize(row["after_expected"])
    observed=normalize(actual)
    require({k:v for k,v in observed.items() if k not in AUDIT}=={k:v for k,v in expected.items() if k not in AUDIT},"editorial_readback_mismatch")
    require(actual["leader_text"]==actual["announce_text"]==row["patch"]["leader_text"],"editorial_summary_mismatch")
    return sorted(k for k in set(row["before"])|set(actual) if row["before"].get(k)!=actual.get(k))

def approved(state,spec):
    preview=state["summary_preview"]
    require(state["status"]=="summary_preview_verified" and spec["preview"]==pin(preview),"editorial_preview_binding")
    expected={"operation":OP,"preview_sha":preview["sha"],"count":preview["count"],"body_restoration_ids":preview["body_restoration_ids"]}
    require(preview.get("production_write_authorized") is True and state.get("summary_apply_approval")==expected and spec["approval"]==expected,"exact_editorial_approval_required")
    return preview

def apply(ctx,spec,report):
    require(ctx.mode=="apply" and set(spec)=={"stage","mode","state_sha","operation","preview","approval"} and spec["operation"]==OP,"invalid_editorial_apply")
    state=ctx.state["stages"]["0160"]
    prev=approved(state,spec)
    proof,_=ctx.private.read(prev["path"],prev["sha"])
    require(proof["stage"]=="0160" and proof["mode"]=="preview" and proof["status"]=="ok" and proof["directus_write"] is False and proof["checks"]=={"request":"ok","dependencies":"ok","directus_auth":"ok","stage":"ok"} and proof["scope_count"]==prev["count"] and 1<=prev["count"]<=100 and (proof.get("reviewed_batch") is True or prev["count"]==48) and proof["counts"]==prev["counts"] and proof["body_restoration_ids"]==prev["body_restoration_ids"],"invalid_editorial_preview")
    source,_=ctx.private.read(proof["source_comparison"]["path"],proof["source_comparison"]["sha"])
    require(proof["source_comparison"]==pin(state["source_comparison"]) and source["status"]=="ok" and source["directus_write"] is False,"editorial_source_binding")
    plans={}
    histories={}
    merge_histories={}
    source_pins={p["path"]:p["sha"] for p in state["source_comparison"]["journals"]}
    cache={}
    for pp in proof["plans"]:
        plan,_=ctx.private.read(pp["path"],pp["sha"])
        histories[pp["sha"]]=load_history(ctx,plan)
        merge_histories[pp["sha"]]=load_merge_history(ctx,plan)
        for item in plan["rows"]:
            require(item["id"] not in plans,"duplicate_editorial_plan")
            jp=item.get("source_journal",plan.get("source_journal"))
            require(source_pins.get(jp["path"])==jp["sha"],"editorial_source_journal_binding")
            if jp["path"] not in cache:
                data,_=ctx.private.read(jp["path"],jp["sha"])
                cache[jp["path"]]={r["id"]:r for r in data["rows"]}
            plans[item["id"]]=(item,cache[jp["path"]][item["id"]],pp,jp)
    rows=[]
    for jp in prev["journals"]:
        data,_=ctx.private.read(jp["path"],jp["sha"])
        for row in data["rows"]:
            item,evidence,pp,sp=plans[row["id"]]
            require(row["plan"]==pp and row["source_journal"]==sp,"editorial_plan_journal_binding")
            rows.append(validate_row(row,item,evidence,histories[pp["sha"]],merge_histories[pp["sha"]]))
    ids=[row["id"] for row in rows]
    require(len(ids)==len(set(ids))==len(plans)==prev["count"] and sorted(ids)==proof["ready_ids"] and not set(ids)&set(source["protected_ids"]+source["deferred_duplicate_ids"]),"editorial_apply_scope")
    require([r["id"] for r in rows if "text" in r["patch"]]==prev["body_restoration_ids"],"editorial_restoration_scope")
    if proof.get("reviewed_batch") is True:
        require(proof["counts"]=={"summary_only":len(ids)} and not prev["body_restoration_ids"] and sorted(ids)==state["summary_drafts"]["active_reviewed_batch"]["ids"] and not set(ids).intersection(state["summary_drafts"]["applied_ids"]) and all(x[0].get("review")=="reviewed_ready_for_preview" for x in plans.values()),"editorial_reviewed_scope")
    api=Directus(ctx.url,ctx.token)
    rels=relation_rows(api)
    article_fields="id,status,title,alias,date,updated_at,image,hidden,legacy_urls"
    baseline=api.many("/items/article",article_fields)
    require(len(baseline)==508,"article_count_drift")
    for row in rows:
        require(article(api,row["id"])==row["before"],"editorial_preflight_drift")
        verify_relations(rels,row)
    require(relation_rows(api)==rels and api.many("/items/article",article_fields)==baseline,"editorial_preflight_global_drift")
    ctx.private.read("migration/state.json",spec["state_sha"])
    # Create-only file, stable across all run IDs/attempts. If it exists, stop.
    guard="migration/guards/0160/summary-"+prev["sha"]+".json"
    ctx.private.write(guard,{"operation":OP,"run_root":ctx.root,"preview":spec["preview"],"approval":spec["approval"],"journals":prev["journals"],"ready_ids":ids})
    report.update(guard=guard,preview=spec["preview"],approval=spec["approval"],articles_modified=0,files_uploaded=0,file_records_deleted=0,documents_modified=0,write_attempted=False,verified_ids=[],counts={},results=[])
    verified={}
    for row in rows:
        aid=row["id"]
        ctx.private.read("migration/state.json",spec["state_sha"])
        require(article(api,aid)==row["before"],"editorial_prewrite_drift")
        verify_relations(relation_rows(api),row)
        stem=ctx.root+"/journals/article-"+str(aid)
        ctx.private.write(stem+"-intent.json",row)
        report["directus_write"]=True
        report["write_attempted"]=True
        single_request(lambda **kw:api.auth.session.patch(api.base+"/items/article/"+str(aid),**kw),"editorial_patch",json=row["patch"])
        actual=article(api,aid)
        changed=verify_after(row,actual)
        verify_relations(relation_rows(api),row)
        result={"id":aid,"state":"editorial_verified","operation":row["operation"],"changed_fields":changed,"after":actual,"intent":stem+"-intent.json"}
        result_sha=ctx.private.write(stem+"-verified.json",result)
        verified[aid]=actual
        report["results"].append({"id":aid,"state":"editorial_verified","operation":row["operation"],"changed_fields":changed,"journal":{"path":stem+"-verified.json","sha":result_sha}})
        report["verified_ids"].append(aid)
        report["articles_modified"]+=1
        print("0160 editorial patches "+str(report["articles_modified"])+"/"+str(len(rows))+" verified",flush=True)
    require(relation_rows(api)==rels,"editorial_global_relation_drift")
    after_rows=api.many("/items/article",article_fields)
    expected=[dict(r,updated_at=verified[r["id"]]["updated_at"]) if r["id"] in verified else r for r in baseline]
    require(after_rows==expected and all(article(api,i)==a for i,a in verified.items()),"editorial_global_readback_drift")
    report.update(counts=dict(collections.Counter(x["operation"] for x in report["results"])),article_count=508,scope_count=len(rows),body_restoration_ids=prev["body_restoration_ids"],scope_limitations=["One-shot per exact preview. No cross-record transaction, no blind retries. A stopped run must be reconciled using intent and verified journals.","No other article fields or relations modified except Directus audit fields; no title/alias/status/category/cover/routing/deletion changes."])
    return True
