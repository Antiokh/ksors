"""Guarded 0150 batch content consolidation. Keep every duplicate published and intact."""
import collections
from migration.common.runtime import require
from migration.common.storage import Directus, FIELDS, raw_check, sha
from migration.common.recovered_image_apply import single_request
from migration.common.batch_merge_preview import route_owners, validate_routes
from migration.common.duplicate_supplement import ids_from

OP="merge_canonical_content_only"
AUDIT={"updated_at","user_updated"}
CAT="article_article_category"
GAL="article_files"
ROW_FIELDS="id,status,title,alias,legacy_urls"
REL_FIELDS={CAT:"id,article_id,article_category_id,sort",GAL:"id,article_id,directus_files_id"}
REL_KEYS={CAT:"article_category_id",GAL:"directus_files_id"}

def get_article(api,aid):
    return api.get("/items/article/"+str(aid),{"fields":"*"})

def relation_rows(api):
    return {c:api.many("/items/"+c,fields) for c,fields in REL_FIELDS.items()}

def for_article(rows,aid):
    return [r for r in rows if r["article_id"]==aid]

def additions(pair,rels):
    a,b=pair["ids"]
    have_cat={r["article_category_id"] for r in for_article(rels[CAT],a)}
    have_gal={r["directus_files_id"] for r in for_article(rels[GAL],a)}
    desired_cat=set(pair["category_ids_after"])
    desired_gal={r["id"] for r in pair["gallery_candidates"]}
    require(have_cat==set(pair["category_ids_before"]),"category_before_mismatch")
    require(have_cat<=desired_cat and not have_gal&desired_gal and len(desired_gal)==len(pair["gallery_candidates"]),"relation_addition_scope_mismatch")
    return {CAT:[{"article_id":a,"article_category_id":k,"sort":None} for k in sorted(desired_cat-have_cat)],
            GAL:[{"article_id":a,"directus_files_id":k} for k in sorted(desired_gal)]}

def verify_relations(before,after,planned):
    new={}
    for c in (CAT,GAL):
        old={r["id"]:r for r in before[c]}
        now={r["id"]:r for r in after[c]}
        require(len(old)==len(before[c]) and len(now)==len(after[c]) and all(now.get(k)==v for k,v in old.items()),"existing_relation_changed")
        added=[r for r in after[c] if r["id"] not in old]
        def key(r):
            return (r["article_id"],r[REL_KEYS[c]],r.get("sort")) if c==CAT else (r["article_id"],r[REL_KEYS[c]])
        require(collections.Counter(map(key,added))==collections.Counter(map(key,planned[c])),"relation_readback_mismatch")
        new[c]=added
    return new

def verify_article(before,after,patch,relations):
    expected=dict(before,**patch,categories=sorted(r["id"] for r in relations[CAT]),gallery=sorted(r["id"] for r in relations[GAL]))
    actual=dict(after,categories=sorted(after["categories"]),gallery=sorted(after["gallery"]))
    require({k:v for k,v in actual.items() if k not in AUDIT}=={k:v for k,v in expected.items() if k not in AUDIT},"article_readback_mismatch")
    return sorted(k for k in set(before)|set(after) if before.get(k)!=after.get(k))

def apply(ctx,spec,report):
    require(ctx.mode=="apply" and set(spec)=={"stage","mode","state_sha","operation","batch_plan","preview"} and spec["operation"]==OP,"invalid_batch_content_apply")
    state=ctx.state["stages"]["0150"]
    require(state["status"]=="batch_preview_verified" and spec["batch_plan"]=={k:state["batch_plan"][k] for k in ("path","sha")} and spec["preview"]=={k:state["batch_preview"][k] for k in ("path","sha")},"batch_apply_binding_mismatch")
    plan,_=ctx.private.read(spec["batch_plan"]["path"],spec["batch_plan"]["sha"])
    preview,_=ctx.private.read(spec["preview"]["path"],spec["preview"]["sha"])
    supp,_=ctx.private.read(plan["supplement"]["path"],plan["supplement"]["sha"])
    mapping,_=ctx.private.read(plan["mapping"]["path"],plan["mapping"]["sha"])
    policy,_=ctx.private.read(plan["policy"]["path"],plan["policy"]["sha"])
    pairs=plan["pairs"]
    require(plan["directus_write"] is False and plan["stage"]=="0150" and plan["status"]=="batch_plan_pending_live_preview" and bool(plan["user_authorization"]) and preview["stage"]=="0150" and preview["mode"]=="preview" and preview["status"]=="ok" and preview["directus_write"] is False and preview["assets_checked"]==preview["assets_public_verified"]==73 and not preview["unknown_incoming_relations"] and len(pairs)==len(preview["results"])==5,"invalid_batch_preview")
    require(policy["canonical_pairs"]==[{"canonical":p["ids"][0],"duplicate":p["ids"][1]} for p in pairs] and [p["ids"] for p in pairs]==[r["ids"] for r in preview["results"]],"batch_pair_scope")
    for pin,row in zip(state["batch_preview"]["journals"],preview["results"]):
        journal,_=ctx.private.read(pin["path"],pin["sha"])
        require(journal==row and not row["assets_public_unavailable"] and row["target"]["status"]==200,"preview_journal_mismatch")
    ids={i for p in pairs for i in p["ids"]}
    require(len(ids)==10 and not ids&set(mapping["protected_ids"]),"protected_article_scope")
    api=Directus(ctx.url,ctx.token)
    schema=api.get("/schema/snapshot")
    fields={f["field"]:f["type"] for f in schema["fields"] if f["collection"]=="article"}
    require(fields.get("legacy_urls")=="json" and all(k in fields for k in ("text","leader_text","status","alias","gallery","categories")),"article_schema_drift")
    incoming={(r["collection"],r["field"]) for r in schema["relations"] if r.get("related_collection")=="article"}
    require(incoming=={(CAT,"article_id"),(GAL,"article_id")},"incoming_relation_drift")
    article_rows=api.many("/items/article",ROW_FIELDS)
    require(len(article_rows)==preview["article_count"]==508,"article_count_drift")
    validate_routes(pairs,route_owners(article_rows,mapping["mapping"]))
    rels=relation_rows(api)
    original_rels=rels
    category_ids={x["id"] for x in api.many("/items/article_category","id")}
    file_rows=api.many("/files",FIELDS)
    files={r["id"]:r for r in file_rows}
    require(len(files)==preview["files_scanned"],"file_count_drift")
    docs=api.many("/items/document","*")
    cache={}
    intents=[]
    supp_byid={r["ids"][0]:r for r in supp["results"]}
    for p,v in zip(pairs,preview["results"]):
        a,b=p["ids"]
        prior=supp_byid[a]
        require([x["record"] for x in prior["records"]]==[p["canonical_before"],p["duplicate_before"]] and all(x["status"]=="published" for x in (p["canonical_before"],p["duplicate_before"])),"plan_snapshot_mismatch")
        patch={k:val for k,val in p["canonical_patch"].items() if p["canonical_before"].get(k)!=val}
        require(set(p["canonical_patch"])=={"text","leader_text","legacy_urls"} and bool(patch) and set(p["canonical_patch"]["legacy_urls"])=={r["source"] for r in p["redirects"]} and sha(p["canonical_patch"]["text"].encode())==v["proposed_body_sha256"],"patch_scope_mismatch")
        for record in prior["records"]:
            row=record["record"]
            aid=row["id"]
            require(get_article(api,aid)==row,"article_snapshot_drift")
            require(for_article(rels[CAT],aid)==record["category_relations"] and for_article(rels[GAL],aid)==record["gallery_relations"],"junction_snapshot_drift")
            for asset in record["assets"]:
                uid=asset["id"]
                require(asset["state"]=="verified" and files.get(uid)==asset["file"],"asset_metadata_drift")
                if uid not in cache:
                    f=asset["file"]
                    raw_check(api.asset(uid),asset["sha256"],int(f["filesize"]),f["type"])
                    raw_check(api.asset(uid,public=True),asset["sha256"],int(f["filesize"]),f["type"])
                    cache[uid]=asset["sha256"]
        require(set(p["category_ids_after"])<=category_ids and p["category_ids_after"]==sorted(set(prior["records"][0]["category_ids"]+prior["records"][1]["category_ids"])),"category_scope_drift")
        add=additions(p,rels)
        preserved=set(ids_from([p["canonical_patch"]["text"]])+[p["canonical_before"]["image"]]+[r["directus_files_id"] for r in for_article(rels[GAL],a)]+[r["directus_files_id"] for r in add[GAL]])
        require(preserved<=set(cache) and {cache[uid] for uid in preserved}==set(p["preserve_hashes"]),"media_preservation_failed")
        intents.append({"ids":[a,b],"before":p["canonical_before"],"duplicate_before":p["duplicate_before"],"patch":patch,"additions":add,"preserved_hashes":p["preserve_hashes"],"redirects":p["redirects"],"before_relations":{c:for_article(rels[c],a)+for_article(rels[c],b) for c in (CAT,GAL)}})
    require(len(cache)==73 and sum(len(x["additions"][CAT]) for x in intents)==3 and sum(len(x["additions"][GAL]) for x in intents)==14,"batch_addition_count_mismatch")
    require(api.many("/items/article",ROW_FIELDS)==article_rows and relation_rows(api)==rels and all(get_article(api,x["ids"][0])==x["before"] and get_article(api,x["ids"][1])==x["duplicate_before"] for x in intents),"batch_prewrite_drift")
    ctx.private.read("migration/state.json",spec["state_sha"])
    guard="migration/guards/0150/batch-canonical-content.json"
    ctx.private.write(guard,{"operation":OP,"run_root":ctx.root,"plan":spec["batch_plan"],"preview":spec["preview"],"intents":intents})
    report.update(guard=guard,plan=spec["batch_plan"],preview=spec["preview"],results=[],articles_modified=0,duplicates_retired=0,articles_deleted=0,file_records_deleted=0,files_uploaded=0,documents_modified=0,category_relations_added=0,gallery_relations_added=0,assets_verified=73,write_attempted=False,scope_limitations=["All duplicates remain published and untouched; legacy URLs are data only, not verified redirects.","No deletes, no alias/status change, no file upload. No concurrent editing; no cross-pair database transaction; stop on drift or uncertain write and reconcile durable guards, never retry blindly.","Distinct byte hashes may be different encodings of visually identical images; later visual review can remove redundant presentation."])
    all_added={CAT:[],GAL:[]}
    for intent in intents:
        a,b=intent["ids"]
        require(get_article(api,a)==intent["before"] and get_article(api,b)==intent["duplicate_before"] and relation_rows(api)==rels,"pair_prewrite_drift")
        ctx.private.read("migration/state.json",spec["state_sha"])
        stem=ctx.root+"/journals/pair-"+str(a)+"-"+str(b)
        ctx.private.write(stem+"-intent.json",intent)
        report["directus_write"]=True
        report["write_attempted"]=True
        single_request(lambda **kw:api.auth.session.patch(api.base+"/items/article/"+str(a),**kw),"canonical_patch",json=intent["patch"])
        for c in (CAT,GAL):
            for row in intent["additions"][c]:
                single_request(lambda **kw:api.auth.session.post(api.base+"/items/"+c,**kw),"junction_create",json=row)
        after_rels=relation_rows(api)
        added=verify_relations(rels,after_rels,intent["additions"])
        after=get_article(api,a)
        require(get_article(api,b)==intent["duplicate_before"],"duplicate_changed")
        changed=verify_article(intent["before"],after,intent["patch"],{c:for_article(after_rels[c],a) for c in (CAT,GAL)})
        result={"ids":[a,b],"state":"canonical_content_verified","changed_fields":changed,"canonical_after":after,"duplicate_unchanged":True,"category_relations_added":added[CAT],"gallery_relations_added":added[GAL],"redirects_pending":intent["redirects"],"preserved_hashes":intent["preserved_hashes"]}
        ctx.private.write(stem+"-verified.json",result)
        report["results"].append(result)
        report["articles_modified"]+=1
        report["category_relations_added"]+=len(added[CAT])
        report["gallery_relations_added"]+=len(added[GAL])
        for c in (CAT,GAL):
            all_added[c].extend(intent["additions"][c])
        rels=after_rels
        print("0150 canonical content "+str(report["articles_modified"])+"/"+str(len(intents))+" verified",flush=True)
    final_rels=relation_rows(api)
    verify_relations(original_rels,final_rels,all_added)
    expected_rows=[dict(r,legacy_urls=next(x["patch"].get("legacy_urls",r["legacy_urls"]) for x in intents if x["ids"][0]==r["id"])) if r["id"] in {x["ids"][0] for x in intents} else r for r in article_rows]
    require(api.many("/items/article",ROW_FIELDS)==expected_rows and api.many("/items/document","*")==docs and api.many("/files",FIELDS)==file_rows,"global_readback_drift")
    require(all(get_article(api,x["ids"][0])==x["canonical_after"] for x in report["results"]) and all(get_article(api,x["ids"][1])==x["duplicate_before"] for x in intents),"final_article_drift")
    report.update(counts={"canonical_content_verified":5},article_count=508,remaining_duplicate_ids=[x["ids"][1] for x in intents],redirect_count=12)
    return True
