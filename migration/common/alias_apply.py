"""Guarded independent alias migration. No Nginx dependency; operator accepts temporary 404s."""
import collections
import re
from migration.common.runtime import require, encode
from migration.common.storage import Directus, sha
from migration.common.recovered_image_apply import single_request
from migration.common.editorial_category_additions import read_live, FIELDS
from migration.common.editorial_category import pin

PREVIEW="alias_exact_preview"
APPLY="alias_apply"
CHECKS={"request":"ok","dependencies":"ok","directus_auth":"ok","stage":"ok"}
AUDIT={"updated_at","user_updated"}
ROUTE_FIELDS=("id","status","title","alias","date","hidden","legacy_urls","updated_at")
COUNT=437

def read(ctx,p): return ctx.private.read(p["path"],p["sha"])[0]
def digest(v): return sha(encode(v))
def hashes(live): return {k:digest(v) for k,v in live.items()}
def route_snapshot(r): return {k:r[k] for k in ROUTE_FIELDS if k!="updated_at"}
def route_key(p):
    return p.rstrip("/") if isinstance(p,str) else None

def load_plan(ctx,spec):
    st=ctx.state["stages"]["0170"]
    p=pin(st["independent_plan"])
    require(spec["plan"]==p,"alias_plan_binding")
    plan=read(ctx,p)
    require(plan["stage"]=="0170" and plan["directus_write"] is False and plan["source_preview"]==pin(st["preview_result"]) and plan["counts"]=={"articles":437,"paths":874,"blocked":21},"alias_plan_scope")
    proof=read(ctx,plan["source_preview"])
    require(proof["status"]=="ok" and proof["checks"]==CHECKS and proof["directus_write"] is False and proof["candidate_states"]=={"candidate":437,"blocked":21} and proof["article_count"]==508,"alias_source_preview_invalid")
    require(plan["candidate_journals"]==[j for j in proof["journals"] if "/candidates-" in j["path"]],"alias_source_journals_binding")
    candidates=[]
    for j in plan["candidate_journals"]: candidates.extend(read(ctx,j)["rows"])
    good={r["id"]:r for r in candidates if r["state"]=="candidate"}
    require(len(candidates)==458 and len(good)==COUNT,"alias_source_candidate_count")
    rows=plan["rows"]
    require(len(rows)==COUNT and {r["id"] for r in rows}==set(good),"alias_exact_ids")
    sources=set(); targets=set()
    for r in rows:
        c=good[r["id"]]; old="/news/"+c["before"]["alias"]; new="/news/"+c["proposed_alias"]
        before=c["before"]; legacy=before["legacy_urls"]
        require(r["before"]==before and r["title"]==c["title"] and r["old_path"]==old and r["new_path"]==new and r["write_authorized"] is False,"alias_source_row_drift")
        require(re.fullmatch(r"/news/[0-9]+",old) and re.fullmatch(r"/news/[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9]+(?:-[a-z0-9]+)*",new),"alias_invalid_path")
        require(isinstance(legacy,list) and all(isinstance(p,str) for p in legacy),"alias_legacy_invalid")
        expected=list(dict.fromkeys(legacy+[old]))
        require(r["patch"]=={"alias":c["proposed_alias"],"legacy_urls":expected},"alias_unapproved_patch")
        paths=set(r["legacy_paths"])
        require(len(paths)==2 and old in paths and paths=={route_key(p) for p in legacy+[old]} and not (sources&paths) and new not in targets,"alias_route_scope")
        sources.update(paths); targets.add(new)
    require(len(sources)==874 and not sources&targets,"alias_route_collision")
    # Fresh full route snapshot must match the prior complete route inventory.
    historic=[]
    for j in proof["journals"]:
        if "/live-" in j["path"]: historic.extend(read(ctx,j)["rows"])
    require(len(historic)==508 and digest(historic)==proof["live_route_sha256"],"alias_route_inventory_mismatch")
    return rows,historic

def read_all(api):
    live=read_live(api)
    live["pages"]=api.many("/items/page","id,status,alias")
    return live

def validate_live(live,rows,historic):
    articles=live["articles"]
    require(len(articles)==508 and len({r["id"] for r in articles})==508,"alias_live_scope")
    byid={r["id"]:r for r in articles}
    require({r["id"]:route_snapshot(r) for r in historic}=={i:route_snapshot(r) for i,r in byid.items()},"alias_live_route_drift")
    claims=collections.defaultdict(set)
    for r in articles:
        if isinstance(r["alias"],str): claims["/news/"+r["alias"]].add(r["id"])
        legacy=r["legacy_urls"] or []
        require(isinstance(legacy,list) and all(isinstance(p,str) for p in legacy),"alias_live_legacy_invalid")
        for p in legacy: claims[route_key(p)].add(r["id"])
    for r in rows:
        i=r["id"]
        require(byid[i]["status"]=="published" and not byid[i]["hidden"],"alias_protected")
        require(not claims.get(r["new_path"]) and all(claims.get(p,set())=={i} for p in r["legacy_paths"]),"alias_live_route_collision")
    return byid

def compare_after(before,after,chunk):
    expected={r["id"]:r for r in before}
    actual={r["id"]:r for r in after}
    require(len(actual)==len(after)==len(expected)==len(before) and set(expected)==set(actual),"alias_readback_scope")
    patches={r["id"]:r["patch"] for r in chunk}
    for i,old in expected.items():
        new=actual[i]
        if i not in patches:
            require(old==new,"alias_unrelated_record_changed")
        else:
            require(set(old)==set(new) and all(new[k]==v for k,v in patches[i].items()) and all(new[k]==v for k,v in old.items() if k not in AUDIT and k not in patches[i]),"alias_readback_mismatch")
    return actual

def preview(ctx,spec,report):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","operation","plan"},"alias_preview_spec")
    rows,historic=load_plan(ctx,spec)
    api=Directus(ctx.url,ctx.token)
    live=read_all(api)
    byid=validate_live(live,rows,historic)
    require(read_all(api)==live,"alias_preview_concurrent_drift")
    journals=[]
    for offset in range(0,len(rows),50):
        chunk=rows[offset:offset+50]
        data={"rows":[dict(r,full_before_sha256=digest(byid[r["id"]])) for r in chunk]}
        p=ctx.root+"/journals/exact-"+str(offset//50+1).zfill(2)+".json"
        journals.append({"path":p,"sha":ctx.private.write(p,data)})
    report.update(operation=PREVIEW,plan=spec["plan"],scope_count=COUNT,redirect_path_count=874,ready_ids=[r["id"] for r in rows],live_hashes=hashes(live),journal_count=len(journals),journals=journals,article_count=508,articles_modified=0,write_authorized=False,nginx_required_before_apply=False,temporary_404_risk_accepted=True)
    print("0170 exact alias preview: 437 rows, 874 paths; no production writes",flush=True)
    return True

def apply(ctx,spec,report):
    require(ctx.mode=="apply" and set(spec)=={"stage","mode","state_sha","operation","plan","preview","approval"},"alias_apply_spec")
    st=ctx.state["stages"]["0170"]; prev=st["exact_preview"]
    approval={"operation":APPLY,"preview_sha":prev["sha"],"scope_count":COUNT,"redirect_path_count":874,"temporary_404_risk_accepted":True}
    require(prev["status"]=="verified" and spec["preview"]==pin(prev) and spec["approval"]==approval==st["apply_approval"],"alias_exact_approval_required")
    proof=read(ctx,prev)
    require(proof["operation"]==PREVIEW and proof["status"]=="ok" and proof["checks"]==CHECKS and proof["directus_write"] is False and proof["plan"]==spec["plan"] and proof["scope_count"]==COUNT and proof["redirect_path_count"]==874,"alias_exact_preview_invalid")
    rows,historic=load_plan(ctx,spec)
    require(proof["ready_ids"]==[r["id"] for r in rows],"alias_exact_preview_ids")
    api=Directus(ctx.url,ctx.token)
    live=read_all(api)
    byid=validate_live(live,rows,historic)
    exact=[]
    for j in proof["journals"]: exact.extend(read(ctx,j)["rows"])
    require(exact==[dict(r,full_before_sha256=digest(byid[r["id"]])) for r in rows] and hashes(live)==proof["live_hashes"] and read_all(api)==live,"alias_apply_snapshot_drift")
    ctx.private.read("migration/state.json",spec["state_sha"])
    guard="migration/guards/0170/alias-"+prev["sha"]+".json"
    guard_sha=ctx.private.write(guard,{"operation":APPLY,"run_root":ctx.root,"plan":spec["plan"],"preview":spec["preview"],"approval":approval,"ready_ids":proof["ready_ids"]})
    report.update(operation=APPLY,guard={"path":guard,"sha":guard_sha},plan=spec["plan"],preview=spec["preview"],approval=approval,scope_count=COUNT,redirect_path_count=874,verified_ids=[],articles_modified=0,write_attempted=False,results=[])
    expected=live["articles"]
    for offset in range(0,len(rows),40):
        chunk=rows[offset:offset+40]
        ctx.private.read("migration/state.json",spec["state_sha"])
        current=api.many("/items/article",FIELDS)
        require(current==expected,"alias_batch_prewrite_drift")
        before={r["id"]:r for r in current}
        stem=ctx.root+"/journals/apply-"+str(offset//40+1).zfill(2)
        ip=stem+"-intent.json"
        intent_sha=ctx.private.write(ip,{"rows":[dict(r,full_before_sha256=digest(before[r["id"]])) for r in chunk],"before_articles_sha256":digest(current)})
        for r in chunk:
            report["directus_write"]=True; report["write_attempted"]=True
            single_request(lambda **kw:api.auth.session.patch(api.base+"/items/article/"+str(r["id"]),**kw),"alias_patch",json=r["patch"])
        after=api.many("/items/article",FIELDS)
        actual=compare_after(current,after,chunk)
        vp=stem+"-verified.json"
        verified={"state":"verified","ids":[r["id"] for r in chunk],"intent":{"path":ip,"sha":intent_sha},"rows":[{"id":r["id"],"before":route_snapshot(before[r["id"]]),"after":route_snapshot(actual[r["id"]]),"full_after_sha256":digest(actual[r["id"]])} for r in chunk],"after_articles_sha256":digest(after)}
        vsha=ctx.private.write(vp,verified)
        report["verified_ids"].extend(verified["ids"]); report["articles_modified"]+=len(chunk)
        report["results"].append({"ids":verified["ids"],"intent":{"path":ip,"sha":intent_sha},"verified":{"path":vp,"sha":vsha}})
        expected=after
        print("0170 aliases verified: "+str(len(report["verified_ids"]))+"/437",flush=True)
    final=read_all(api)
    require(final==dict(live,articles=expected) and report["verified_ids"]==proof["ready_ids"],"alias_global_readback")
    byid={r["id"]:r for r in final["articles"]}
    # Export only the routes from verified final Directus records.
    routes=[]
    for r in rows:
        actual=byid[r["id"]]
        require(actual["alias"]==r["patch"]["alias"] and actual["legacy_urls"]==r["patch"]["legacy_urls"],"alias_export_readback")
        for p in sorted({route_key(p) for p in actual["legacy_urls"]}):
            routes.append({"id":r["id"],"source":p,"target":"/news/"+actual["alias"]})
    require(len(routes)==874 and len({r["source"] for r in routes})==874,"alias_export_count")
    p=ctx.root+"/journals/verified-redirect-export.json"
    esha=ctx.private.write(p,{"routes":routes,"status":"verified_directus_not_deployed","source_article_sha256":digest(expected)})
    report.update(global_readback_completed=True,article_count=508,redirect_export={"path":p,"sha":esha},final_live_hashes=hashes(final),categories_modified=0,files_uploaded=0,file_records_deleted=0,nginx_deployed=False)
    return True

def run(ctx,spec,report):
    if spec["operation"]==PREVIEW: return preview(ctx,spec,report)
    require(spec["operation"]==APPLY,"alias_operation")
    return apply(ctx,spec,report)
