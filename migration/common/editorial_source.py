"""0160 source comparison: read-only editorial evidence, never an apply or text generator."""
import collections
import difflib
import json
import re
import unicodedata
from html.parser import HTMLParser
from urllib.parse import urlsplit, parse_qs
from migration.common.runtime import require, HEX40, safe_path, encode, EDITORIAL_JOURNAL_MAX
from migration.common.storage import Directus, Client, private_bytes, blob_sha, sha, FIELDS, StorageError
from migration.common.duplicate_supplement import Content, ids_from
from migration.pipeline import verify_proof

SUMMARY_POLICY = {"format":"one concise original semantic summary, identical in leader_text and announce_text",
                  "generation":"editorial drafting from verified source/current evidence; no prefix extraction or automatic truncation",
                  "existing":"preserve nonblank fields until reviewed; identical existing fields may be retained",
                  "media_only":"use only supported title/media facts; no invented event details",
                  "write_authorized":False}
YT = re.compile(r"[A-Za-z0-9_-]{11}")

def youtube_id(value):
    try:
        u=urlsplit(value.strip())
        host=(u.hostname or "").lower()
        if host in ("youtu.be","www.youtu.be"):
            v=u.path.strip("/").split("/")[0]
        elif host in ("youtube.com","www.youtube.com","m.youtube.com","youtube-nocookie.com","www.youtube-nocookie.com"):
            parts=u.path.strip("/").split("/")
            v=parts[1] if len(parts)>1 and parts[0] in ("embed","shorts","live") else parse_qs(u.query).get("v",[""])[0]
        else:
            return None
        return v if YT.fullmatch(v) else None
    except ValueError:
        return None

class Media(HTMLParser):
    def __init__(self, body):
        super().__init__(convert_charrefs=True)
        self.items=[]
        self.feed(body or "")
        self.close()
    def handle_starttag(self, tag, attrs):
        if tag in ("img","video","audio","iframe","embed","source","object"):
            a=dict(attrs)
            self.items.append({"tag":tag,"url":a.get("src") or a.get("data-src") or a.get("data") or "",
                               "alt":a.get("alt") or ""})

def prose(value):
    return " ".join(Content(value or "").visible().replace("\u200b","").replace("\ufeff","").split())

def embed_ids(body, media):
    candidates=[x["url"] for x in media]
    candidates += Content(body or "").links
    candidates += re.findall(r"https?://[^\s<>\"']+",prose(body))
    return sorted({v for x in candidates if (v:=youtube_id(x))})

def compare_text(source, current, merged=False):
    a,b=prose(source),prose(current)
    left,right=Media(source).items,Media(current).items
    ya,yb=embed_ids(source,left),embed_ids(current,right)
    if merged:
        status="merged_content_preserve"
    elif a==b:
        status="same_visible_text" if a else "both_no_prose"
    elif ya and ya==yb and (youtube_id(a) or not a):
        status="embed_rendering_review"
    elif not a:
        status="current_prose_added_review"
    elif not b:
        status="source_prose_missing_review"
    else:
        status="visible_text_difference_review"
    changes=[]
    similarity=1.0 if a==b else None
    if a!=b and status not in ("merged_content_preserve","embed_rendering_review"):
        aw,bw=a.split(),b.split()
        if max(len(aw),len(bw))<=20000:
            sm=difflib.SequenceMatcher(None,aw,bw,autojunk=True)
            similarity=round(sm.ratio(),6)
            changes=[{"op":op,"source_words":j-i,"current_words":l-k,
                      "source_sample":" ".join(aw[i:j])[:400],"current_sample":" ".join(bw[k:l])[:400]}
                     for op,i,j,k,l in sm.get_opcodes() if op!="equal"][:30]
    return {"classification":status,"source_visible":a,"current_visible":b,
            "source_chars":len(a),"current_chars":len(b),"similarity":similarity,
            "source_media":left,"current_media":right,"source_youtube_ids":ya,"current_youtube_ids":yb,
            "change_samples":changes}

def summary_state(lead, announce):
    a,b=prose(lead),prose(announce)
    if not a and not b:
        return "draft_shared_summary"
    if a and b and a==b:
        return "existing_equal_review"
    return "existing_editorial_summary_review"

def raw_source(private, commit, pin):
    require(isinstance(pin,dict) and set(pin)=={"path","sha"} and HEX40.fullmatch(pin["sha"]),"invalid_source_pin")
    raw=private_bytes(Client(private.token),commit,safe_path(pin["path"]),cap=8*1024*1024)
    require(blob_sha(raw)==pin["sha"],"source_blob_sha_mismatch")
    return json.loads(raw)

def write_batches(ctx, rows, prefix):
    batch=[]; count=0
    for row in rows:
        # Larger exact summary previews are isolated in single-row journals.
        limit = EDITORIAL_JOURNAL_MAX if prefix=="summary-preview" else 650000
        require(len(encode({"rows":[row]}))<=limit,"editorial_row_too_large")
        if batch and (len(batch)>=25 or len(encode({"rows":batch+[row]}))>650000):
            count+=1
            ctx.private.write(ctx.root+"/journals/"+prefix+"-"+str(count).zfill(2)+".json",{"rows":batch})
            batch=[]
        batch.append(row)
    if batch:
        count+=1
        ctx.private.write(ctx.root+"/journals/"+prefix+"-"+str(count).zfill(2)+".json",{"rows":batch})
    return count

def run(ctx,spec,report,classify,classify_junctions):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","operation","source_commit","source_evidence","inventory","summary_policy"} and spec["operation"]=="source_comparison","invalid_source_comparison_spec")
    require(spec["summary_policy"]=="shared_semantic_summary","invalid_summary_policy")
    state=ctx.state["stages"]["0160"]
    require(state["status"]=="editorial_inventory_verified","invalid_editorial_state")
    ep={k:state["source_evidence"][k] for k in ("path","sha")}
    ip={k:state["inventory"][k] for k in ("path","sha")}
    require(spec["source_evidence"]==ep and spec["inventory"]==ip,"editorial_evidence_binding")
    evidence,_=ctx.private.read(ep["path"],ep["sha"])
    inventory,_=ctx.private.read(ip["path"],ip["sha"])
    require(evidence["inventory"]==ip and evidence["source"]==state["source_evidence"]["wordpress_source"] and inventory["status"]=="ok" and inventory["directus_write"] is False,"source_evidence_mismatch")
    source=raw_source(ctx.private,spec["source_commit"],evidence["source"])
    require(isinstance(source,list) and len(source)==487 and len({r["wp_id"] for r in source})==487,"source_scope_mismatch")
    wp={r["wp_id"]:r for r in source}
    mapping,_=ctx.private.read(evidence["mapping"]["path"],evidence["mapping"]["sha"])
    mapped={r["article_id"]:r for r in mapping["mapping"]}
    require(len(mapped)==487 and {r["wp_id"] for r in mapped.values()}==set(wp),"source_mapping_mismatch")
    proof=verify_proof(ctx.private,ctx.state["stages"]["0150"]["proof"])
    excluded=set(proof["remaining_duplicate_ids"])
    protected=set(mapping["protected_ids"])
    consolidated={r["ids"][0] for r in proof["results"]}
    scope=set(mapped)-excluded
    require(len(scope)==485 and len(protected)==18 and len(excluded)==len(consolidated)==5 and not (protected&set(mapped) or excluded&protected or excluded&consolidated),"invalid_comparison_scope")
    old={}
    for pin in state["inventory"]["journals"]:
        journal,_=ctx.private.read(pin["path"],pin["sha"])
        for row in journal["rows"]:
            require(row["id"] not in old,"duplicate_inventory_id")
            old[row["id"]]=row
    ev={r["id"]:r for r in evidence["rows"]}
    require(set(old)==set(ev)==scope and len(evidence["rows"])==485,"inventory_scope_mismatch")
    require(all(old[i]["wp_id"]==ev[i]["wp_id"]==mapped[i]["wp_id"] for i in scope),"inventory_mapping_mismatch")
    api=Directus(ctx.url,ctx.token)
    rows=api.many("/items/article","id,status,title,alias,date,updated_at,text,leader_text,announce_text,image,hidden")
    byid={r["id"]:r for r in rows}
    require(len(byid)==len(rows) and set(byid)==set(mapped)|protected|excluded,"live_article_scope_drift")
    categories=api.many("/items/article_category","id,title,alias,status")
    cats=api.many("/items/article_article_category","id,article_id,article_category_id,sort")
    pin=state["historical_category_junctions"]
    baseline,_=ctx.private.read(pin["path"],pin["sha"])
    valid,known,bad,absent=classify_junctions(cats,set(byid),{r["id"] for r in categories},baseline)
    ctx.private.write(ctx.root+"/journals/category-diagnostics.json",{"known":known,"unexpected":bad,"absent":absent,"taxonomy":categories})
    require(not bad,"unexpected_orphaned_category_relation")
    rel=collections.defaultdict(set)
    for row in valid: rel[row["article_id"]].add(row["article_category_id"])
    gal=collections.defaultdict(list)
    for row in api.many("/items/article_files","id,article_id,directus_files_id"):
        gal[row["article_id"]].append(row)
    files={r["id"]:r for r in api.many("/files",FIELDS)}
    drift=[]
    for aid in sorted(scope):
        new=classify(byid[aid],mapped[aid],sorted(rel[aid]),aid in consolidated)
        if new!=old[aid]:
            drift.append({"id":aid,"changed_keys":sorted(k for k in set(new)|set(old[aid]) if new.get(k)!=old[aid].get(k))})
    if drift:
        ctx.private.write(ctx.root+"/journals/inventory-drift.json",{"rows":drift})
        report["inventory_drift_count"]=len(drift)
        require(False,"editorial_inventory_drift")
    # Never fetch remote arbitrary URLs or claim that equal image counts establish identity.
    asset_cache={}
    def check_asset(uid,published):
        key=(uid,published)
        if key not in asset_cache:
            f=files.get(uid)
            result={"id":uid,"state":"missing_file_record"}
            if f:
                result["file"]=f
                if int(f.get("filesize") or 0)>16*1024*1024:
                    result["state"]="size_limit_review"
                else:
                    try:
                        status,mime,raw=api.asset(uid)
                        require(status==200 and mime==f["type"] and len(raw)==int(f["filesize"]),"asset_metadata_mismatch")
                        result.update(state="auth_verified",sha256=sha(raw))
                        if published:
                            st,mt,public=api.asset(uid,public=True)
                            result.update(public_status=st,public_sha_match=st==200 and mt==mime and sha(public)==sha(raw))
                            result["state"]="public_verified" if result["public_sha_match"] else "public_access_review"
                    except (StorageError,ValueError,TypeError) as exc:
                        result.update(state="asset_read_review",reason=type(exc).__name__)
                    except Exception as exc:
                        # Runtime require errors have fixed safe reasons.
                        from migration.common.runtime import MigrationError
                        if not isinstance(exc,MigrationError): raise
                        result.update(state="asset_read_review",reason=str(exc))
            asset_cache[key]=result
        return asset_cache[key]
    results=[]
    for aid in sorted(scope):
        live=byid[aid]; src=wp[mapped[aid]["wp_id"]]; prev=old[aid]; evr=ev[aid]
        compare=compare_text(src.get("text"),live.get("text"),aid in consolidated)
        current_media=compare["current_media"]
        gallery=gal[aid]
        media_ids=ids_from([m["url"] for m in current_media])
        image_ids=sorted(set(ids_from([m["url"] for m in current_media if m["tag"]=="img"])+[r["directus_files_id"] for r in gallery if r["directus_files_id"]]))
        candidates=[{"id":u,"file":files.get(u)} for u in image_ids if files.get(u,{}).get("type","").startswith("image/")]
        all_ids=sorted(set(media_ids+[r["directus_files_id"] for r in gallery if r["directus_files_id"]]+([live["image"]] if live["image"] else [])))
        media_only=evr.get("source_only_content_kind")
        checks=[check_asset(u,live["status"]=="published") for u in all_ids] if media_only else []
        title_same=prose(src.get("title"))==prose(live.get("title"))
        result={"id":aid,"wp_id":src["wp_id"],"status":live["status"],"alias":live["alias"],
                "inventory":prev,"source_title":src.get("title"),"current_title":live.get("title"),
                "title_same":title_same,"source_date":src.get("date"),"current_date":live.get("date"),
                "date_same":src.get("date")==live.get("date"),"source_categories":src.get("categories",[]),
                "current_category_ids":prev["category_ids"],"source_excerpt":src.get("excerpt") or "",
                "current_lead":live.get("leader_text"),"current_announce":live.get("announce_text"),
                "summary_state":summary_state(live.get("leader_text"),live.get("announce_text")),
                "source_only_content_kind":media_only,"source_featured_path":src.get("featured_path"),
                "source_inline_images":src.get("images",[]),"source_attached_images":src.get("attached_images",[]),
                "current_cover":live.get("image"),"current_gallery":gallery,
                "same_article_cover_candidates":candidates if not live.get("image") else [],
                "media_only_asset_checks":checks,"comparison":compare}
        results.append(result)
    report.update(editorial_scope_count=len(results),inventory_drift_count=0,article_count=len(rows),protected_ids=sorted(protected),
                  deferred_duplicate_ids=sorted(excluded),consolidated_ids=sorted(consolidated),
                  source=evidence["source"],source_commit=spec["source_commit"],source_evidence=ep,inventory=ip,
                  comparison_counts=dict(collections.Counter(r["comparison"]["classification"] for r in results)),
                  summary_counts=dict(collections.Counter(r["summary_state"] for r in results)),
                  current_title_diff_ids=[r["id"] for r in results if not r["title_same"]],
                  current_date_diff_ids=[r["id"] for r in results if not r["date_same"]],
                  body_review_ids=[r["id"] for r in results if r["comparison"]["classification"] not in ("same_visible_text","both_no_prose")],
                  media_only_ids=[r["id"] for r in results if r["source_only_content_kind"]],
                  cover_candidate_ids=[r["id"] for r in results if r["same_article_cover_candidates"]],
                  category_missing_ids=[r["id"] for r in results if not r["current_category_ids"]],
                  category_taxonomy=categories,category_junction_count=len(cats),historical_null_parent_count=len(known),
                  summary_policy=SUMMARY_POLICY,media_only_asset_counts=dict(collections.Counter(x["state"] for x in asset_cache.values())),
                  journal_count=write_batches(ctx,results,"source-comparison"),articles_modified=0,documents_modified=0,
                  file_records_deleted=0,files_uploaded=0,ready_ids=[],
                  scope_limitations=["Text comparison normalizes visible whitespace and markup; differences require editorial judgment.",
                                     "Media-only Directus assets checked for bytes and access, not identity to original WordPress bytes. External embeds not fetched.",
                                     "Cover candidates are existing same-article image records, not approved cover selections.",
                                     "No generated summaries yet, no taxonomy or production changes."])
    print("0160 source comparison reviewed: "+str(len(results))+" records",flush=True)
    return True
