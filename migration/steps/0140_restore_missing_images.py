"""0140 initial live preview. No uploads, rewrites, or guessed replacements."""
import collections
import hashlib
import io
from PIL import Image
from html.parser import HTMLParser
from urllib.parse import urlsplit,unquote
from migration.common.runtime import require,HEX40
from migration.common.storage import Directus,FIELDS,StorageError,Client,private_bytes,blob_sha,sha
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
    if ctx.mode=="apply":
        from migration.common.recovered_image_apply import apply_recovered
        return apply_recovered(ctx,spec,report,Links,check_webp)
    if "failed_apply" in spec:
        from migration.common.reconcile_image_apply import reconcile
        return reconcile(ctx,spec,report)
    if "staging" in spec:
        return verify_recovered(ctx,spec,report)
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

def check_webp(raw, width, height):
    with Image.open(io.BytesIO(raw)) as im:
        require(im.format=="WEBP" and im.size==(width,height) and max(im.size)<=1000 and getattr(im,"n_frames",1)==1,"unexpected_webp_profile")
        im.verify()
    with Image.open(io.BytesIO(raw)) as im:
        im.load()

def verify_recovered(ctx,spec,report):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","staging"},"invalid_recovered_spec")
    state=ctx.state["stages"]["0140"]
    pin=spec["staging"]
    expected=state["targeted_recovery"]["staging"]
    require(state["status"]=="recovered_asset_staged" and pin=={"path":expected["path"],"sha":expected["sha"]},"recovered_state_mismatch")
    staging,_=ctx.private.read(pin["path"],pin["sha"])
    require(staging["status"]=="ok" and staging["directus_write"] is False and staging["source_commit"]==expected["source_commit"] and staging["original"]==expected["original"] and staging["derivative"]==expected["derivative"],"staging_mismatch")
    local,_=ctx.private.read(staging["local_report"]["path"],staging["local_report"]["sha"])
    recovered=local["recovered"]
    require(recovered["article_id"]==736 and recovered["wp_id"]==2988 and local["counts"]=={"not_found":5,"unconfirmed_collage":1,"recovered_locally":1},"unexpected_recovery_scope")
    gh=Client(ctx.private.token,pace=0.04)
    checked={}
    for key in ("original","derivative"):
        item=staging[key]
        expected_local=recovered[key]
        require(item["sha"]==expected_local["git_blob"] and item["bytes"]==expected_local["bytes"] and item["expected_sha256"]==expected_local["sha256"],"recovered_identity_mismatch")
        raw=private_bytes(gh,staging["source_commit"],item["path"])
        require(len(raw)==item["bytes"] and sha(raw)==item["expected_sha256"] and blob_sha(raw)==item["sha"],"recovered_binary_mismatch")
        if key=="original":
            require(raw[4:12]==b"ftypheic","unexpected_heic_signature")
            checked[key]=dict(item,verified=True,format="HEIC",full_decode="verified_locally_not_repeated")
        else:
            require(expected_local["width"]==1000 and expected_local["height"]==1000 and expected_local["bytes"]==42050,"unexpected_derivative_profile")
            check_webp(raw,1000,1000)
            checked[key]=dict(item,verified=True,format="WEBP",width=1000,height=1000,full_decode=True)
    previous=state["live_preview"]
    prior,_=ctx.private.read(previous["path"],previous["sha"])
    rows=[x for x in prior["results"] if x["path"]==recovered["path"] and x["article_id"]==736]
    require(len(rows)==1,"prior_reference_missing")
    old=rows[0]
    api=ReadOnlyDirectus(ctx.url,ctx.token)
    article=api.get("/items/article/736",{"fields":"id,status,title,alias,text"})
    body=article.get("text") or ""
    refs=[r for r in Links(body).refs if r["path"]==recovered["path"]]
    require(article["id"]==736 and article["alias"]==old["article_alias"]=="2988" and article["status"]==old["article_status"]=="published" and hashlib.sha256(body.encode()).hexdigest()==old["body_sha256"] and refs==old["current_references"] and len(refs)==1 and refs[0]["tag"]=="img" and refs[0]["attribute"]=="src","article_reference_drift")
    files=api.many("/files",FIELDS)
    matches=[]
    for f in files:
        if f.get("type")=="image/webp" and str(f.get("filesize"))==str(staging["derivative"]["bytes"]):
            status,mime,raw=api.asset(f["id"])
            if status==200 and mime=="image/webp" and sha(raw)==staging["derivative"]["expected_sha256"]:
                ps,pm,pr=api.asset(f["id"],public=True)
                matches.append({"id":f["id"],"public_verified":ps==200 and pm=="image/webp" and sha(pr)==staging["derivative"]["expected_sha256"]})
    result={"article_id":736,"wp_id":2988,"path":recovered["path"],"article_status":article["status"],"article_alias":article["alias"],"body_sha256":old["body_sha256"],"current_references":refs,"binaries":checked,"matching_live_assets":matches,"state":"recovered_asset_verified"}
    report.update(results=[result],counts={"recovered_asset_verified":1,"unresolved":6},file_records_scanned=len(files),source_commit=staging["source_commit"],staging=pin,file_records_deleted=0,articles_modified=0,scope_limitations=["HEIC signature and exact bytes verified; full HEIC decode was performed locally, not repeated by runner.","WebP quality parameter recorded in pinned local conversion report, not recoverable from bitstream alone.","No production upload, HTML changes or publication authorized."])
    ctx.private.write(ctx.root+"/journals/recovered-image/review.json",result)
    print("0140 recovered image and exact article reference verified.",flush=True)
    return True
