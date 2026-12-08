"""0140 initial live preview. No uploads, rewrites, or guessed replacements."""
import collections
import hashlib
from html.parser import HTMLParser
from urllib.parse import urlsplit,unquote
from migration.common.runtime import require,HEX40
from migration.common.storage import Directus,FIELDS,StorageError
from migration.tools.inventory_missing_images import residual_rows,relation,safe_rel

PREFIXES=("/uploads/legacy/wp-content/uploads/","/uploads/legacy/uploads/","/wp-content/uploads/")
HOSTS={"sunarodnici.rs","www.sunarodnici.rs"}

def legacy_path(value):
    try:
        u=urlsplit(value)
        if u.scheme not in ("","http","https") or (u.netloc and u.hostname not in HOSTS):
            return None
        p=unquote(u.path)
        for prefix in PREFIXES:
            if p.startswith(prefix):
                result=p[len(prefix):]
                return result if safe_rel(result) else None
    except ValueError:
        pass
    return None

class Links(HTMLParser):
    def __init__(self,body):
        super().__init__(convert_charrefs=True)
        self.refs=[]
        self.feed(body or "")
        self.close()
    def handle_starttag(self,tag,attrs):
        for k,v in attrs:
            if k not in ("src","href","data-src","data-original","srcset","data-srcset","poster") or not v:
                continue
            values=[p.strip().split()[0] for p in v.split(",") if p.strip()] if k.endswith("srcset") and not v.startswith("data:") else [v]
            for value in values:
                path=legacy_path(value)
                if path:
                    self.refs.append({"path":path,"tag":tag,"attribute":k,"url":value})
    handle_startendtag=handle_starttag

class ReadOnlyDirectus(Directus):
    def replace(self,*args,**kwargs):
        raise StorageError("write_disabled_in_preview")

def run(ctx,spec,report):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","historical_residual_report"},"invalid_image_preview_spec")
    pin=spec["historical_residual_report"]
    require(set(pin)=={"path","sha"} and pin["path"].startswith("ksors/reimport-prepared/restore-residual-") and pin["path"].endswith(".json") and HEX40.fullmatch(pin["sha"]),"invalid_residual_pin")
    historical,_=ctx.private.read(pin["path"],pin["sha"])
    rows=residual_rows(historical)
    api=ReadOnlyDirectus(ctx.url,ctx.token)
    files=api.many("/files",FIELDS)
    articles={}
    report["results"]=results=[]
    for row in rows:
        aid=row["article_id"]
        if aid not in articles:
            article=api.get("/items/article/"+str(aid),{"fields":"id,status,title,alias,text"})
            require(article.get("id")==aid,"article_identity_mismatch")
            articles[aid]=article
        article=articles[aid]
        body=article.get("text") or ""
        refs=[r for r in Links(body).refs if r["path"]==row["path"]]
        candidates=[]
        for f in files:
            if not (f.get("type") or "").startswith("image/"):
                continue
            matches=[]
            for field in ("filename_download","title"):
                name=f.get(field)
                if safe_rel(name):
                    kind=relation(row["path"],name)
                    if kind:
                        matches.append({"field":field,"relation":kind})
            if matches:
                candidates.append({"id":f["id"],"filename":f["filename_download"],"title":f["title"],"bytes":f["filesize"],"width":f["width"],"height":f["height"],"matches":matches})
        result=dict(row,article_status=article["status"],article_alias=article["alias"],article_title=article["title"],body_sha256=hashlib.sha256(body.encode()).hexdigest(),current_references=refs,live_name_candidates=candidates[:100],live_name_candidate_count=len(candidates),state="archive_inventory_required" if refs else "reference_absent_review")
        results.append(result)
        ctx.private.write(ctx.root+"/journals/"+hashlib.sha256(row["path"].encode()).hexdigest()+"/review.json",result)
        print(f"0140 image {len(results)}/{len(rows)}: {result['state']}",flush=True)
    report["counts"]=dict(collections.Counter(r["state"] for r in results))
    report["file_records_scanned"]=len(files)
    report["articles_checked"]=len(articles)
    report["historical_residual_report"]=pin
    report["scope_limitations"]=["Name matches are candidates only; no content identity or substitution inferred.","Local original archive is not accessible to Actions; offline inventory required.","Absent legacy reference does not establish successful recovery."]
    report["file_records_deleted"]=0
    report["articles_modified"]=0
    return True
