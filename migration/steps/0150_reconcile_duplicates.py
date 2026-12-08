"""Read-only review of known article and exact document-asset duplicates."""
import collections
import difflib
import html
import re
import unicodedata
from html.parser import HTMLParser
from migration.common.runtime import require
from migration.common.storage import Directus, FIELDS, inventory, sha, raw_check, UUID

class Text(HTMLParser):
    def __init__(self,value):
        super().__init__(convert_charrefs=True)
        self.parts=[]
        self.feed(value or "")
        self.close()
    def handle_data(self,data):
        self.parts.append(data)

def normalized(value):
    return " ".join(unicodedata.normalize("NFKC",html.unescape(value or "")).casefold().split())

def readable(value):
    return normalized(" ".join(Text(value).parts))

def pair(left,right,kind,protected,mapping):
    body1,body2=left.get("text") or "",right.get("text") or ""
    a,b=readable(body1),readable(body2)
    same_text=bool(a and a==b)
    same_html=bool(body1 and body1==body2)
    similarity=round(difflib.SequenceMatcher(None,a[:40000],b[:40000],autojunk=True).ratio(),6) if a and b else None
    different=sorted(k for k in set(left)|set(right) if k not in left or k not in right or left[k]!=right[k])
    return {"kind":kind,"ids":[left["id"],right["id"]],"records":[left,right],"protected_ids":[x["id"] for x in (left,right) if x["id"] in protected],"wp_ids":[mapping.get(x["id"]) for x in (left,right)],"same_title":normalized(left.get("title"))==normalized(right.get("title")),"same_readable_text":same_text,"same_html":same_html,"readable_similarity":similarity,"similarity_truncated":len(a)>40000 or len(b)>40000,"body_sha256":[sha(x.encode()) for x in (body1,body2)],"different_fields":different,"state":"route_collision_review" if kind=="route_collision" else "exact_body_review" if same_html or same_text else "editorial_comparison_required"}

def run(ctx,spec,report):
    if ctx.mode=="preview" and "batch_plan" in spec:
        from migration.common.batch_merge_preview import preview
        return preview(ctx,spec,report)
    if ctx.mode=="apply" and spec.get("operation")=="merge_canonical_content_only":
        from migration.common.batch_content_apply import apply
        return apply(ctx,spec,report)
    if ctx.mode=="apply":
        from migration.common.document_rewire import rewire
        return rewire(ctx,spec,report)
    if "initial_preview" in spec:
        from migration.common.duplicate_supplement import supplement
        return supplement(ctx,spec,report)
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","mapping","documents_report","same_title_pair","route_pairs"},"invalid_duplicate_spec")
    mapping,_=ctx.private.read(spec["mapping"]["path"],spec["mapping"]["sha"])
    documents,_=ctx.private.read(spec["documents_report"]["path"],spec["documents_report"]["sha"])
    require(spec["mapping"]["path"]=="ksors/reimport-mapping.json" and len(mapping["mapping"])==487 and len(mapping["protected_ids"])==18 and len(mapping["duplicate_review_ids"])==3,"unexpected_mapping_scope")
    require(documents["stage"]=="0130" and documents["status"]=="ok" and documents["directus_write"] is False and len(documents["exact_duplicates"])==1,"unexpected_document_proof")
    canonical={r["article_id"]:r["wp_id"] for r in mapping["mapping"]}
    require(len(canonical)==487 and len(set(canonical.values()))==487,"mapping_not_unique")
    protected=set(mapping["protected_ids"])
    candidates=set(mapping["duplicate_review_ids"])
    historical=[(r["article_id"],d) for r in mapping["mapping"] for d in r.get("duplicate_review_ids",[])]
    require(len(historical)==3 and {d for _,d in historical}==candidates and not (protected&candidates) and not (candidates&set(canonical)),"unexpected_duplicate_pairs")
    require(spec["same_title_pair"]==[632,633] and spec["route_pairs"]==[[527,924],[529,943]] and set(mapping["route_conflicts"])=={"/news/924","/news/943"},"unexpected_supplementary_pairs")
    api=Directus(ctx.url,ctx.token)
    articles=api.many("/items/article","id,status,title,alias,date,text,legacy_urls")
    byid={r["id"]:r for r in articles}
    require(len(byid)==len(articles) and (set(canonical)|protected|candidates|set(spec["same_title_pair"])|{i for p in spec["route_pairs"] for i in p})<=set(byid),"historical_article_missing")
    groups=collections.defaultdict(list)
    aliases=collections.defaultdict(list)
    for row in articles:
        title=normalized(row.get("title"))
        if title:
            groups[title].append(row["id"])
        if row.get("alias"):
            aliases[row["alias"]].append(row["id"])
    pairs=[(a,b,"historical_candidate") for a,b in historical]+[(*spec["same_title_pair"],"same_title_distinct_wp")]+[(*p,"route_collision") for p in spec["route_pairs"]]
    results=[]
    for a,b,kind in pairs:
        left=api.get("/items/article/"+str(a),{"fields":"*"})
        right=api.get("/items/article/"+str(b),{"fields":"*"})
        for row in (left,right):
            require(all(row.get(k)==v for k,v in byid[row["id"]].items()),"article_snapshot_drift")
        result=pair(left,right,kind,protected,canonical)
        results.append(result)
        ctx.private.write(ctx.root+"/journals/articles-"+str(a)+"-"+str(b)+".json",result)
        print("0150 article pair "+str(len(results))+"/"+str(len(pairs))+" reviewed",flush=True)
    group=documents["exact_duplicates"][0]
    ids=set(group["ids"])
    require(len(ids)==3 and all(UUID.fullmatch(x) for x in ids),"unexpected_document_group")
    selected=[r for r in documents["file_results"] if r["id"] in ids]
    require(len(selected)==3 and all(r["sha256"]==group["sha256"] for r in selected),"invalid_document_group")
    files,refs,blockers,counts=inventory(api,selected)
    require(ids<=set(files),"document_asset_missing")
    file_results=[]
    for old in selected:
        uid=old["id"]
        f=files[uid]
        require(f["filename_download"]==old["file"]["filename_download"] and f["type"]==old["file"]["type"] and int(f["filesize"])==int(old["file"]["filesize"]),"document_asset_drift")
        digest=group["sha256"]
        raw_check(api.asset(uid),digest,int(f["filesize"]),f["type"])
        public_status=raw_check(api.asset(uid,public=True),digest,int(f["filesize"]),f["type"],allow_private=True)
        rec={"id":uid,"file":f,"sha256":digest,"public_status":public_status,"references":refs.get(uid,[]),"unclassified_references":blockers.get(uid,[]),"state":"exact_bytes_duplicate_review"}
        file_results.append(rec)
        ctx.private.write(ctx.root+"/journals/document-"+uid+".json",rec)
    docs=api.many("/items/document","*")
    doc_rows=[r for r in docs if r.get("file") in ids]
    require(len(doc_rows)>=1,"document_records_missing")
    report.update(results=results,document_file_results=file_results,document_records=doc_rows,counts=dict(collections.Counter(r["state"] for r in results)),article_count=len(articles),protected_ids=sorted(protected),new_unmapped_ids=sorted(set(byid)-set(canonical)-protected-candidates),same_title_groups=[{"normalized_title":k,"ids":v} for k,v in groups.items() if len(v)>1],alias_collision_groups=[{"alias":k,"ids":v} for k,v in aliases.items() if len(v)>1],file_records_scanned=len(files),reference_collection_counts=counts,exact_document_duplicates=3,document_group_bytes=sum(int(r["file"]["filesize"]) for r in file_results),theoretical_file_savings=sum(int(r["file"]["filesize"]) for r in file_results)-int(file_results[0]["file"]["filesize"]),file_records_deleted=0,articles_modified=0,documents_modified=0,ready_ids=[],scope_limitations=["Only the three historically identified article candidates, one distinct-WP same-title pair and two route conflicts receive full pairwise review; same-title and alias groups are discovery signals only.","Only the known exact DOCX group receives byte and reference verification; not a whole-storage hash audit.","No merges, redirects, publication, relationship changes or file deletion authorized; distinct editorial records may intentionally refer to identical bytes."])
    return True
