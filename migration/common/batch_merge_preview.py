"""Read-only batch merge preflight. No article or redirect mutations."""
import collections
import re
from urllib.parse import urlsplit
from html.parser import HTMLParser
import requests
from migration.common.runtime import require
from migration.common.storage import Directus, FIELDS, raw_check, sha
from migration.common.duplicate_supplement import Content, ids_from

ORIGIN="https://sunarodnici.rs"
PATH=re.compile(r"/(?:news/[0-9]+|[0-9]{4}/[0-9]{2}/[0-9]{2}/[0-9]+/?)")

def normalize_route(path):
    require(isinstance(path,str) and path.startswith("/") and not path.startswith("//") and not any(x in path for x in ("?", "#", "\\", "\n", "\r")), "invalid_legacy_route")
    return path.rstrip("/") or "/"

def route_owners(rows, mapping):
    result=collections.defaultdict(set)
    for row in rows:
        if row.get("alias"):
            result[normalize_route("/news/"+str(row["alias"]))].add(row["id"])
        legacy=row.get("legacy_urls") or []
        require(isinstance(legacy,list),"invalid_live_legacy_urls")
        for path in legacy:
            result[normalize_route(path)].add(row["id"])
    for row in mapping:
        result[normalize_route(row["legacy_url"])].add(row["article_id"])
    return result

def validate_routes(pairs, owners):
    seen={}
    for pair in pairs:
        a,b=pair["ids"]
        target="/news/"+str(pair["canonical_before"]["alias"])
        require(owners.get(normalize_route(target),set())=={a},"target_route_conflict")
        for r in pair["redirects"]:
            source=normalize_route(r["source"])
            require(PATH.fullmatch(r["source"]) and r["target"]==target and source!=normalize_route(target) and source not in seen,"invalid_batch_redirect")
            require(owners.get(source,set())<={a,b},"foreign_route_owner")
            seen[source]=target
    require(not set(seen)&{normalize_route(x) for x in seen.values()},"redirect_chain_or_loop")
    return seen

class Head(HTMLParser):
    def __init__(self,html):
        super().__init__(convert_charrefs=True)
        self.canonical=[]
        self.title=[]
        self.in_title=False
        self.feed(html)
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="title":
            self.in_title=True
        if tag=="link" and a.get("rel","").lower()=="canonical" and a.get("href"):
            self.canonical.append(a["href"])
    def handle_endtag(self,tag):
        if tag=="title":
            self.in_title=False
    def handle_data(self,data):
        if self.in_title:
            self.title.append(data)

def probe(session,path):
    require(PATH.fullmatch(path) or path=="/news/ksors-migration-nonexistent-probe-20261208","invalid_probe_path")
    try:
        with session.get(ORIGIN+path,timeout=(10,25),allow_redirects=False,stream=True,headers={"Cache-Control":"no-cache","User-Agent":"ksors-migration-route-review"}) as res:
            location=res.headers.get("Location")
            body=bytearray()
            if res.status_code==200 and "html" in res.headers.get("Content-Type","").lower():
                for chunk in res.iter_content(65536):
                    body.extend(chunk)
                    if len(body)>2*1024*1024:
                        break
            parser=Head(bytes(body[:2*1024*1024]).decode("utf-8","replace"))
            return {"path":path,"status":res.status_code,"location":location,"title":"".join(parser.title)[:500],"canonical":parser.canonical[:10]}
    except requests.RequestException:
        return {"path":path,"status":None,"error":"route_probe_failed"}

def reaches_target(row,target):
    if row.get("status") not in (301,302,307,308) or not row.get("location"):
        return False
    u=urlsplit(row["location"])
    return (not u.netloc or (u.scheme=="https" and u.netloc=="sunarodnici.rs")) and not u.query and not u.fragment and u.path.rstrip("/")==target.rstrip("/")

def preview(ctx,spec,report):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","batch_plan"},"invalid_batch_preview")
    state=ctx.state["stages"]["0150"]
    require(state["status"]=="batch_merge_approved_preview_pending" and spec["batch_plan"]=={k:state["batch_plan"][k] for k in ("path","sha")},"batch_state_mismatch")
    plan,_=ctx.private.read(spec["batch_plan"]["path"],spec["batch_plan"]["sha"])
    supp,_=ctx.private.read(plan["supplement"]["path"],plan["supplement"]["sha"])
    mapping,_=ctx.private.read(plan["mapping"]["path"],plan["mapping"]["sha"])
    policy,_=ctx.private.read(plan["policy"]["path"],plan["policy"]["sha"])
    pairs=plan["pairs"]
    require(plan["stage"]=="0150" and plan["directus_write"] is False and len(pairs)==len(supp["results"])==5 and len(plan["redirects"])==12 and policy["canonical_pairs"]==[{"canonical":p["ids"][0],"duplicate":p["ids"][1]} for p in pairs],"batch_scope_mismatch")
    require([r for p in pairs for r in p["redirects"]]==plan["redirects"],"redirect_plan_drift")
    protected=set(mapping["protected_ids"])
    ids={i for p in pairs for i in p["ids"]}
    require(len(ids)==10 and not ids&protected,"protected_or_duplicate_article")
    api=Directus(ctx.url,ctx.token)
    schema=api.get("/schema/snapshot")
    cols={c["collection"] for c in schema["collections"]}
    fields={f["field"]:f["type"] for f in schema["fields"] if f["collection"]=="article"}
    require(fields.get("legacy_urls")=="json" and all(k in fields for k in ("text","leader_text","alias","status","gallery","categories")),"article_schema_drift")
    incoming=[{"collection":r["collection"],"field":r["field"]} for r in schema["relations"] if r.get("related_collection")=="article"]
    known={("article_article_category","article_id"),("article_files","article_id")}
    unknown=[r for r in incoming if (r["collection"],r["field"]) not in known]
    rows=api.many("/items/article","id,status,title,alias,legacy_urls")
    require(len(rows)==len({r["id"] for r in rows}) and ids<={r["id"] for r in rows},"article_inventory_drift")
    owners=route_owners(rows,mapping["mapping"])
    redirects=validate_routes(pairs,owners)
    cat=api.many("/items/article_article_category","id,article_id,article_category_id,sort")
    gal=api.many("/items/article_files","id,article_id,directus_files_id")
    livefiles={r["id"]:r for r in api.many("/files",FIELDS)}
    supp_byid={r["ids"][0]:r for r in supp["results"]}
    cache={}
    results=[]
    session=requests.Session()
    session.trust_env=False
    for p in pairs:
        a,b=p["ids"]
        prior=supp_byid[a]
        require(prior["ids"]==p["ids"] and [x["record"] for x in prior["records"]]==[p["canonical_before"],p["duplicate_before"]],"plan_snapshot_mismatch")
        require(set(p["canonical_patch"])=={"text","leader_text","legacy_urls"} and set(p["canonical_patch"]["legacy_urls"])=={r["source"] for r in p["redirects"]},"patch_scope_mismatch")
        for record in prior["records"]:
            row=record["record"]
            aid=row["id"]
            require(api.get("/items/article/"+str(aid),{"fields":"*"})==row,"article_snapshot_drift")
            require([r for r in cat if r["article_id"]==aid]==record["category_relations"] and [r for r in gal if r["article_id"]==aid]==record["gallery_relations"],"article_relation_drift")
            for asset in record["assets"]:
                uid=asset["id"]
                require(asset["state"]=="verified" and livefiles.get(uid)==asset["file"],"asset_metadata_drift")
                if uid not in cache:
                    f=asset["file"]
                    raw_check(api.asset(uid),asset["sha256"],int(f["filesize"]),f["type"])
                    public=raw_check(api.asset(uid,public=True),asset["sha256"],int(f["filesize"]),f["type"],allow_private=True)
                    cache[uid]={"sha256":asset["sha256"],"public_status":public}
        canonical=prior["records"][0]
        body_ids=ids_from([p["canonical_patch"]["text"]])
        preserve_ids=set(body_ids+[p["canonical_before"]["image"]]+[r["directus_files_id"] for r in canonical["gallery_relations"]]+[r["id"] for r in p["gallery_candidates"]])
        require(preserve_ids<=set(cache),"unverified_proposed_media")
        require({cache[uid]["sha256"] for uid in preserve_ids}==set(p["preserve_hashes"]),"proposed_media_hash_loss")
        require(p["category_ids_after"]==sorted(set(prior["records"][0]["category_ids"]+prior["records"][1]["category_ids"])),"category_union_mismatch")
        target="/news/"+str(p["canonical_before"]["alias"])
        target_probe=probe(session,target)
        source_probes=[probe(session,r["source"]) for r in p["redirects"]]
        route_ready=target_probe["status"]==200 and all(reaches_target(row,target) for row in source_probes)
        result={"ids":p["ids"],"state":"route_ready_review" if route_ready and not unknown else "routing_or_relation_blocker","target":target_probe,"sources":source_probes,"all_sources_redirect_to_target":route_ready,"category_ids_after":p["category_ids_after"],"gallery_candidates":p["gallery_candidates"],"preserved_hashes":len(p["preserve_hashes"]),"proposed_body_sha256":sha(p["canonical_patch"]["text"].encode()),"assets_public_unavailable":sorted(uid for uid in preserve_ids if cache[uid]["public_status"]!=200)}
        ctx.private.write(ctx.root+"/journals/pair-"+str(a)+"-"+str(b)+".json",result)
        results.append(result)
        print("0150 batch preflight "+str(len(results))+"/"+str(len(pairs))+" reviewed",flush=True)
    canary=probe(session,"/news/ksors-migration-nonexistent-probe-20261208")
    report.update(results=results,counts=dict(collections.Counter(r["state"] for r in results)),article_count=len(rows),files_scanned=len(livefiles),assets_checked=len(cache),assets_public_verified=sum(x["public_status"]==200 for x in cache.values()),redirect_count=len(redirects),incoming_article_relations=incoming,unknown_incoming_relations=unknown,redirect_schema_fields=sorted(k for k in fields if "redirect" in k),redirect_collections=sorted(c for c in cols if "redirect" in c.lower()),not_found_canary=canary,articles_modified=0,file_records_deleted=0,documents_modified=0,ready_ids=[],scope_limitations=["A direct HTTP redirect is verified only when observed; proposed Nginx include is not deployed.","No retirement or deletion authorized by this preview alone. Source still published under fallback routing may correctly remain HTTP 200 until retirement; coordinate route activation and rollback.","Exact binary preservation does not establish unique visual images. Global historical redirect files unavailable; compare proposed subset against deployed configuration before activation."])
    return True
