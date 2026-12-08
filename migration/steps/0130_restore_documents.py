"""0130: verify known documents and prepare source reconciliation; never upload to Directus."""
import collections
import json
import re
from pathlib import PurePosixPath
from migration.common.runtime import require, MigrationError
from migration.common.storage import Client, Directus, StorageError, UUID, HEX40, HEX64, FIELDS, private_bytes, blob_sha, sha, raw_check, inventory
from migration.tools.export_wp_document_inventory import EXT, Links

DOC_FIELDS="id,status,sort,title,file,link,description,date,type"
TYPE_FIELDS="id,sort,title"
MIME={"application/pdf","application/msword","application/vnd.openxmlformats-officedocument.wordprocessingml.document","application/vnd.ms-excel","application/vnd.openxmlformats-officedocument.spreadsheetml.sheet","application/vnd.ms-powerpoint","application/vnd.openxmlformats-officedocument.presentationml.presentation","application/rtf","text/rtf","application/vnd.oasis.opendocument.text","application/vnd.oasis.opendocument.spreadsheet","application/vnd.oasis.opendocument.presentation"}
PATHS={"manifest":"ksors/reimport-prepared/media-manifest.json","posts":"ksors/reimport-audit/20261207T223415496747Z/wordpress-source.json","mapping":"ksors/reimport-mapping.json","storage_plan":"ksors/storage-cleanup/plan-20261208T122959982472Z.json","documents":"ksors/directus-export/20261207-222137-695648/full/collections/document.json","types":"ksors/directus-export/20261207-222137-695648/full/collections/document_type.json"}

class ReadOnlyDirectus(Directus):
    def replace(self,*args,**kwargs):
        raise StorageError("write_disabled_in_preview")

def is_document(file):
    return file.get("type") in MIME or bool(EXT.search(file.get("filename_download") or ""))

def load_sources(ctx,spec,gh):
    require(set(spec["sources"])==set(PATHS) and HEX40.fullmatch(spec["source_commit"]),"invalid_source_identity")
    result={}
    for key,path in PATHS.items():
        pin=spec["sources"][key]
        require(set(pin)=={"path","sha"} and pin["path"]==path and HEX40.fullmatch(pin["sha"]),"invalid_source_pin")
        raw=private_bytes(gh,spec["source_commit"],path)
        require(blob_sha(raw)==pin["sha"],"source_blob_mismatch")
        result[key]=json.loads(raw)
    return result

def historical_documents(src,spec):
    require(len(src["posts"])==spec["expected_wp_posts"]==487 and len(src["documents"])==spec["expected_historical_document_records"]==7 and len(src["types"])==7,"historical_counts_changed")
    docs={k:v for k,v in src["manifest"]["media"].items() if EXT.search(k)}
    require(len(docs)==spec["expected_known_documents"]==12,"known_document_count_mismatch")
    require(all(v.get("status")=="document_unchanged" and v.get("source_sha256")==v.get("sha256") and HEX64.fullmatch(v["sha256"]) for v in docs.values()),"invalid_document_manifest")
    mapping={r["wp_id"]:r["article_id"] for r in src["mapping"]["mapping"]}
    links=collections.defaultdict(list)
    for post in src["posts"]:
        for path in Links(post["text"]).paths:
            links[path].append({"wp_id":post["wp_id"],"article_id":mapping.get(post["wp_id"]),"legacy_url":post["legacy_url"],"title":post["title"]})
    require(set(docs)==set(links) and all(all(r["article_id"] is not None for r in v) for v in links.values()),"historical_link_scope_mismatch")
    return docs,links

def classify(matches, missing_links):
    if not matches:
        return "missing_asset_review"
    if missing_links:
        return "link_repair_review"
    return "already_present" if len(matches)==1 else "duplicate_asset_review"

def run(ctx,spec,report):
    if "originals" in spec:
        return verify_originals(ctx,spec,report)
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","source_commit","sources","expected_known_documents","expected_wp_posts","expected_historical_document_records"},"invalid_document_spec")
    gh=Client(ctx.private.token,pace=0.04)
    src=load_sources(ctx,spec,gh)
    docs,links=historical_documents(src,spec)
    api=ReadOnlyDirectus(ctx.url,ctx.token)
    live_docs=api.many("/items/document",DOC_FIELDS)
    live_types=api.many("/items/document_type",TYPE_FIELDS)
    files=api.many("/files",FIELDS)
    candidates=[{"file":f} for f in files if is_document(f)]
    require(candidates,"no_live_document_files")
    byid,refs,blockers,counts=inventory(api,candidates)
    require({f["id"] for f in files}==set(byid),"file_inventory_drift")
    report["sources"]=spec["sources"]
    report["source_commit"]=spec["source_commit"]
    report["collections_scanned"]=counts
    report["file_records_scanned"]=len(files)
    report["live_documents"]=live_docs
    report["live_document_types"]=live_types
    report["historical_document_count"]=len(src["documents"])
    report["historical_document_type_count"]=len(src["types"])
    report["document_record_drift"]={"documents_equal":live_docs==src["documents"],"types_equal":live_types==src["types"]}
    report["file_results"]=file_results=[]
    digests=collections.defaultdict(list)
    for n,entry in enumerate(candidates,1):
        f=entry["file"];uid=f["id"]
        rec={"id":uid,"file":f,"references":refs.get(uid,[]),"unclassified_references":blockers.get(uid,[]),"state":"verification_error"}
        try:
            require(byid[uid]==f and api.file(uid)==f,"file_metadata_drift")
            status,mime,raw=api.asset(uid)
            require(status==200 and mime==f["type"] and len(raw)==int(f["filesize"]),"document_asset_mismatch")
            digest=sha(raw)
            rec["sha256"]=digest
            rec["public_status"]=raw_check(api.asset(uid,public=True),digest,len(raw),mime,allow_private=True)
            rec["state"]="verified"
            digests[digest].append(rec)
        except (MigrationError,StorageError) as e:
            rec["reason"]=str(e)
        file_results.append(rec)
        ctx.private.write(ctx.root+"/journals/files/"+uid+"/review.json",rec)
        print(f"0130 live file {n}/{len(candidates)}: {rec['state']}",flush=True)
    report["results"]=results=[]
    for n,(path,source) in enumerate(sorted(docs.items()),1):
        digest=source["sha256"]
        suffix=PurePosixPath(path).suffix.lower()
        private_path="files/"+digest+suffix
        rec={"source_path":path,"sha256":digest,"source_bytes":source["bytes_before"],"historical_links":links[path],"state":"verification_error"}
        try:
            require(source["file"]==private_path,"unexpected_document_backup_path")
            raw=private_bytes(gh,spec["source_commit"],"ksors/reimport-prepared/"+private_path)
            require(sha(raw)==digest and len(raw)==source["bytes_before"]==source["bytes_after"],"source_document_hash_mismatch")
            matches=digests[digest]
            ids={x["id"] for x in matches}
            rec["matches"]=[{"id":x["id"],"public_status":x["public_status"],"filename":x["file"]["filename_download"]} for x in matches]
            current=[]
            for ref in links[path]:
                article=api.get("/items/article/"+str(ref["article_id"]),{"fields":"id,status,title,text"})
                # UUID is matched only within an actual local /data/assets URL in an HTML attribute.
                parser=AssetLinks(article.get("text") or "")
                linked=sorted(ids & parser.ids)
                public_ok=all(any(x["id"]==uid and x["public_status"]==200 for x in matches) for uid in linked)
                current.append({**ref,"status":article["status"],"linked_ids":linked,"public_ok":public_ok,"body_sha256":sha((article.get("text") or "").encode())})
            rec["current_links"]=current
            rec["state"]=classify(matches,any(not x["linked_ids"] or (x["status"]=="published" and not x["public_ok"]) for x in current))
        except (MigrationError,StorageError) as e:
            rec["reason"]=str(e)
        results.append(rec)
        ctx.private.write(ctx.root+"/journals/source/"+digest+"/review.json",rec)
        print(f"0130 source document {n}/{len(docs)}: {rec['state']}",flush=True)
    report["document_records"]=[]
    checked={r["id"]:r for r in file_results}
    types={t["id"] for t in live_types}
    for row in live_docs:
        file=checked.get(row["file"])
        state="external_link_preserve" if not row["file"] and row["link"] else "verified" if file and file["state"]=="verified" and (row["status"]!="published" or file["public_status"]==200) else "record_review"
        if row["type"] not in types:
            state="record_review"
        report["document_records"].append({"record":row,"state":state,"file_sha256":file.get("sha256") if file else None,"type_exists":row["type"] in types})
    report["exact_duplicates"]=[{"sha256":d,"ids":[r["id"] for r in group],"document_record_ids":[row["id"] for row in live_docs if row["file"] in {r["id"] for r in group}]} for d,group in digests.items() if len(group)>1]
    report["counts"]=dict(collections.Counter(r["state"] for r in results))
    report["file_counts"]=dict(collections.Counter(r["state"] for r in file_results))
    report["record_counts"]=dict(collections.Counter(r["state"] for r in report["document_records"]))
    report["source_scope"]="487 historical published posts and 12 prepared documents only; historical pages and non-news attachments not present in structured source"
    report["source_inventory_required"]=True
    report["next_action"]="Import local public WordPress document inventory JSON generated by migration/tools/export_wp_document_inventory.py; no raw SQL or unclassified attachment names."
    report["scope_complete"]=False
    report["file_records_deleted"]=0
    report["articles_modified"]=0
    report["documents_modified"]=0
    return not report["counts"].get("verification_error") and not report["file_counts"].get("verification_error")

from html.parser import HTMLParser
from urllib.parse import urlsplit, unquote
class AssetLinks(HTMLParser):
    def __init__(self, body):
        super().__init__(convert_charrefs=True)
        self.ids=set()
        self.feed(body)
        self.close()
    def handle_starttag(self,tag,attrs):
        for k,v in attrs:
            if k not in ("href","src","data","data-src") or not v:
                continue
            try:
                u=urlsplit(v)
                if u.scheme not in ("","https","http") or (u.netloc and u.hostname not in ("sunarodnici.rs","www.sunarodnici.rs")):
                    continue
                match=re.fullmatch(r"/data/assets/("+UUID.pattern.removeprefix("(?i)")+r")(?:/[^/]+|\.[a-zA-Z0-9]+)?",unquote(u.path),flags=re.I)
                if match:
                    self.ids.add(match[1].lower())
            except ValueError:
                continue
    handle_startendtag=handle_starttag


def verify_originals(ctx,spec,report):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","source_commit","reconciliation","originals"} and HEX40.fullmatch(spec["source_commit"]),"invalid_originals_spec")
    state=ctx.state["stages"]["0130"]
    require(state["status"]=="awaiting_originals","unexpected_0130_state")
    pin=spec["reconciliation"]
    require(pin=={k:state["source_reconciliation"][k] for k in ("path","sha")},"reconciliation_pin_mismatch")
    recon,_=ctx.private.read(pin["path"],pin["sha"])
    require(recon["stage"]=="0130" and recon["status"]=="source_reconciled" and recon["directus_write"] is False and recon["counts"]=={"document_verified":5,"missing_exact_asset":7,"article_verified":12} and len(recon["rows"])==24,"invalid_source_reconciliation")
    missing=[r for r in recon["rows"] if r["state"]=="missing_exact_asset"]
    originals=spec["originals"]
    require(len(originals)==len(missing)==7 and len({r["sha256"] for r in originals})==7,"original_count_mismatch")
    gh=Client(ctx.private.token,pace=0.04)
    api=ReadOnlyDirectus(ctx.url,ctx.token)
    files=api.many("/files",FIELDS)
    oldpin=state["live_preview"]
    prior,_=ctx.private.read(oldpin["path"],oldpin["sha"])
    require(prior["status"]=="ok" and prior["directus_write"] is False and len(prior["file_results"])==20 and prior["counts"]=={"already_present":12},"invalid_live_preview")
    old={r["id"]:r for r in prior["file_results"]}
    live_docs=api.many("/items/document",DOC_FIELDS)
    live_types=api.many("/items/document_type",TYPE_FIELDS)
    require(live_docs==prior["live_documents"] and live_types==prior["live_document_types"],"document_record_drift")
    # Recheck every current document-format asset and any other file of an exact missing-original size.
    sizes={r["bytes"] for r in missing}
    candidates=[f for f in files if is_document(f) or int(f.get("filesize") or 0) in sizes]
    require(set(old)<={f["id"] for f in candidates},"previous_document_missing")
    hashes=collections.defaultdict(list)
    report["live_file_checks"]=[]
    for f in candidates:
        uid=f["id"]
        require(api.file(uid)==f,"live_metadata_drift")
        status,mime,data=api.asset(uid)
        require(status==200 and mime==f["type"] and len(data)==int(f["filesize"]),"document_asset_mismatch")
        digest=sha(data)
        if uid in old:
            require(digest==old[uid]["sha256"] and raw_check(api.asset(uid,public=True),digest,len(data),mime,allow_private=True)==old[uid]["public_status"],"previous_document_drift")
        hashes[digest].append(uid)
        report["live_file_checks"].append({"id":uid,"sha256":digest,"bytes":len(data)})
    pages=api.many("/items/page","id,status,title,alias,text")
    sections=api.many("/items/page_content","id,status,title,codename,alias,page_id,text,button_link")
    contexts=[]
    for col,records in (("page",pages),("page_content",sections)):
        for row in records:
            body=" ".join(str(row.get(k) or "") for k in ("text","button_link"))
            paths=Links(body).paths
            button=row.get("button_link")
            if button:
                from migration.tools.export_wp_document_inventory import wp_path
                path=wp_path(button)
                if path:
                    paths.add(path)
            contexts.append({"collection":col,"id":row["id"],"status":row["status"],"title":row["title"],"alias":row.get("alias"),"page_id":row.get("page_id"),"legacy_document_paths":sorted(paths)})
    report["reconciliation"]=pin
    report["source_commit"]=spec["source_commit"]
    report["live_file_records_scanned"]=len(files)
    report["page_contexts_scanned"]=len(contexts)
    report["results"]=results=[]
    for n,row in enumerate(missing,1):
        digest=row["sha256"]
        source=next((r for r in originals if r["sha256"]==digest),None)
        suffix=PurePosixPath(row["path"]).suffix.lower()
        expected="migration/sources/0130/missing-originals/"+digest+suffix
        require(source is not None and set(source)=={"path","sha","sha256","bytes"} and source["path"]==expected and HEX40.fullmatch(source["sha"]) and HEX64.fullmatch(digest) and source["bytes"]==row["bytes"],"invalid_original_pin")
        raw=private_bytes(gh,spec["source_commit"],expected)
        require(len(raw)==row["bytes"] and sha(raw)==digest and blob_sha(raw)==source["sha"],"original_binary_verification_failed")
        explicit=[r for r in row["refs"] if r["kind"]=="explicit_link"]
        current_links=[c for c in contexts if row["path"] in c["legacy_document_paths"]]
        state="already_present_review" if hashes[digest] else "explicit_link_review" if explicit else "archive_only_review"
        result={"source_path":row["path"],"sha256":digest,"bytes":len(raw),"git_blob":source["sha"],"private_path":expected,"original_verified":True,"historical_references":row["refs"],"current_legacy_page_links":current_links,"matching_live_ids":hashes[digest],"state":state}
        if suffix==".pdf":
            import pymupdf
            with pymupdf.open(stream=raw,filetype="pdf") as doc:
                result["pdf_info"]={"pages":len(doc),"encrypted":bool(doc.needs_pass or doc.is_encrypted),"repaired":bool(doc.is_repaired)}
                if not doc.needs_pass:
                    result["pdf_info"]["text_pages"]=sum(bool(p.get_text("text").strip()) for p in doc)
        results.append(result)
        ctx.private.write(ctx.root+"/journals/"+digest+"/review.json",result)
        print(f"0130 original {n}/{len(missing)}: {state}",flush=True)
    report["counts"]=dict(collections.Counter(r["state"] for r in results))
    report["verified_original_bytes"]=sum(r["bytes"] for r in results)
    report["file_records_deleted"]=0
    report["articles_modified"]=0
    report["documents_modified"]=0
    report["scope_limitations"]=["Historical attachment parent alone does not establish a public link.","Serbian forms require editorial/current legal review before publication.","Two unclassified archive members outside public-context scope.","No production import or publication authorized."]
    return True
