"""0160: read-only inventory of editorial gaps, protected records and historic discrepancies."""
import collections
import html
from migration.common.runtime import require
from migration.common.storage import Directus, sha
from migration.common.duplicate_supplement import Content
from migration.pipeline import verify_proof

def visible(value):
    return Content(value or "").visible().strip()

def blank(value):
    return not visible(value).replace("\u200b","").replace("\ufeff","").strip()

def classify_junctions(rows, article_ids, category_ids, historical):
    """Only exact pre-existing null-parent rows may be isolated, never silently discarded."""
    require(len({r["id"] for r in rows})==len(rows), "duplicate_category_junction_id")
    require(len({r["id"] for r in historical})==len(historical), "duplicate_baseline_junction_id")
    baseline={r["id"]:r for r in historical if r["article_id"] is None}
    known=[]
    unexpected=[]
    valid=[]
    for r in rows:
        if r["article_id"] in article_ids and r["article_category_id"] in category_ids:
            valid.append(r)
        elif r["article_id"] is None and r["article_category_id"] in category_ids and baseline.get(r["id"])==r:
            known.append(r)
        else:
            unexpected.append({"row":r,"missing_article":r["article_id"] not in article_ids,"missing_category":r["article_category_id"] not in category_ids,"baseline_row":baseline.get(r["id"])})
    return valid,known,unexpected,sorted(set(baseline)-{r["id"] for r in known})

def classify(row,historical,category_ids,consolidated):
    text=row.get("text") or ""
    body=visible(text)
    old_flags=historical["flags"]
    issues=[]
    if blank(row.get("leader_text")): issues.append("lead_blank")
    if blank(row.get("announce_text")): issues.append("announce_blank")
    if not category_ids: issues.append("categories_missing")
    if not row.get("image"): issues.append("cover_missing")
    if not body: issues.append("visible_body_empty")
    if row.get("status")=="draft": issues.append("draft_review")
    if "body_diff" in old_flags: issues.append("historical_body_diff_review")
    if "title_diff" in old_flags: issues.append("historical_title_diff_review")
    if "date_diff" in old_flags: issues.append("historical_date_diff_review")
    if consolidated: issues.append("merged_content_preserve")
    return {"id":row["id"],"wp_id":historical["wp_id"],"status":row["status"],"title":row.get("title"),"alias":row.get("alias"),"date":row.get("date"),"updated_at":row.get("updated_at"),"category_ids":category_ids,"body_sha256":sha(text.encode()),"body_visible_chars":len(body),"leader_sha256":sha((row.get("leader_text") or "").encode()),"announce_sha256":sha((row.get("announce_text") or "").encode()),"baseline_body_sha256":historical.get("baseline_body_sha256"),"source_body_sha256":historical.get("source_body_sha256"),"historical_flags":old_flags,"issues":issues}

def run(ctx,spec,report):
    if spec.get("operation") == "article_field_labels_apply":
        from migration.common.article_field_labels import apply as field_labels_apply
        return field_labels_apply(ctx,spec,report)
    if spec.get("operation") == "article_field_labels_preview":
        from migration.common.article_field_labels import run as field_labels
        return field_labels(ctx,spec,report)
    if spec.get("operation") in ("document_preview", "document_apply"):
        from migration.common.document_page import run as document_page
        return document_page(ctx, spec, report)
    if spec.get("operation") == "final_article_apply":
        from migration.common.final_article_apply import apply
        return apply(ctx,spec,report)
    if spec.get("operation") == "final_article_preview":
        from migration.common.final_article import preview
        return preview(ctx,spec,report)
    if spec.get("operation") in ("legal_html_preview", "legal_html_apply"):
        from migration.common.legal_html import run as legal_html
        return legal_html(ctx,spec,report)
    if spec.get("operation") in ("category_residual_preview","category_residual_apply"):
        from migration.common.editorial_category_residual import run as residual
        return residual(ctx,spec,report,classify_junctions)
    if spec.get("operation") in ("category_additions_preview","category_additions_apply"):
        from migration.common.editorial_category_additions import run as category_additions
        return category_additions(ctx,spec,report,classify_junctions)
    if spec.get("operation")=="category_preview":
        from migration.common.editorial_category import run as preview_categories
        return preview_categories(ctx,spec,report,classify_junctions)
    if spec.get("operation")=="summary_apply":
        from migration.common.editorial_summary_apply import apply
        return apply(ctx,spec,report)
    if spec.get("operation")=="summary_preview":
        from migration.common.editorial_summary import run as preview_summaries
        return preview_summaries(ctx,spec,report)
    if spec.get("operation")=="source_comparison":
        from migration.common.editorial_source import run as compare_source
        return compare_source(ctx,spec,report,classify,classify_junctions)
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","mapping","content_proof","category_baseline"},"invalid_editorial_spec")
    require(ctx.state["stages"]["0160"]["status"]=="preview_pending" and spec["content_proof"]==ctx.state["stages"]["0150"]["proof"],"editorial_dependency_binding")
    proof=verify_proof(ctx.private,spec["content_proof"])
    mapping,_=ctx.private.read(spec["mapping"]["path"],spec["mapping"]["sha"])
    require(len(mapping["mapping"])==487 and len(mapping["protected_ids"])==18,"mapping_scope_mismatch")
    mapped={x["article_id"]:x for x in mapping["mapping"]}
    protected=set(mapping["protected_ids"])
    excluded=set(proof["remaining_duplicate_ids"])
    consolidated={x["ids"][0] for x in proof["results"]}
    require(len(mapped)==487 and len(excluded)==len(consolidated)==5 and not (protected&set(mapped) or excluded&protected or excluded&consolidated),"invalid_editorial_scope")
    api=Directus(ctx.url,ctx.token)
    rows=api.many("/items/article","id,status,title,alias,date,updated_at,text,leader_text,announce_text,image,hidden")
    byid={r["id"]:r for r in rows}
    require(len(rows)==len(byid) and set(byid)==set(mapped)|protected|excluded,"live_article_scope_drift")
    cats=api.many("/items/article_article_category","id,article_id,article_category_id,sort")
    category_ids={r["id"] for r in api.many("/items/article_category","id")}
    pin=spec["category_baseline"]
    require(pin=={k:ctx.state["stages"]["0160"]["historical_category_junctions"][k] for k in ("path","sha")},"category_baseline_binding")
    historical,_=ctx.private.read(pin["path"],pin["sha"])
    require(isinstance(historical,list) and len(historical)==872 and sum(r["article_id"] is None for r in historical)==411,"category_baseline_scope")
    valid,known,unexpected,absent=classify_junctions(cats,set(byid),category_ids,historical)
    diagnostics={"baseline":pin,"total_live":len(cats),"valid_live":len(valid),"historical_null_parent_count":len(known),"historical_null_parent_rows":known,"unexpected_invalid_count":len(unexpected),"unexpected_invalid_rows":unexpected,"historical_null_parent_ids_not_matched":absent,"deletion_authorized":False}
    ctx.private.write(ctx.root+"/journals/category-junction-diagnostics.json",diagnostics)
    report.update(category_junction_count=len(cats),valid_category_junction_count=len(valid),historical_null_parent_count=len(known),unexpected_invalid_category_junction_count=len(unexpected),category_junction_diagnostic="journals/category-junction-diagnostics.json")
    require(not unexpected,"unexpected_orphaned_category_relation")
    rels=collections.defaultdict(set)
    for r in valid:
        rels[r["article_id"]].add(r["article_category_id"])
    for r in proof["results"]:
        current=byid[r["ids"][0]]
        expected=r["canonical_after"]
        require(all(current[k]==expected[k] for k in current),"merged_record_drift")
    inventory=[]
    for aid in sorted(set(mapped)-excluded):
        inventory.append(classify(byid[aid],mapped[aid],sorted(rels[aid]),aid in consolidated))
    counts=collections.Counter(x for row in inventory for x in row["issues"])
    historical_drafts={aid for aid,x in mapped.items() if x["status"]=="draft"}-excluded
    current_drafts={r["id"] for r in inventory if r["status"]=="draft"}
    all_issues={}
    for issue in sorted(counts):
        all_issues[issue]=[r["id"] for r in inventory if issue in r["issues"]]
    for n in range(0,len(inventory),50):
        ctx.private.write(ctx.root+"/journals/editorial-"+str(n//50+1).zfill(2)+".json",{"rows":inventory[n:n+50]})
    protected_rows=[{k:byid[aid][k] for k in ("id","status","alias","title","updated_at")} for aid in sorted(protected)]
    excluded_rows=[{k:byid[aid][k] for k in ("id","status","alias","title","updated_at")} for aid in sorted(excluded)]
    report.update(article_count=len(rows),editorial_scope_count=len(inventory),protected_ids=sorted(protected),deferred_duplicate_ids=sorted(excluded),consolidated_ids=sorted(consolidated),counts=dict(counts),issue_ids=all_issues,status_counts=dict(collections.Counter(r["status"] for r in inventory)),historical_draft_ids=sorted(historical_drafts),current_draft_ids=sorted(current_drafts),draft_status_changed_ids=sorted(historical_drafts^current_drafts),protected_records=protected_rows,deferred_duplicate_records=excluded_rows,journal_count=(len(inventory)+49)//50,articles_modified=0,file_records_deleted=0,documents_modified=0,ready_ids=[],scope_limitations=["Historical body/title/date differences are review flags, not a fresh text comparison against original WordPress content. Source text has not been restored or compared in this inventory.","No generated leads, publication, category assignment, or overwriting current editor text. Protected records and deferred duplicates excluded; merged canonicals marked preserve.","Preview does not verify redirects or close deferred retirement."])
    print("0160 editorial scope inventoried: "+str(len(inventory))+" records",flush=True)
    return True
