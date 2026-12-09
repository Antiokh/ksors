"""Apply only the exact independently reviewed final-article preview.

Existing article/file relations and URLs are preserved. One-shot remote guard,
no PATCH retries. Private preview journals are durable pre-write snapshots.
"""
from collections import Counter
from migration.common.runtime import require
from migration.common.storage import Directus, sha
from migration.common.editorial_summary_apply import article, normalize, relation_rows, verify_relations
from migration.common.recovered_image_apply import single_request
from migration.common.final_article import make_patch, EXPECTED_COUNTS

OP="final_article_apply"
AUDIT={"updated_at","user_updated"}
FIELDS="id,status,title,alias,date,updated_at,image,hidden,legacy_urls,leader_text,announce_text"
COUNTS={"image":17,"title":15,"leader_text":2,"announce_text":2,"text":1}

def pin(v):
    return {k:v[k] for k in ("path","sha")}

def without_audit(row):
    return {k:v for k,v in normalize(row).items() if k not in AUDIT}

def check_after(row,actual):
    require(without_audit(actual)==without_audit(row["after_expected"]),"final_article_after_drift")
    return sorted(k for k in actual if actual.get(k)!=row["before"].get(k))

def check_journal(row,item,evidence):
    require(row["state"]=="exact_patch_preview" and row["id"]==item["id"]==row["before"]["id"],"final_article_identity")
    require(row["source_journal"]==item["source_journal"],"final_article_source_pin")
    require(make_patch(row["before"],item,evidence)==row["patch"],"final_article_exact_patch")
    require(row["after_expected"]==dict(row["before"],**row["patch"]),"final_article_expected_drift")
    require(("image" in row["patch"])==(row["cover"] is not None),"final_article_cover_scope")
    if row["cover"]:
        v=item["cover_evidence"]
        require(row["cover"]=={"id":item["patch"]["image"],"sha256":v["sha256"],"bytes":v["actual_bytes"],"mime":"image/webp","width":v["actual_width"],"height":v["actual_height"]},"final_article_cover_pin")
    return row

def check_cover(api,row):
    c=row["cover"]
    if c is None:
        return
    f=api.file(c["id"])
    require(f["id"]==c["id"] and f["type"]==c["mime"] and int(f["filesize"])==c["bytes"] and f["width"]==c["width"] and f["height"]==c["height"],"final_article_cover_metadata")
    status,mime,raw=api.asset(c["id"],public=True)
    require(status==200 and mime==c["mime"] and len(raw)==c["bytes"] and sha(raw)==c["sha256"],"final_article_cover_hash")

def apply(ctx,spec,report):
    require(ctx.mode=="apply" and set(spec)=={"stage","mode","state_sha","operation","preview","approval"} and spec["operation"]==OP,"final_article_apply_spec")
    state=ctx.state["stages"]["0160"]
    registered=state["final_editorial_proposals"]
    prev=registered["preview"]
    require(registered["status"]=="apply_approved" and spec["preview"]==pin(prev),"final_article_preview_binding")
    expected_approval={"actor":"Anton Nazarov","operation":OP,"preview_sha":prev["sha"],"plan_sha":registered["plan"]["sha"],"count":31,"body_restoration_ids":[940]}
    require(spec["approval"]==registered.get("approval")==expected_approval,"final_article_exact_approval")
    proof,_=ctx.private.read(prev["path"],prev["sha"])
    require(proof["status"]=="ok" and proof["mode"]=="preview" and proof["operation"]=="final_article_preview" and proof["directus_write"] is False and proof["exact_preview_verified"] is True and proof["checks"]=={"request":"ok","dependencies":"ok","directus_auth":"ok","stage":"ok"} and proof["counts"]=={"ready":31} and proof["scope_count"]==31 and proof["plan"]==registered["plan"] and proof["audit"]==registered["audit"],"final_article_preview_invalid")
    plan,_=ctx.private.read(registered["plan"]["path"],registered["plan"]["sha"])
    require(plan["counts"]==EXPECTED_COUNTS and plan["directus_write"] is False and plan["source_report"]==pin(state["source_comparison"]) and plan["cover_plan"]==pin(state["cover_review"]),"final_article_plan_invalid")
    src,_=ctx.private.read(plan["source_report"]["path"],plan["source_report"]["sha"])
    require(src["status"]=="ok" and src["directus_write"] is False,"final_article_source_invalid")
    items={x["id"]:x for x in plan["rows"]}
    require(len(items)==len(plan["rows"])==31 and not set(items)&set(src["protected_ids"]+src["deferred_duplicate_ids"]),"final_article_protected_scope")
    require(len(proof["journals"])==len(proof["results"])==31 and [x["journal"] for x in proof["results"]]==proof["journals"],"final_article_journal_scope")
    cache={}
    pins={x["path"]:x["sha"] for x in state["source_comparison"]["journals"]}
    rows=[]
    for jp,res in zip(proof["journals"],proof["results"]):
        row,_=ctx.private.read(jp["path"],jp["sha"])
        item=items[row["id"]]
        source=item["source_journal"]
        require(pins.get(source["path"])==source["sha"],"final_article_source_binding")
        if source["path"] not in cache:
            data,_=ctx.private.read(source["path"],source["sha"])
            cache[source["path"]]={x["id"]:x for x in data["rows"]}
        check_journal(row,item,cache[source["path"]][row["id"]])
        require(res["id"]==row["id"] and res["state"]=="ready" and res["changed_fields"]==sorted(row["patch"]),"final_article_result_binding")
        rows.append(row)
    require(len({x["id"] for x in rows})==31 and {x["id"] for x in rows}==set(items),"final_article_scope")
    require(dict(Counter(k for row in rows for k in row["patch"]))==COUNTS and [row["id"] for row in rows if "text" in row["patch"]]==[940],"final_article_field_counts")
    api=Directus(ctx.url,ctx.token)
    rels=relation_rows(api)
    baseline=api.many("/items/article",FIELDS)
    byid={r["id"]:r for r in baseline}
    require(set(items)<=set(byid),"final_article_global_scope")
    for row in rows:
        require(normalize(article(api,row["id"]))==row["before"],"final_article_preflight_drift")
        verify_relations(rels,row)
        check_cover(api,row)
    require(relation_rows(api)==rels and api.many("/items/article",FIELDS)==baseline,"final_article_global_preflight_drift")
    ctx.private.read("migration/state.json",spec["state_sha"])
    guard="migration/guards/0160/final-article-"+prev["sha"]+".json"
    ctx.private.write(guard,{"operation":OP,"run_root":ctx.root,"preview":spec["preview"],"approval":spec["approval"],"journals":proof["journals"],"ready_ids":[row["id"] for row in rows]})
    report.update(operation=OP,preview=spec["preview"],plan=registered["plan"],approval=spec["approval"],guard=guard,scope_count=31,articles_modified=0,files_uploaded=0,file_records_deleted=0,results=[],verified_ids=[],write_attempted=False)
    for row in rows:
        aid=row["id"]
        ctx.private.read("migration/state.json",spec["state_sha"])
        require(normalize(article(api,aid))==row["before"],"final_article_prewrite_drift")
        verify_relations(relation_rows(api),row)
        stem=ctx.root+"/journals/article-"+str(aid)
        ctx.private.write(stem+"-intent.json",row)
        report["directus_write"]=True
        report["write_attempted"]=True
        single_request(lambda **kw:api.auth.session.patch(api.base+"/items/article/"+str(aid),**kw),"final_article_patch",json=row["patch"])
        actual=normalize(article(api,aid))
        changed=check_after(row,actual)
        verify_relations(relation_rows(api),row)
        check_cover(api,row)
        journal=stem+"-verified.json"
        digest=ctx.private.write(journal,{"id":aid,"state":"verified","before":row["before"],"patch":row["patch"],"after":actual,"changed_fields":changed})
        report["results"].append({"id":aid,"state":"verified","changed_fields":changed,"journal":{"path":journal,"sha":digest}})
        report["verified_ids"].append(aid)
        report["articles_modified"]+=1
        byid[aid]={k:actual[k] for k in byid[aid]}
        print("0160 final articles "+str(report["articles_modified"])+"/31 verified",flush=True)
    require(relation_rows(api)==rels and api.many("/items/article",FIELDS)==[byid[r["id"]] for r in baseline],"final_article_global_after_drift")
    report.update(counts=COUNTS,global_readback_completed=True,article_count=len(baseline),body_restoration_ids=[940])
    return True
