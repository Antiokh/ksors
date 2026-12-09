"""Exact read-only preview of reviewed article covers, title markup and source repairs."""
import html
import re
from collections import Counter
from migration.common.runtime import require, MigrationError
from migration.common.storage import Directus, StorageError, sha
from migration.common.duplicate_supplement import Content
from migration.common.editorial_source import prose, Media
from migration.common.editorial_summary_apply import article, relation_rows, normalize

ALLOWED={"image","title","leader_text","announce_text"}
EXPECTED_COUNTS={"rows":31,"covers":17,"titles":15,"summary_pairs":2,"body_proposals":2,"preserve":1,"no_cover_candidates":21}

def digest(v):
    return sha((v or "").encode())

def clean_title(t):
    require(bool(re.search(r"<[^>]+>",t)),"title_no_markup")
    n=re.sub(r"</strong>\s*<strong>"," ",t,flags=re.I)
    n=re.sub(r"<br\s*/?>"," ",n,flags=re.I)
    n=re.sub(r"</?(?:strong|em)>","",n,flags=re.I)
    n=" ".join(html.unescape(n).split())
    require(n and "<" not in n and ">" not in n,"title_unexpected_markup")
    return n

def make_patch(live,item,evidence):
    aid=item["id"]
    expected=item["expected"]
    require(live["id"]==aid==evidence["id"] and item["wp_id"]==evidence["wp_id"],"identity_mismatch")
    require(expected["title"]==evidence["current_title"] and expected["status"]==evidence["status"] and expected["body_sha256"]==evidence["inventory"]["body_sha256"],"historical_expected_mismatch")
    require(live["status"]==expected["status"] and live["title"]==expected["title"] and digest(live.get("text"))==expected["body_sha256"],"live_article_drift")
    patch=dict(item["patch"])
    require(bool(patch) and set(patch)<=ALLOWED,"patch_scope")
    if "title" in patch:
        require(patch["title"]==clean_title(live["title"]),"title_patch_mismatch")
    if "image" in patch:
        uid=patch["image"]
        require(expected["image"] is None and live["image"] is None and evidence["current_cover"] is None and live["status"]=="published","cover_not_missing_or_public")
        require(uid in {x["id"] for x in evidence["same_article_cover_candidates"]} and any(uid in m["url"] for m in Media(live["text"]).items),"cover_not_same_article")
    old=live.get("text") or ""
    if "leader_text" in patch or "announce_text" in patch:
        require(aid in (881,940) and patch["leader_text"]==patch["announce_text"] and 30<=len(patch["leader_text"])<=500 and "<" not in patch["leader_text"] and ">" not in patch["leader_text"],"summary_scope")
        for key,hashkey in (("leader_text","leader_sha256"),("announce_text","announce_sha256")):
            require(expected[hashkey]==evidence["inventory"][hashkey] and digest(live.get(key))==expected[hashkey],"summary_drift")
        require(prose(old)==evidence["comparison"]["current_visible"],"body_visible_drift")
        op=item["body_operation"]
        parsed=Content(old)
        if aid==881:
            url=op["url"]
            require(op["kind"]=="ensure_source_link" and op["only_if_absent"] is True and url.startswith("https://www.ratnidobrovoljci1218.com/") and url in evidence["comparison"]["source_visible"] and op["label"]=="Оригинал статьи на сербском языке","source_link_scope")
            if url not in parsed.links:
                new=old+'\n<p><a href="'+html.escape(url,quote=True)+'">'+html.escape(op["label"])+'</a></p>'
                require(Content(new).links==parsed.links+[url],"source_link_preservation")
                patch["text"]=new
        else:
            tail=op["text"]
            source=evidence["comparison"]["source_visible"]
            require(op["kind"]=="append_source_tail" and prose(old).endswith(op["anchor"]) and source.endswith(tail) and tail not in prose(old) and 700<=len(tail)<=740,"source_tail_scope")
            new=old+"\n<p>"+html.escape(tail,quote=False)+"</p>"
            require(prose(new)==prose(old)+" "+tail and Content(new).links==parsed.links,"source_tail_preservation")
            patch["text"]=new
        if "text" in patch:
            require(patch["text"].startswith(old) and Content(patch["text"]).media==parsed.media and Media(patch["text"]).items==Media(old).items,"body_media_preservation")
    else:
        require("body_operation" not in item,"unexpected_body_operation")
    require(all(live.get(k)!=v for k,v in patch.items()),"empty_or_redundant_patch")
    return patch

def pin(v):
    return {k:v[k] for k in ("path","sha")}

def preview(ctx,spec,report):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","operation","plan","audit"} and spec["operation"]=="final_article_preview","invalid_final_article_request")
    state=ctx.state["stages"]["0160"]
    registered=state["final_editorial_proposals"]
    require(spec["plan"]==registered["plan"] and spec["audit"]==registered["audit"],"final_article_plan_binding")
    plan,_=ctx.private.read(spec["plan"]["path"],spec["plan"]["sha"])
    audit,_=ctx.private.read(spec["audit"]["path"],spec["audit"]["sha"])
    require(plan["stage"]=="0160" and plan["directus_write"] is False and plan["counts"]==EXPECTED_COUNTS and plan["source_report"]==pin(state["source_comparison"]) and plan["cover_plan"]==pin(state["cover_review"]),"final_article_plan_invalid")
    require(audit["production_write"] is False and audit["counts"]=={"ok":69} and audit["scope"]==len(audit["rows"])==69,"cover_audit_invalid")
    audit_by_url={x["url"]:x for x in audit["rows"]}
    require(len(audit_by_url)==69,"cover_audit_duplicate")
    proof,_=ctx.private.read(plan["source_report"]["path"],plan["source_report"]["sha"])
    ids=[x["id"] for x in plan["rows"]]
    require(proof["status"]=="ok" and proof["directus_write"] is False and len(ids)==len(set(ids))==31 and not set(ids)&set(proof["protected_ids"]+proof["deferred_duplicate_ids"]),"final_article_scope")
    require(sum("image" in x["patch"] for x in plan["rows"])==17 and sum("title" in x["patch"] for x in plan["rows"])==15 and {x["id"] for x in plan["rows"] if "body_operation" in x}=={881,940},"final_article_counts")
    journal_pins={x["path"]:x["sha"] for x in state["source_comparison"]["journals"]}
    cache={}
    api=Directus(ctx.url,ctx.token)
    rels=relation_rows(api)
    report.update(operation=spec["operation"],plan=spec["plan"],audit=spec["audit"],scope_count=31,results=[],journals=[],articles_modified=0,files_uploaded=0,file_records_deleted=0)
    for item in plan["rows"]:
        aid=item["id"]
        try:
            jp=item["source_journal"]
            require(journal_pins.get(jp["path"])==jp["sha"],"source_journal_binding")
            if jp["path"] not in cache:
                raw,_=ctx.private.read(jp["path"],jp["sha"])
                cache[jp["path"]]={r["id"]:r for r in raw["rows"]}
            evidence=cache[jp["path"]][aid]
            live=normalize(article(api,aid))
            patch=make_patch(live,item,evidence)
            cover=None
            if "image" in patch:
                uid=patch["image"]
                ev=item["cover_evidence"]
                a=audit_by_url["https://sunarodnici.rs/data/assets/"+uid]
                require(all(a.get(k)==v for k,v in ev.items()),"cover_visual_evidence_mismatch")
                f=api.file(uid)
                require(f["id"]==uid and f["type"]=="image/webp" and int(f["filesize"])==ev["actual_bytes"] and f["width"]==ev["actual_width"] and f["height"]==ev["actual_height"],"live_cover_metadata_drift")
                status,mime,raw=api.asset(uid,public=True)
                require(status==200 and mime=="image/webp" and len(raw)==ev["actual_bytes"] and sha(raw)==ev["sha256"],"live_cover_bytes_drift")
                cover={"id":uid,"sha256":sha(raw),"bytes":len(raw),"mime":mime,"width":f["width"],"height":f["height"]}
            cats=[r for r in rels["article_article_category"] if r["article_id"]==aid]
            gallery=[r for r in rels["article_files"] if r["article_id"]==aid]
            require(live["categories"]==sorted(r["id"] for r in cats) and live["gallery"]==sorted(r["id"] for r in gallery),"relation_drift")
            row={"id":aid,"state":"exact_patch_preview","before":live,"patch":patch,"after_expected":dict(live,**patch),"category_relations":cats,"gallery_relations":gallery,"source_journal":jp,"cover":cover}
            path=ctx.root+"/journals/article-"+str(aid)+".json"
            digest_=ctx.private.write(path,row)
            report["journals"].append({"path":path,"sha":digest_})
            report["results"].append({"id":aid,"state":"ready","changed_fields":sorted(patch),"journal":{"path":path,"sha":digest_}})
        except (MigrationError,StorageError) as exc:
            report["results"].append({"id":aid,"state":"blocked","reason":str(exc)})
        print("0160 final article preview "+str(len(report["results"]))+"/31",flush=True)
    report["counts"]=dict(Counter(x["state"] for x in report["results"]))
    report["exact_preview_verified"]=report["counts"]=={"ready":31}
    return report["exact_preview_verified"]
