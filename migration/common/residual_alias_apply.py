"""Normalize every numeric article alias. Preserve old paths and verified merge ownership."""
import collections
import copy
import datetime
import html
import re
import unicodedata
from migration.common.runtime import require
from migration.common.storage import Directus
from migration.common.recovered_image_apply import single_request
from migration.common.editorial_category import pin
from migration.common.alias_apply import read, digest, hashes, read_all, compare_after, route_snapshot, CHECKS, FIELDS

PREVIEW="residual_alias_preview"
APPLY="residual_alias_apply"
NUMERIC=re.compile(r"[0-9]+")
SLUG=re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
ROUTE=re.compile(r"/(?:news/[a-z0-9]+(?:-[a-z0-9]+)*|[0-9]{4}/[0-9]{2}/[0-9]{2}/[0-9]+)")
RU=dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",("a","b","v","g","d","e","yo","zh","z","i","y","k","l","m","n","o","p","r","s","t","u","f","kh","ts","ch","sh","sch","","y","","e","yu","ya")))
RU.update({"ј":"j","љ":"lj","њ":"nj","ђ":"dj","ћ":"c","џ":"dz","đ":"dj"})

def normalized(v):
    if not isinstance(v,str): return None
    p=v.rstrip("/")
    return p if ROUTE.fullmatch(p) else None

def public(r): return r.get("status")=="published" and not r.get("hidden")

def legacy(r):
    x=r.get("legacy_urls")
    require(x is None or (isinstance(x,list) and all(isinstance(p,str) for p in x)),"residual_legacy_invalid")
    return list(x or [])

def active(r):
    a=r.get("alias")
    return "/news/"+a if isinstance(a,str) and a else None

def numeric(r): return isinstance(r.get("alias"),str) and NUMERIC.fullmatch(r["alias"]) is not None

def readable(r):
    title=html.unescape(str(r.get("title") or ""))
    title=re.sub(r"<[^>]*>"," ",title).lower()
    title="".join(RU.get(c,c) for c in title)
    title=unicodedata.normalize("NFKD",title)
    title="".join(c for c in title if not unicodedata.combining(c))
    slug=re.sub(r"[^a-z0-9]+","-",title).strip("-")[:180].rstrip("-")
    if not slug: slug="article-"+str(r["id"])
    date=""
    for key in ("date","created_at"):
        try:
            date=datetime.date.fromisoformat(str(r.get(key) or "")[:10]).isoformat()
            break
        except ValueError: pass
    return (date+"-" if date else "")+slug

def sources(ctx):
    st=ctx.state["stages"]["0170"]
    prior=read(ctx,pin(st["native_apply"]))
    require(prior["status"]=="ok" and prior["checks"]==CHECKS and prior["global_readback_completed"] is True and prior["operation"]=="native_alias_apply" and prior["articles_modified"]==11,"residual_prior_invalid")
    old=read(ctx,prior["redirect_export"])
    require(old["status"]=="verified_directus_not_deployed" and len(old["routes"])==884,"residual_prior_export_invalid")
    proof=ctx.state["stages"]["0150"]["proof"]
    merge=read(ctx,pin(proof))
    require(merge["status"]=="ok" and merge["checks"]==CHECKS and merge["articles_modified"]==5 and len(merge["results"])==5,"residual_merge_proof")
    pairs={}; preserved={}
    for r in merge["results"]:
        c,d=r["ids"]
        require(c!=d and d not in pairs and r["state"]=="canonical_content_verified","residual_merge_pair_invalid")
        pairs[d]=c
        preserved[c]=list(r["canonical_after"]["legacy_urls"])
    require(len(set(pairs.values()))==5 and not set(pairs)&set(pairs.values()),"residual_merge_chain")
    hist=read(ctx,pin(st["historical_alias_candidates"]))
    suggested={r["id"]:r for r in hist["candidates"]}
    return prior,old,pairs,preserved,suggested

def claims(articles):
    out=collections.defaultdict(set)
    for r in articles:
        for v in [active(r)]+legacy(r):
            p=normalized(v)
            if p: out[p].add(r["id"])
    return out

def build(live,old,pairs,preserved,suggested):
    articles=live["articles"]; byid={r["id"]:r for r in articles}
    require(len(byid)==len(articles),"residual_duplicate_id")
    require(all(c in byid and d in byid and public(byid[c]) for d,c in pairs.items()),"residual_merge_owner_missing")
    original_claims=claims(articles)
    reserved=set(original_claims)
    patches={}
    ids=sorted(r["id"] for r in articles if numeric(r))
    # Prefer historical stable slugs for the same source/date. For proven duplicates use
    # a distinct suffix, never re-use the canonical alias.
    for i in sorted(ids,key=lambda i:(i in pairs,i)):
        r=byid[i]; oldpath=active(r)
        known=suggested.get(i,{})
        a=known.get("proposed_alias")
        if not (isinstance(a,str) and SLUG.fullmatch(a) and known.get("before_alias")==r["alias"] and known.get("date")==r["date"] and known.get("title")==r["title"]):
            a=readable(r)
        if i in pairs: a=a+"-"+str(i)
        stem=a
        n=0
        while "/news/"+a in reserved:
            n+=1
            a=stem+"-"+str(i)+("-"+str(n) if n>1 else "")
        require(SLUG.fullmatch(a),"residual_invalid_slug")
        reserved.add("/news/"+a)
        patches[i]={"alias":a,"legacy_urls":list(dict.fromkeys(legacy(r)+[oldpath]))}
    # Carry forward proven duplicate paths on their canonical record, without removing
    # anything from the duplicate. This is permitted even if the canonical is already readable.
    for d,c in sorted(pairs.items()):
        cr=byid[c]; dr=byid[d]
        require(set(preserved[c])<=set(legacy(cr)),"residual_merge_legacy_missing")
        base=patches.get(c,{"legacy_urls":legacy(cr)})
        combined=list(dict.fromkeys(base["legacy_urls"]+legacy(dr)+([active(dr)] if numeric(dr) else [])))
        if combined!=base["legacy_urls"] or c in patches:
            patches[c]=dict(base,legacy_urls=combined)
    rows=[]
    for i,p in sorted(patches.items()):
        r=byid[i]
        require(set(p)<= {"alias","legacy_urls"} and set(legacy(r))<=set(p["legacy_urls"]),"residual_patch_scope")
        if numeric(r): require("alias" in p and active(r) in p["legacy_urls"],"residual_numeric_not_preserved")
        rows.append({"id":i,"before":route_snapshot(r),"patch":p,"full_before_sha256":digest(r),"merge_target":pairs.get(i),"write_authorized":False})
    after=[dict(r,**patches.get(r["id"],{})) for r in articles]
    require(not any(numeric(r) for r in after),"residual_numeric_remains")
    # Export prior and new legacy claims together; never publish a redirect to drafts.
    routes,excluded=export_routes(after,old,pairs)
    return rows,routes,excluded,ids

def export_routes(articles,old,pairs):
    byid={r["id"]:r for r in articles}
    active_claims=collections.defaultdict(set); legacy_claims=collections.defaultdict(set)
    invalid=[]
    for r in articles:
        p=normalized(active(r))
        if p: active_claims[p].add(r["id"])
        for v in legacy(r):
            p=normalized(v)
            if p: legacy_claims[p].add(r["id"])
            else: invalid.append({"source":v,"owners":[r["id"]],"reason":"unsupported_path"})
    routes=[]; excluded=list(invalid)
    for src,owners in sorted(legacy_claims.items()):
        owners=owners|active_claims.get(src,set())
        effective={pairs.get(i,i) for i in owners}
        if len(effective)!=1:
            excluded.append({"source":src,"owners":sorted(owners),"reason":"ambiguous_distinct_articles"})
            continue
        target_id=next(iter(effective)); target=byid[target_id]
        dest=normalized(active(target))
        if not public(target) or not dest or active_claims.get(dest)!= {target_id}:
            excluded.append({"source":src,"owners":sorted(owners),"reason":"nonpublic_or_invalid_target"})
            continue
        if src in active_claims:
            excluded.append({"source":src,"owners":sorted(owners),"reason":"active_route_preserved"})
            continue
        if src!=dest: routes.append({"id":target_id,"source":src,"target":dest})
    newmap={r["source"]:r for r in routes}
    require(len(newmap)==len(routes) and not set(newmap)&{r["target"] for r in routes},"residual_redirect_chain")
    # Previously published mappings must survive unchanged unless deliberately reviewed.
    require(all(newmap.get(r["source"])==r for r in old["routes"]),"residual_previous_export_drift")
    return routes,excluded

def preview(ctx,spec,report):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","operation"},"residual_preview_spec")
    prior,old,pairs,preserved,suggested=sources(ctx)
    api=Directus(ctx.url,ctx.token); live=read_all(api)
    rows,routes,excluded,ids=build(live,old,pairs,preserved,suggested)
    require(read_all(api)==live,"residual_preview_concurrent_drift")
    p=ctx.root+"/journals/residual-exact.json"; j=ctx.private.write(p,{"rows":rows})
    ep=ctx.root+"/journals/proposed-redirect-export.json"; esha=ctx.private.write(ep,{"routes":routes,"excluded":excluded,"status":"proposal_not_deployed"})
    report.update(operation=PREVIEW,article_count=len(live["articles"]),numeric_before=len(ids),scope_count=len(rows),ready_ids=[r["id"] for r in rows],numeric_ids=ids,status_counts=dict(collections.Counter(r["before"]["status"] for r in rows)),redirect_path_count=len(routes),excluded_counts=dict(collections.Counter(x["reason"] for x in excluded)),live_hashes=hashes(live),journal={"path":p,"sha":j},proposed_export={"path":ep,"sha":esha},articles_modified=0,write_authorized=False)
    print("0170 residual preview: "+str(len(ids))+" numeric aliases; "+str(len(rows))+" proposed patches",flush=True)
    return True

def apply(ctx,spec,report):
    require(ctx.mode=="apply" and set(spec)=={"stage","mode","state_sha","operation","preview","approval"},"residual_apply_spec")
    st=ctx.state["stages"]["0170"]; prev=st["residual_preview"]
    proof=read(ctx,prev)
    require(prev["status"]=="verified" and spec["preview"]==pin(prev) and proof["status"]=="ok" and proof["checks"]==CHECKS and proof["operation"]==PREVIEW and proof["directus_write"] is False,"residual_preview_binding")
    approval={"operation":APPLY,"preview_sha":prev["sha"],"scope_count":proof["scope_count"],"numeric_before":proof["numeric_before"],"redirect_path_count":proof["redirect_path_count"],"preserve_statuses":True,"exclude_ambiguous_and_nonpublic":True}
    require(spec["approval"]==approval==st["residual_approval"],"residual_exact_approval_required")
    prior,old,pairs,preserved,suggested=sources(ctx)
    api=Directus(ctx.url,ctx.token); live=read_all(api)
    rows,routes,excluded,ids=build(live,old,pairs,preserved,suggested)
    require(hashes(live)==proof["live_hashes"] and read(ctx,proof["journal"])["rows"]==rows and read(ctx,proof["proposed_export"])=={"routes":routes,"excluded":excluded,"status":"proposal_not_deployed"} and proof["ready_ids"]==[r["id"] for r in rows] and proof["numeric_ids"]==ids and read_all(api)==live,"residual_apply_drift")
    ctx.private.read("migration/state.json",spec["state_sha"])
    guard="migration/guards/0170/residual-"+prev["sha"]+".json"
    gsha=ctx.private.write(guard,{"operation":APPLY,"run_root":ctx.root,"preview":spec["preview"],"approval":approval,"ready_ids":proof["ready_ids"]})
    report.update(operation=APPLY,guard={"path":guard,"sha":gsha},preview=spec["preview"],approval=approval,scope_count=len(rows),numeric_before=len(ids),articles_modified=0,write_attempted=False,verified_ids=[],results=[])
    expected=live["articles"]
    for offset in range(0,len(rows),25):
        chunk=rows[offset:offset+25]
        ctx.private.read("migration/state.json",spec["state_sha"])
        current=api.many("/items/article",FIELDS)
        require(current==expected,"residual_prewrite_drift")
        ip=ctx.root+"/journals/residual-"+str(offset//25+1).zfill(2)+"-intent.json"
        isha=ctx.private.write(ip,{"rows":chunk,"before_articles_sha256":digest(current)})
        for r in chunk:
            report["directus_write"]=True;report["write_attempted"]=True
            single_request(lambda **kw:api.auth.session.patch(api.base+"/items/article/"+str(r["id"]),**kw),"residual_alias_patch",json=r["patch"])
        after=api.many("/items/article",FIELDS)
        actual=compare_after(current,after,chunk)
        vp=ip.replace("-intent.json","-verified.json")
        vsha=ctx.private.write(vp,{"state":"verified","rows":[{"id":r["id"],"before":r["before"],"after":route_snapshot(actual[r["id"]]),"full_after_sha256":digest(actual[r["id"]])} for r in chunk],"after_articles_sha256":digest(after)})
        report["verified_ids"].extend(r["id"] for r in chunk);report["articles_modified"]+=len(chunk)
        report["results"].append({"intent":{"path":ip,"sha":isha},"verified":{"path":vp,"sha":vsha}})
        expected=after
    final=read_all(api)
    require(final==dict(live,articles=expected) and report["verified_ids"]==proof["ready_ids"] and not any(numeric(r) for r in final["articles"]),"residual_global_readback")
    verified_routes,verified_excluded=export_routes(final["articles"],old,pairs)
    require(verified_routes==routes and verified_excluded==excluded,"residual_export_readback")
    ep=ctx.root+"/journals/complete-redirect-export.json"
    esha=ctx.private.write(ep,{"routes":verified_routes,"excluded":verified_excluded,"status":"verified_directus_not_deployed","source_article_sha256":digest(final["articles"])})
    report.update(global_readback_completed=True,article_count=len(final["articles"]),numeric_after=0,redirect_path_count=len(verified_routes),redirect_export={"path":ep,"sha":esha},excluded_counts=dict(collections.Counter(x["reason"] for x in verified_excluded)),final_live_hashes=hashes(final),nginx_deployed=False)
    print("0170 residual aliases verified: zero numeric aliases",flush=True)
    return True

def run(ctx,spec,report):
    if spec["operation"]==PREVIEW:return preview(ctx,spec,report)
    require(spec["operation"]==APPLY,"residual_operation")
    return apply(ctx,spec,report)
