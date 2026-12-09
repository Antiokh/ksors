"""Independent additions-only category operation, exact preview, create-only guard.
No article PATCH, category mutation or junction DELETE. Never retry a write."""
import collections
from migration.common.runtime import require, encode, blob_sha
from migration.common.storage import Directus, sha
from migration.common.recovered_image_apply import single_request
from migration.common.editorial_category import pin, taxonomy, indexed, digest, ARTICLE_FIELDS, TAXONOMY_FIELDS, JUNCTION_FIELDS
from migration.common.editorial_source import write_batches

PREVIEW = "category_additions_preview"
APPLY = "category_additions_apply"
EXPECTED_CHECKS = {"request":"ok","dependencies":"ok","directus_auth":"ok","stage":"ok"}
COLL = "/items/article_article_category"
# All scalar fields from the verified schema; category and gallery relations verified separately.
FIELDS = ARTICLE_FIELDS + ",announcement,end_date,legacy_urls,created_at,user_created,user_updated"
GALLERY = "/items/article_files"
GALLERY_FIELDS = "id,article_id,directus_files_id"

def snapshot(row):
    result = {k: row[k] for k in ("id","status","title","alias","date","updated_at","image","hidden")}
    result.update(body_sha256=digest(row["text"]), leader_sha256=digest(row["leader_text"]),
                  announce_sha256=digest(row["announce_text"]))
    return result

def fingerprint(rows):
    return sha(encode(rows))

def validate_old(row):
    require(row["live_snapshot"]["id"] == row["id"] and row["live_snapshot"]["status"] == "published"
            and row["blocking_reasons"] == ["concerts_still_published"]
            and row["write_authorized"] is False and not row["unresolved_keys"]
            and not row["proposed_removals"] and not row["historical_drift"] and not row["review_flags"],
            "category_additions_not_independent")
    aid = row["id"]
    before = row["before_relations"]
    old_ids = {r["article_category_id"] for r in before}
    require(all(r["article_id"] == aid for r in before) and len(before)==len(old_ids)
            and sorted(old_ids)==row["before_category_ids"], "category_additions_old_relations")
    adds = row["proposed_additions"]
    require(adds and all(set(a)=={"article_id","article_category_id"} and a["article_id"]==aid
            and a["article_category_id"] in (1,2,3,4) and a["article_category_id"] not in old_ids for a in adds),
            "category_additions_invalid_pair")
    new = {a["article_category_id"] for a in adds}
    require(len(new)==len(adds) and sorted(old_ids|new)==row["resolved_target_ids"],"category_additions_target_mismatch")
    return {"id":aid,"title":row["title"],"snapshot":row["live_snapshot"],
            "before_relations":before,"additions":adds,"target_ids":sorted(old_ids|new)}

def load_proposal(ctx,state,p):
    require(p==pin(state["category_additions_proposal"]),"category_additions_proposal_binding")
    plan,_=ctx.private.read(p["path"],p["sha"])
    prev=state["category_live_preview"]
    require(plan["status"]=="proposal_only_requires_new_scoped_preview" and plan["directus_write"] is False
            and plan["source_preview"]==pin(prev) and plan["source_diagnostics"]==prev["diagnostics"],
            "category_additions_source_binding")
    proof,_=ctx.private.read(prev["path"],prev["sha"])
    require(proof["status"]=="ok" and proof["mode"]=="preview" and proof["directus_write"] is False
            and proof["checks"]==EXPECTED_CHECKS and proof["scope_count"]==485 and not proof["drift_ids"]
            and proof["duplicate_pair_count"]==proof["unexpected_invalid_count"]==0,
            "category_additions_source_unverified")
    require([pin(j) for j in plan["journals"]]==prev["journals"],"category_additions_journal_binding")
    rows=[]
    for j in plan["journals"]:
        data,_=ctx.private.read(j["path"],j["sha"])
        chosen=[validate_old(r) for r in data["rows"] if r["id"] in j["ids"]]
        require([r["id"] for r in chosen]==j["ids"] and sum(len(r["additions"]) for r in chosen)==j["additions"],
                "category_additions_selection_mismatch")
        rows.extend(chosen)
    ids=[r["id"] for r in rows]
    require(ids==plan["ids"] and len(set(ids))==len(ids)==plan["scope_count"]==224
            and sum(len(r["additions"]) for r in rows)==plan["addition_count"]==320,
            "category_additions_scope")
    return rows

def read_live(api):
    return {"articles":api.many("/items/article",FIELDS),
            "taxonomy":api.many("/items/article_category",TAXONOMY_FIELDS),
            "junctions":api.many(COLL,JUNCTION_FIELDS),
            "gallery":api.many(GALLERY,GALLERY_FIELDS)}

def validate_live(ctx,state,live,rows,classify_junctions):
    articles=indexed(live["articles"],"category_additions_duplicate_article")
    resolved,blockers,_=taxonomy(live["taxonomy"])
    # Status of obsolete concerts is independent of adding relations to 1–4.
    require(not [b for b in blockers if b!="concerts_still_published"]
            and all(resolved.get(k)==v for k,v in {"events":1,"activity":2,"partners":3,"memorial":4}.items()),
            "category_additions_taxonomy_drift")
    b=state["historical_category_junctions"]
    baseline,_=ctx.private.read(b["path"],b["sha"])
    valid,known,bad,absent=classify_junctions(live["junctions"],set(articles),{r["id"] for r in live["taxonomy"]},baseline)
    pairs=[(r["article_id"],r["article_category_id"]) for r in valid]
    require(len(known)==411 and not bad and not absent and len(pairs)==len(set(pairs)),
            "category_additions_junction_integrity")
    rels=collections.defaultdict(list)
    for r in valid: rels[r["article_id"]].append(r)
    for r in rows:
        require(r["id"] in articles and snapshot(articles[r["id"]])==r["snapshot"]
                and rels[r["id"]]==r["before_relations"],"category_additions_live_drift")
    return blockers

def hashes(live):
    return {k:fingerprint(v) for k,v in live.items()}

def preview(ctx,spec,report,classify_junctions):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","operation","proposal"},
            "invalid_category_additions_preview")
    state=ctx.state["stages"]["0160"]
    rows=load_proposal(ctx,state,spec["proposal"])
    api=Directus(ctx.url,ctx.token)
    live=read_live(api)
    blockers=validate_live(ctx,state,live,rows,classify_junctions)
    require(read_live(api)==live,"category_additions_concurrent_drift")
    evidence=[dict(r,state="exact_additions_preview",write_authorized=False) for r in rows]
    n=write_batches(ctx,evidence,"category-additions-preview")
    report.update(operation=PREVIEW,proposal=spec["proposal"],scope_count=len(rows),addition_count=320,
                  ready_ids=[r["id"] for r in rows],journal_count=n,live_hashes=hashes(live),
                  taxonomy=live["taxonomy"],concerts_status_warning=blockers,article_count=len(live["articles"]),
                  junction_count=len(live["junctions"]),articles_modified=0,category_relations_added=0,
                  category_relations_removed=0,categories_created=0,files_uploaded=0,file_records_deleted=0,
                  documents_modified=0,write_authorized=False)
    print("0160 additions-only preview verified: "+str(len(rows)),flush=True)
    return True

def verify_batch(before,after,adds):
    byid=indexed(before,"category_additions_before_duplicate_id")
    actual=indexed(after,"category_additions_after_duplicate_id")
    require(all(actual.get(i)==r for i,r in byid.items()),"category_additions_old_relation_changed")
    fresh=[r for i,r in actual.items() if i not in byid]
    pairs=lambda rows: sorted((r["article_id"],r["article_category_id"]) for r in rows)
    require(len(fresh)==len(adds) and pairs(fresh)==pairs(adds),"category_additions_readback_mismatch")
    return fresh

def apply(ctx,spec,report,classify_junctions):
    require(ctx.mode=="apply" and set(spec)=={"stage","mode","state_sha","operation","preview","approval"},
            "invalid_category_additions_apply")
    state=ctx.state["stages"]["0160"]
    prev=state["category_additions_preview"]
    require(spec["preview"]==pin(prev) and prev["status"]=="verified","category_additions_preview_binding")
    approval={"operation":APPLY,"preview_sha":prev["sha"],"scope_count":224,"addition_count":320}
    require(spec["approval"]==approval==state.get("category_additions_approval"),"category_additions_exact_approval")
    proof,_=ctx.private.read(prev["path"],prev["sha"])
    require(proof["status"]=="ok" and proof["operation"]==PREVIEW and proof["mode"]=="preview"
            and proof["directus_write"] is False and proof["checks"]==EXPECTED_CHECKS
            and proof["scope_count"]==224 and proof["addition_count"]==320,"category_additions_preview_unverified")
    rows=load_proposal(ctx,state,proof["proposal"])
    observed=[]
    require(len(prev["journals"])==proof["journal_count"],"category_additions_preview_journal_count")
    for j in prev["journals"]:
        data,_=ctx.private.read(j["path"],j["sha"])
        observed.extend(data["rows"])
    require(observed==[dict(r,state="exact_additions_preview",write_authorized=False) for r in rows]
            and proof["ready_ids"]==[r["id"] for r in rows],"category_additions_preview_rows_mismatch")
    api=Directus(ctx.url,ctx.token)
    live=read_live(api)
    validate_live(ctx,state,live,rows,classify_junctions)
    require(hashes(live)==proof["live_hashes"] and read_live(api)==live,"category_additions_preview_drift")
    ctx.private.read("migration/state.json",spec["state_sha"])
    guard="migration/guards/0160/category-additions-"+prev["sha"]+".json"
    ctx.private.write(guard,{"operation":APPLY,"run_root":ctx.root,"preview":spec["preview"],"approval":approval})
    report.update(operation=APPLY,guard=guard,preview=spec["preview"],approval=approval,scope_count=224,
                  category_relations_added=0,category_relations_removed=0,categories_created=0,
                  articles_modified=0,files_uploaded=0,file_records_deleted=0,documents_modified=0,
                  write_attempted=False,verified_ids=[],results=[])
    # At most 25 articles per create request; keep all additions for an article together.
    expected=live["junctions"]
    for offset in range(0,len(rows),25):
        chunk=rows[offset:offset+25]
        adds=[a for r in chunk for a in r["additions"]]
        stem=ctx.root+"/journals/category-additions-"+str(offset//25+1).zfill(2)
        ctx.private.read("migration/state.json",spec["state_sha"])
        current=read_live(api)
        require(current["junctions"]==expected and all(current[k]==live[k] for k in ("articles","taxonomy","gallery")),
                "category_additions_prewrite_drift")
        ctx.private.write(stem+"-intent.json",{"rows":chunk,"additions":adds,"before_junction_sha256":fingerprint(expected)})
        report["directus_write"]=True
        report["write_attempted"]=True
        single_request(lambda **kw: api.auth.session.post(api.base+COLL,**kw),"category_additions_post",json=adds)
        after=read_live(api)
        require(all(after[k]==live[k] for k in ("articles","taxonomy","gallery")),"category_additions_nonjunction_changed")
        fresh=verify_batch(expected,after["junctions"],adds)
        expected=after["junctions"]
        v={"state":"verified","ids":[r["id"] for r in chunk],"created_relations":fresh,"intent":stem+"-intent.json",
           "after_junction_sha256":fingerprint(expected)}
        jp=stem+"-verified.json"
        jsha=ctx.private.write(jp,v)
        report["category_relations_added"]+=len(fresh)
        report["verified_ids"].extend(v["ids"])
        report["results"].append({"ids":v["ids"],"count":len(fresh),"journal":{"path":jp,"sha":jsha}})
        print("0160 additions verified: "+str(report["category_relations_added"])+"/320",flush=True)
    require(report["category_relations_added"]==320 and len(report["verified_ids"])==224
            and read_live(api)==dict(live,junctions=expected),"category_additions_global_readback")
    report.update(article_count=len(live["articles"]),junction_count_before=len(live["junctions"]),
                  junction_count_after=len(expected),global_readback_completed=True,
                  scope_limitations=["Create-only junctions. No retries after uncertain write; reconcile intent and verified journals.",
                                     "No article or taxonomy changes, removals, draft edits, routes or media changes."])
    return True

def run(ctx,spec,report,classify_junctions):
    require(spec["stage"]=="0160" and spec["mode"]==ctx.mode,"category_additions_mode")
    if spec["operation"]==PREVIEW: return preview(ctx,spec,report,classify_junctions)
    require(spec["operation"]==APPLY,"category_additions_operation")
    return apply(ctx,spec,report,classify_junctions)
