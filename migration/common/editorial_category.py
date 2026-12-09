"""Read-only, SHA-bound category proposal preview. No Directus mutation."""
import collections
from migration.common.runtime import require
from migration.common.storage import Directus, sha
from migration.common.editorial_source import write_batches

EXISTING = {"events": 1, "activity": 2, "partners": 3, "memorial": 4}
NEW = {"general-news": "Новости", "legal-support": "Правовая поддержка"}
ALLOWED = set(EXISTING) | set(NEW)
ARTICLE_FIELDS = "id,status,title,alias,date,updated_at,text,leader_text,announce_text,image,hidden"
TAXONOMY_FIELDS = "id,title,alias,status,sort,not_news"
JUNCTION_FIELDS = "id,article_id,article_category_id,sort"

def pin(row):
    return {k: row[k] for k in ("path", "sha")}

def digest(value):
    return sha((value or "").encode())

def indexed(rows, label):
    out = {r["id"]: r for r in rows}
    require(len(out) == len(rows), label)
    return out

def taxonomy(rows):
    byid = indexed(rows, "duplicate_category_id")
    resolved, blockers, new = {}, [], {}
    for key, cid in EXISTING.items():
        r = byid.get(cid)
        if not r or r["alias"] != key or r["status"] != "published":
            blockers.append("existing_category_missing_or_changed:" + key)
        elif key == "events" and (r["title"] != "Мероприятия" or r["not_news"] is not False):
            blockers.append("events_title_or_flag_changed")
        else:
            resolved[key] = cid
    concert = byid.get(6)
    if concert and concert["status"] == "published":
        blockers.append("concerts_still_published")
    for key, title in NEW.items():
        matches = [r for r in rows if r["alias"] == key or r["title"] == title]
        exact = [r for r in matches if r["alias"] == key and r["title"] == title and r["status"] == "published"]
        if len(matches) == len(exact) == 1:
            resolved[key] = exact[0]["id"]
            new[key] = {"state": "existing_exact_match", "record": exact[0]}
        else:
            new[key] = {"state": "missing" if not matches else "ambiguous_or_inactive",
                        "title": title, "proposed_alias": key, "matches": matches,
                        "not_news": None, "creation_authorized": False}
    require(len(set(resolved.values())) == len(resolved), "category_resolution_collision")
    return resolved, blockers, new

def load_plans(ctx, spec, state):
    review = state["category_full_review"]
    require(review["status"] == "editorial_proposal_complete_live_preview_pending"
            and review["reviewed_count"] == review["scope_count"] == 485
            and review["remaining_review_count"] == 0, "category_review_incomplete")
    require(spec["plans"] == [pin(p) for p in review["batches"]], "category_plan_binding")
    source = pin(state["source_comparison"])
    require(spec["source_comparison"] == source, "category_source_binding")
    report, _ = ctx.private.read(source["path"], source["sha"])
    require(report["status"] == "ok" and report["directus_write"] is False
            and report["editorial_scope_count"] == 485, "category_source_unverified")
    old = {}
    for p in state["inventory"]["journals"]:
        j, _ = ctx.private.read(p["path"], p["sha"])
        for r in j["rows"]:
            require(r["id"] not in old, "duplicate_category_inventory")
            old[r["id"]] = r
    source_pins = {p["path"]: p["sha"] for p in state["source_comparison"]["journals"]}
    proposals = {}
    for p, b in zip(spec["plans"], review["batches"]):
        plan, _ = ctx.private.read(p["path"], p["sha"])
        require(plan["schema_version"] == 1 and plan["stage"] == "0160"
                and plan["status"] == "editorial_proposal_only"
                and plan["directus_write"] is False and plan["source_report"] == source
                and plan["scope_count"] == b["count"] == len(plan["rows"]), "category_plan_invalid")
        for r in plan["rows"]:
            aid = r["id"]
            require(aid in old and aid not in proposals and r["historical_inventory"] == old[aid],
                    "category_plan_inventory_mismatch")
            require(r["wp_id"] == old[aid]["wp_id"] and r["title"] == old[aid]["title"]
                    and r["status"] == old[aid]["status"]
                    and r["historical_category_ids"] == old[aid]["category_ids"], "category_plan_identity_mismatch")
            j = r["source_journal"]
            require(source_pins.get(j["path"]) == j["sha"], "category_source_journal_binding")
            keys = r["proposed_category_keys"]
            require(keys and len(keys) == len(set(keys)) and set(keys) <= ALLOWED
                    and sorted(r["proposed_existing_ids"]) == sorted(EXISTING[k] for k in keys if k in EXISTING),
                    "category_plan_keys_invalid")
            proposals[aid] = r
    require(len(proposals) == len(old) == 485 and set(proposals) == set(old)
            and not set(old) & (set(report["protected_ids"]) | set(report["deferred_duplicate_ids"])),
            "category_scope_mismatch")
    return proposals, report

def restored_body_hashes(ctx, state):
    wanted = set(state["summary_drafts"]["body_restoration_ids"])
    result = {}
    # Only the first verified apply restored prose; all later batches are summary-only.
    first = state["summary_apply_history"][0]
    r, _ = ctx.private.read(first["path"], first["sha"])
    require(r["status"] == "ok" and r["directus_write"] is True
            and set(r["body_restoration_ids"]) == wanted, "category_restore_proof_mismatch")
    for item in r["results"]:
        if item["id"] in wanted:
            j = item["journal"]
            v, _ = ctx.private.read(j["path"], j["sha"])
            require(item["state"] == v["state"] == "editorial_verified"
                    and v["id"] == item["id"] and v["after"]["id"] == item["id"]
                    and "text" in item["changed_fields"], "category_restore_journal_mismatch")
            result[item["id"]] = digest(v["after"]["text"])
    require(set(result) == wanted, "category_restore_scope_mismatch")
    return result

def preview_row(plan, live, relations, resolved, blockers, body_hash, duplicate_pairs):
    aid = plan["id"]
    old = plan["historical_inventory"]
    before_ids = sorted({r["article_category_id"] for r in relations})
    keys = plan["proposed_category_keys"]
    unresolved = sorted(k for k in keys if k not in resolved)
    target = sorted(resolved[k] for k in keys if k in resolved)
    additions = [{"article_id": aid, "article_category_id": cid} for cid in target if cid not in before_ids]
    removals = [r for r in relations if r["article_category_id"] not in target]
    # Unresolved categories must not cause an apparent deletion of a potentially matching relation.
    if unresolved:
        removals = [r for r in removals if r["article_category_id"] == 6]
    drift = [k for k in ("id","status","title","alias","date") if live[k] != old[k]]
    if digest(live["text"]) != body_hash:
        drift.append("body_sha256")
    if before_ids != sorted(old["category_ids"]):
        drift.append("category_ids")
    flags = list(plan["review_flags"])
    reasons = list(blockers)
    if unresolved: reasons.append("unresolved_category")
    if drift: reasons.append("historical_drift")
    if duplicate_pairs: reasons.append("duplicate_category_pair")
    if live["status"] != "published": reasons.append("nonpublished_review")
    if any(r["article_category_id"] != 6 for r in removals): reasons.append("active_removal_review")
    if flags: reasons.append("editorial_flags_review")
    changes = bool(additions or removals or unresolved)
    state = "review_required" if reasons else ("preview_candidate" if changes else "unchanged")
    snapshot = {k: live[k] for k in ("id","status","title","alias","date","updated_at","image","hidden")}
    snapshot.update(body_sha256=digest(live["text"]), leader_sha256=digest(live["leader_text"]),
                    announce_sha256=digest(live["announce_text"]))
    return {"id": aid, "wp_id": plan["wp_id"], "title": live["title"], "state": state,
            "source_journal": plan["source_journal"], "live_snapshot": snapshot,
            "before_relations": relations, "before_category_ids": before_ids,
            "proposed_category_keys": keys, "resolved_target_ids": target,
            "unresolved_keys": unresolved, "proposed_additions": additions,
            "proposed_removals": removals, "historical_drift": drift,
            "review_flags": flags, "review_note": plan["review_note"],
            "blocking_reasons": sorted(set(reasons)), "write_authorized": False}

def run(ctx, spec, report, classify_junctions):
    require(ctx.mode == "preview" and set(spec) == {"stage","mode","state_sha","operation","plans","source_comparison"}
            and spec["stage"] == "0160" and spec["mode"] == "preview"
            and spec["operation"] == "category_preview", "invalid_category_preview_spec")
    state = ctx.state["stages"]["0160"]
    plans, source = load_plans(ctx, spec, state)
    restored = restored_body_hashes(ctx, state)
    api = Directus(ctx.url, ctx.token)
    articles = api.many("/items/article", ARTICLE_FIELDS)
    live = indexed(articles, "duplicate_live_article_id")
    expected = set(plans) | set(source["protected_ids"]) | set(source["deferred_duplicate_ids"])
    missing = sorted(expected - set(live))
    extra = sorted(set(live) - expected)
    report.update(missing_historical_article_ids=missing, newly_unmapped_protected_ids=extra)
    require(not missing, "category_live_scope_missing")
    categories = api.many("/items/article_category", TAXONOMY_FIELDS)
    resolved, blockers, new = taxonomy(categories)
    junctions = api.many("/items/article_article_category", JUNCTION_FIELDS)
    b = state["historical_category_junctions"]
    baseline, _ = ctx.private.read(b["path"], b["sha"])
    require(len(baseline) == 872 and sum(r["article_id"] is None for r in baseline) == 411,
            "category_baseline_scope")
    valid, known, bad, absent = classify_junctions(junctions, set(live), {r["id"] for r in categories}, baseline)
    byarticle = collections.defaultdict(list)
    pairs = collections.Counter((r["article_id"], r["article_category_id"]) for r in valid)
    duplicate_pairs = [{"article_id": a, "category_id": c, "count": n} for (a,c),n in sorted(pairs.items()) if n > 1]
    for r in valid: byarticle[r["article_id"]].append(r)
    ctx.private.write(ctx.root + "/journals/category-diagnostics.json",
        {"taxonomy": categories, "resolved": resolved, "new_categories": new, "taxonomy_blockers": blockers,
         "historical_null_parent_rows": known, "unexpected_invalid_rows": bad,
         "historical_null_parent_ids_not_matched": absent, "duplicate_pairs": duplicate_pairs,
         "protected_ids": sorted(set(source["protected_ids"]) | set(extra)),
         "deferred_duplicate_ids": source["deferred_duplicate_ids"], "deletion_authorized": False})
    report.update(category_taxonomy=categories, resolved_category_ids=resolved, proposed_new_categories=new,
                  taxonomy_blockers=blockers, category_junction_count=len(junctions),
                  historical_null_parent_count=len(known), unexpected_invalid_count=len(bad),
                  duplicate_pair_count=len(duplicate_pairs))
    require(not bad, "unexpected_orphaned_category_relation")
    duplicates = {r["article_id"] for r in duplicate_pairs}
    rows = []
    for aid, p in sorted(plans.items()):
        rows.append(preview_row(p, live[aid], byarticle[aid], resolved, blockers,
                    restored.get(aid, p["historical_inventory"]["body_sha256"]), aid in duplicates))
    # Detect concurrent changes during this preview. No mutation even on success.
    require(api.many("/items/article_category", TAXONOMY_FIELDS) == categories
            and api.many("/items/article_article_category", JUNCTION_FIELDS) == junctions
            and api.many("/items/article", ARTICLE_FIELDS) == articles, "category_preview_concurrent_drift")
    n = write_batches(ctx, rows, "category-preview")
    counts = collections.Counter(r["state"] for r in rows)
    report.update(scope_count=len(rows), article_count=len(articles), counts=dict(counts),
                  proposed_additions=sum(len(r["proposed_additions"]) for r in rows),
                  proposed_removals=sum(len(r["proposed_removals"]) for r in rows),
                  unresolved_category_ids=[r["id"] for r in rows if r["unresolved_keys"]],
                  drift_ids=[r["id"] for r in rows if r["historical_drift"]],
                  preview_candidate_ids=[r["id"] for r in rows if r["state"]=="preview_candidate"],
                  review_ids=[r["id"] for r in rows if r["state"]=="review_required"],
                  current_draft_ids=[r["id"] for r in rows if r["live_snapshot"]["status"]=="draft"],
                  journal_count=n, articles_modified=0, category_relations_added=0, category_relations_removed=0,
                  categories_created=0, files_uploaded=0, file_records_deleted=0, documents_modified=0,
                  ready_ids=[], scope_limitations=["Read-only; proposed junction removals are not authorized.",
                      "Historical summary hashes are stale after verified summary applies; fresh snapshots are recorded.",
                      "New category IDs and not_news policy require separate decisions. No history move, status or route changes."])
    print("0160 category preview: " + str(len(rows)) + " records", flush=True)
    return True
