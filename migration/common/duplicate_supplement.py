"""Read-only comparison of duplicate candidates, real relations and exact asset bytes."""
import collections
import difflib
import html
import re
import unicodedata
from html.parser import HTMLParser
from migration.common.runtime import require
from migration.common.storage import Directus, FIELDS, UUID, sha, StorageError

class Content(HTMLParser):
    def __init__(self,body):
        super().__init__(convert_charrefs=True)
        self.parts=[]
        self.skip=[]
        self.media=[]
        self.links=[]
        self.feed(body or "")
        self.close()

    def handle_starttag(self,tag,attrs):
        if tag in ("script","style","template"):
            self.skip.append(tag)
        if self.skip:
            return
        if tag in ("p","div","br","li","h1","h2","h3","h4","tr","td","blockquote"):
            self.parts.append(" ")
        for k,v in attrs:
            if not v:
                continue
            if k in ("src","data-src","data-original","data-full-url","srcset","data-srcset","poster"):
                self.media.append(v)
            elif k=="href":
                self.links.append(v)

    def handle_endtag(self,tag):
        if self.skip:
            if tag==self.skip[-1]:
                self.skip.pop()
            return
        if tag in ("p","div","li","h1","h2","h3","h4","tr","td","blockquote"):
            self.parts.append(" ")

    def handle_data(self,data):
        if not self.skip:
            self.parts.append(data)

    def visible(self):
        return " ".join(unicodedata.normalize("NFKC","".join(self.parts)).split())

def text_diff(a,b):
    a,b=a.split(),b.split()
    require(len(a)<=20000 and len(b)<=20000,"text_comparison_limit")
    sm=difflib.SequenceMatcher(None,a,b,autojunk=True)
    return {"similarity":round(sm.ratio(),6),"same_visible_text":a==b and bool(a),"changes":[{"operation":op,"left":" ".join(a[i:j]),"right":" ".join(b[k:l])} for op,i,j,k,l in sm.get_opcodes() if op!="equal"]}

def ids_from(values):
    return sorted({x.lower() for value in values for x in UUID.findall(value or "")})

def supplement(ctx,spec,report):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","initial_preview","mapping"},"invalid_duplicate_supplement")
    state=ctx.state["stages"]["0150"]
    pin=spec["initial_preview"]
    require(state["status"]=="preview_completed" and pin=={k:state["live_preview"][k] for k in ("path","sha")},"duplicate_state_mismatch")
    prior,_=ctx.private.read(pin["path"],pin["sha"])
    mapping,_=ctx.private.read(spec["mapping"]["path"],spec["mapping"]["sha"])
    require(prior["stage"]=="0150" and prior["status"]=="ok" and prior["directus_write"] is False and len(prior["results"])==6 and len(prior["same_title_groups"])==5 and len(mapping["mapping"])==487,"invalid_prior_scope")
    groups=[g["ids"] for g in prior["same_title_groups"]]
    require(all(len(x)==2 for x in groups) and len({i for g in groups for i in g})==10,"invalid_group_scope")
    canonical={r["article_id"]:r["wp_id"] for r in mapping["mapping"]}
    protected=set(mapping["protected_ids"])
    prior_byid={r["id"]:r for p in prior["results"] for r in p["records"]}
    api=Directus(ctx.url,ctx.token)
    allfiles={r["id"]:r for r in api.many("/files",FIELDS)}
    categories=api.many("/items/article_article_category","id,article_id,article_category_id,sort")
    gallery=api.many("/items/article_files","id,article_id,directus_files_id")
    cache={}
    def asset(uid):
        if uid not in cache:
            f=allfiles.get(uid)
            rec={"id":uid,"file":f,"sha256":None}
            if not f:
                rec["state"]="missing_record"
            elif int(f.get("filesize") or 0)>16*1024*1024:
                rec["state"]="size_limit_review"
            else:
                try:
                    status,mime,raw=api.asset(uid)
                    require(status==200 and mime==f["type"] and len(raw)==int(f["filesize"]),"asset_metadata_mismatch")
                    rec.update(state="verified",sha256=sha(raw))
                except StorageError as exc:
                    rec["state"]="asset_read_failed"
                    rec["reason"]=str(exc)
            cache[uid]=rec
        return cache[uid]
    def details(aid):
        row=api.get("/items/article/"+str(aid),{"fields":"*"})
        require(row["id"]==aid,"article_identity_mismatch")
        if aid in prior_byid:
            require(row==prior_byid[aid],"article_snapshot_drift")
        cat=[r for r in categories if r["article_id"]==aid]
        gal=[r for r in gallery if r["article_id"]==aid]
        require(sorted(row["categories"])==sorted(r["id"] for r in cat) and sorted(row["gallery"])==sorted(r["id"] for r in gal),"relation_snapshot_drift")
        parsed=Content(row.get("text") or "")
        media_ids=ids_from(parsed.media)
        href_ids=ids_from(parsed.links)
        allbody=ids_from([row.get("text") or ""])
        uid=sorted(set(media_ids+href_ids+allbody+[r["directus_files_id"] for r in gal]+([row["image"]] if row.get("image") else [])))
        require(len(uid)<=200,"article_asset_count_limit")
        return {"record":row,"wp_id":canonical.get(aid),"protected":aid in protected,"visible_text":parsed.visible(),"gallery_relations":gal,"category_relations":cat,"category_ids":sorted(set(r["article_category_id"] for r in cat)),"media_urls":parsed.media,"link_urls":parsed.links,"assets":[asset(x) for x in uid]}
    results=[]
    for pair_ids in groups:
        left,right=[details(i) for i in pair_ids]
        a,b=[{r["sha256"] for r in x["assets"] if r["sha256"]} for x in (left,right)]
        result={"ids":pair_ids,"records":[left,right],"text":text_diff(left["visible_text"],right["visible_text"]),"common_asset_hashes":sorted(a&b),"left_only_asset_hashes":sorted(a-b),"right_only_asset_hashes":sorted(b-a),"unverified_asset_ids":sorted({r["id"] for x in (left,right) for r in x["assets"] if r["state"]!="verified"}),"state":"editorial_merge_review"}
        results.append(result)
        ctx.private.write(ctx.root+"/journals/pair-"+ "-".join(str(i) for i in pair_ids)+".json",result)
        print("0150 supplemental pair "+str(len(results))+"/"+str(len(groups))+" reviewed",flush=True)
    report.update(results=results,initial_preview=pin,counts={"editorial_merge_review":len(results)},assets_checked=len(cache),asset_counts=dict(collections.Counter(r["state"] for r in cache.values())),file_records_scanned=len(allfiles),category_relations_scanned=len(categories),gallery_relations_scanned=len(gallery),articles_modified=0,documents_modified=0,file_records_deleted=0,ready_ids=[],scope_limitations=["Exact binary hashes identify equal bytes only, not visual duplicates across encodings.","Visible text excludes script/style/template, not all possible CSS-hidden elements; compare meaningful differences editorially.","No merging, status changes, redirects or deletion authorized."])
    return True
