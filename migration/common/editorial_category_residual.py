"""Final category reconciliation: existing rubrics only, preserve legal page and drafts."""
import collections
from migration.common.runtime import require
from migration.common.storage import Directus
from migration.common.recovered_image_apply import single_request
from migration.common.editorial_category import pin, taxonomy, indexed
from migration.common.editorial_category_additions import (
    EXPECTED_CHECKS, COLL, snapshot, fingerprint, hashes, read_live, verify_batch
)
from migration.common.editorial_source import write_batches

PREVIEW="category_residual_preview"
APPLY="category_residual_apply"
ACTIVE={1,2,3,4}
LEGAL={579,582,583,584,585,586,587,588,589,590,591,592,679}

def valid_delta(row):
    before=row["before_category_ids"]
    target=row["target_category_ids"]
    b,t=set(before),set(target)
    require(len(b)==len(before) and b<=ACTIVE|{6} and len(t)==len(target) and t<=ACTIVE,
            "residual_invalid_categories")
    a,d=sorted(t-b),sorted(b-t)
    require(a==row["add_category_ids"] and d==row["remove_category_ids"],
            "residual_delta_mismatch")
    require(not (a or d) or bool(t), "residual_empty_target")
    require(row["status"] in ("published","draft"),"residual_status")
    if row["id"] in LEGAL:
        require(row["disposition"]=="legal_reference_transfer_deferred" and not a and not d,
                "residual_legal_reference_preserve")
    else:
        require(row["disposition"]!="legal_reference_transfer_deferred","residual_legal_scope")
    if 6 in d:
        require(1 in b and 1 in t,"residual_concert_event_missing")
    return bool(a or d)

def load_plan(ctx,state,p):
    require(p==pin(state["category_residual_plan"]),"residual_plan_binding")
    plan,_=ctx.private.read(p["path"],p["sha"])
    require(plan["status"]=="editorial_plan_requires_exact_live_preview" and plan["directus_write"] is False
            and plan["counts"]==state["category_residual_plan"]["counts"]
            and plan["policy"]["new_categories"]==[] and plan["policy"]["preserve_status"] is True,
            "residual_plan_invalid")
    approval=state["category_remaining_approval"]
    require(approval["new_categories"]==[] and approval["preserve_draft_status"] is True
            and approval["general_news_category_cancelled"] is True
            and approval["legal_support_category_cancelled"] is True,"residual_policy_binding")
    prior=state["category_additions_apply"]
    require(plan["verified_first_apply"]==pin(prior) and prior["status"]=="applied_verified",
            "residual_prior_apply_binding")
    proof,_=ctx.private.read(prior["path"],prior["sha"])
    require(proof["status"]=="ok" and proof["mode"]=="apply" and proof["directus_write"] is True
            and proof["global_readback_completed"] is True and proof["checks"]==EXPECTED_CHECKS
            and proof["category_relations_added"]==320 and proof["category_relations_removed"]==0
            and proof["articles_modified"]==0 and proof["verified_ids"]==prior["verified_ids"],
            "residual_prior_apply_unverified")
    prev=state["category_live_preview"]
    require(plan["source_preview"]==pin(prev) and plan["source_preview_journals"]==prev["journals"],
            "residual_source_binding")
    report,_=ctx.private.read(prev["path"],prev["sha"])
    require(report["status"]=="ok" and report["checks"]==EXPECTED_CHECKS
            and report["scope_count"]==485 and report["directus_write"] is False and not report["drift_ids"],
            "residual_source_unverified")
    old={}
    for j in prev["journals"]:
        data,_=ctx.private.read(j["path"],j["sha"])
        for row in data["rows"]:
            require(row["id"] not in old,"residual_duplicate_source")
            old[row["id"]]=row
    require(len(old)==485,"residual_source_count")
    remaining={aid for aid,r in old.items() if (r["proposed_additions"] or r["proposed_removals"] or r["unresolved_keys"])}-set(prior["verified_ids"])
    rows=plan["rows"]
    require(len(rows)==len({r["id"] for r in rows})==133 and {r["id"] for r in rows}==remaining,
            "residual_scope_mismatch")
    result=[]
    for r in rows:
        v=old[r["id"]]
        require(r["title"]==v["title"] and r["wp_id"]==v["wp_id"] and r["status"]==v["live_snapshot"]["status"]
                and r["before_category_ids"]==v["before_category_ids"] and r["source_journal"]==v["source_journal"],
                "residual_source_row_mismatch")
        changed=valid_delta(r)
        deletes=[j for j in v["before_relations"] if j["article_category_id"] in r["remove_category_ids"]]
        require(len(deletes)==len(r["remove_category_ids"]),"residual_delete_id_missing")
        result.append({"id":r["id"],"title":r["title"],"status":r["status"],
                       "snapshot":v["live_snapshot"],"before_relations":v["before_relations"],
                       "target_ids":r["target_category_ids"],"additions":[{"article_id":r["id"],"article_category_id":c} for c in r["add_category_ids"]],
                       "removals":deletes,"disposition":r["disposition"],"review_note":r["review_note"],
                       "changed":changed,"write_authorized":False})
    changes=[r for r in result if r["changed"]]
    require(len(changes)==99 and sum(len(r["additions"]) for r in changes)==126
            and sum(len(r["removals"]) for r in changes)==17
            and sum(r["status"]=="draft" for r in changes)==14
            and {r["id"] for r in result if r["disposition"]=="legal_reference_transfer_deferred"}==LEGAL,
            "residual_count_mismatch")
    return result

def read_all(api):
    data=read_live(api)
    data["legal_page"]=api.get("/items/page/5",{"fields":"id,status,title,alias,contents"})
    require(data["legal_page"]["id"]==5 and data["legal_page"]["alias"]=="legal"
            and data["legal_page"]["status"]=="published","residual_legal_page_missing")
    return data

def validate_live(ctx,state,live,rows,classify_junctions):
    resolved,blockers,new=taxonomy(live["taxonomy"])
    require(not blockers and all(resolved.get(k)==v for k,v in {"events":1,"activity":2,"partners":3,"memorial":4}.items())
            and any(r["id"]==6 and r["status"]=="draft" for r in live["taxonomy"])
            and all(v["state"]=="missing" for v in new.values()),"residual_taxonomy_drift")
    # First Apply verified that every other collection was unchanged. Its final journal pins the exact new junction state.
    prior=state["category_additions_apply"]
    last=prior["verified_journals"][-1]
    verified,_=ctx.private.read(last["path"],last["sha"])
    require(verified["state"]=="verified" and fingerprint(live["junctions"])==verified["after_junction_sha256"],
            "residual_junction_baseline_drift")
    earlier=state["category_additions_preview"]["live_hashes"]
    require(all(fingerprint(live[k])==earlier[k] for k in ("articles","taxonomy","gallery")),
            "residual_nonjunction_baseline_drift")
    articles=indexed(live["articles"],"residual_article_duplicate")
    b=state["historical_category_junctions"]
    historical,_=ctx.private.read(b["path"],b["sha"])
    valid,known,bad,absent=classify_junctions(live["junctions"],set(articles),{r["id"] for r in live["taxonomy"]},historical)
    pairs=[(r["article_id"],r["article_category_id"]) for r in valid]
    require(len(known)==411 and not bad and not absent and len(pairs)==len(set(pairs)),
            "residual_junction_integrity")
    rels=collections.defaultdict(list)
    for r in valid: rels[r["article_id"]].append(r)
    for r in rows:
        require(r["id"] in articles and snapshot(articles[r["id"]])==r["snapshot"]
                and rels[r["id"]]==r["before_relations"],"residual_article_drift")

def verify_removals(before,after,removes):
    old=indexed(before,"residual_delete_before_duplicate")
    ids={r["id"] for r in removes}
    require(len(ids)==len(removes) and all(old.get(r["id"])==r for r in removes),
            "residual_delete_exact_id")
    actual=indexed(after,"residual_delete_after_duplicate")
    require(actual=={i:r for i,r in old.items() if i not in ids},"residual_delete_readback")

def check_targets(rows,junctions):
    byarticle=collections.defaultdict(list)
    for j in junctions: byarticle[j["article_id"]].append(j["article_category_id"])
    for r in rows:
        require(sorted(byarticle[r["id"]])==r["target_ids"],"residual_target_readback")

def preview(ctx,spec,report,classify_junctions):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","operation","plan"},"residual_preview_spec")
    state=ctx.state["stages"]["0160"]
    rows=load_plan(ctx,state,spec["plan"])
    api=Directus(ctx.url,ctx.token)
    live=read_all(api)
    validate_live(ctx,state,live,rows,classify_junctions)
    require(read_all(api)==live,"residual_preview_concurrent_drift")
    changes=[r for r in rows if r["changed"]]
    journals=write_batches(ctx,rows,"category-residual-preview")
    report.update(operation=PREVIEW,plan=spec["plan"],scope_count=133,change_count=99,
                  addition_count=126,removal_count=17,draft_change_count=14,
                  ready_ids=[r["id"] for r in changes],legal_reference_ids=sorted(LEGAL),
                  unchanged_ids=[r["id"] for r in rows if not r["changed"] and r["id"] not in LEGAL],
                  journal_count=journals,live_hashes=hashes(live),taxonomy=live["taxonomy"],
                  legal_page=live["legal_page"],article_count=len(live["articles"]),
                  junction_count=len(live["junctions"]),articles_modified=0,category_relations_added=0,
                  category_relations_removed=0,categories_created=0,documents_modified=0,
                  files_uploaded=0,file_records_deleted=0,write_authorized=False)
    print("0160 residual preview: 99 changes, 126 additions, 17 removals",flush=True)
    return True

def apply(ctx,spec,report,classify_junctions):
    require(ctx.mode=="apply" and set(spec)=={"stage","mode","state_sha","operation","preview","approval"},
            "residual_apply_spec")
    state=ctx.state["stages"]["0160"]
    prev=state["category_residual_preview"]
    require(spec["preview"]==pin(prev) and prev["status"]=="verified","residual_preview_binding")
    approval={"operation":APPLY,"preview_sha":prev["sha"],"change_count":99,"addition_count":126,"removal_count":17}
    require(spec["approval"]==approval==state.get("category_residual_apply_approval"),"residual_approval_required")
    proof,_=ctx.private.read(prev["path"],prev["sha"])
    require(proof["status"]=="ok" and proof["mode"]=="preview" and proof["operation"]==PREVIEW
            and proof["directus_write"] is False and proof["checks"]==EXPECTED_CHECKS
            and proof["change_count"]==99 and proof["addition_count"]==126 and proof["removal_count"]==17,
            "residual_preview_unverified")
    rows=load_plan(ctx,state,proof["plan"])
    exact=[]
    require(len(prev["journals"])==proof["journal_count"],"residual_preview_journals")
    for j in prev["journals"]:
        data,_=ctx.private.read(j["path"],j["sha"])
        exact.extend(data["rows"])
    changes=[r for r in rows if r["changed"]]
    require(exact==rows and proof["ready_ids"]==[r["id"] for r in changes],"residual_preview_exact_rows")
    api=Directus(ctx.url,ctx.token)
    live=read_all(api)
    validate_live(ctx,state,live,rows,classify_junctions)
    require(hashes(live)==proof["live_hashes"] and read_all(api)==live,"residual_apply_drift")
    ctx.private.read("migration/state.json",spec["state_sha"])
    guard="migration/guards/0160/category-residual-"+prev["sha"]+".json"
    ctx.private.write(guard,{"operation":APPLY,"run_root":ctx.root,"preview":spec["preview"],"approval":approval})
    report.update(operation=APPLY,guard=guard,preview=spec["preview"],approval=approval,
                  scope_count=99,category_relations_added=0,category_relations_removed=0,categories_created=0,
                  articles_modified=0,documents_modified=0,files_uploaded=0,file_records_deleted=0,
                  write_attempted=False,verified_ids=[],results=[])
    expected=live["junctions"]
    def check(current):
        require(all(current[k]==live[k] for k in live if k!="junctions"),"residual_nonjunction_changed")
    for offset in range(0,len(changes),25):
        chunk=changes[offset:offset+25]
        adds=[a for r in chunk for a in r["additions"]]
        removes=[j for r in chunk for j in r["removals"]]
        stem=ctx.root+"/journals/category-residual-"+str(offset//25+1).zfill(2)
        ctx.private.read("migration/state.json",spec["state_sha"])
        current=read_all(api)
        check(current)
        require(current["junctions"]==expected,"residual_prewrite_drift")
        ctx.private.write(stem+"-intent.json",{"rows":chunk,"additions":adds,"removals":removes,
                                                "before_junction_sha256":fingerprint(expected)})
        created=[]
        if adds:
            report["directus_write"]=True
            report["write_attempted"]=True
            single_request(lambda **kw:api.auth.session.post(api.base+COLL,**kw),"residual_post",json=adds)
            after=read_all(api)
            check(after)
            created=verify_batch(expected,after["junctions"],adds)
            expected=after["junctions"]
        # Verify additions before removing any old category; never leave an article without target.
        if removes:
            target_by_id={r["id"]:set(r["target_ids"]) for r in chunk}
            for r in chunk:
                available={j["article_category_id"] for j in expected if j["article_id"]==r["id"]}
                require(target_by_id[r["id"]] and target_by_id[r["id"]]<=available,"residual_target_not_present")
            ctx.private.read("migration/state.json",spec["state_sha"])
            current=read_all(api)
            check(current)
            require(current["junctions"]==expected,"residual_predelete_drift")
            ctx.private.write(stem+"-delete-intent.json",{"created_relations":created,"exact_removals":removes,
                                                           "before_junction_sha256":fingerprint(expected)})
            for j in removes:
                report["directus_write"]=True
                report["write_attempted"]=True
                single_request(lambda **kw:api.auth.session.delete(api.base+COLL+"/"+str(j["id"]),**kw),"residual_delete")
            after=read_all(api)
            check(after)
            verify_removals(expected,after["junctions"],removes)
            expected=after["junctions"]
        check_targets(chunk,expected)
        v={"state":"verified","ids":[r["id"] for r in chunk],"created_relations":created,
           "removed_relations":removes,"intent":stem+"-intent.json","after_junction_sha256":fingerprint(expected)}
        jp=stem+"-verified.json"
        jsha=ctx.private.write(jp,v)
        report["category_relations_added"]+=len(created)
        report["category_relations_removed"]+=len(removes)
        report["verified_ids"].extend(v["ids"])
        report["results"].append({"ids":v["ids"],"added":len(created),"removed":len(removes),"journal":{"path":jp,"sha":jsha}})
        print("0160 residual verified: "+str(len(report["verified_ids"]))+"/99",flush=True)
    check_targets(rows,expected)
    require(report["category_relations_added"]==126 and report["category_relations_removed"]==17
            and len(report["verified_ids"])==99 and read_all(api)==dict(live,junctions=expected),
            "residual_global_readback")
    report.update(article_count=len(live["articles"]),junction_count_before=len(live["junctions"]),
                  junction_count_after=len(expected),global_readback_completed=True,legal_reference_ids=sorted(LEGAL),
                  scope_limitations=["Only exact junction creates and deletes; additions verified before removal.",
                                     "Legal page, article fields and statuses, gallery and taxonomy unchanged.",
                                     "No automatic retry; reconcile any uncertain operation."])
    return True

def run(ctx,spec,report,classify_junctions):
    require(spec["stage"]=="0160" and spec["mode"]==ctx.mode,"residual_mode")
    if spec["operation"]==PREVIEW:return preview(ctx,spec,report,classify_junctions)
    require(spec["operation"]==APPLY,"residual_operation")
    return apply(ctx,spec,report,classify_junctions)
