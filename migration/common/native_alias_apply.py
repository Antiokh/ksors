"""Site-native alias normalization. Preserve one known ambiguous legacy path without redirecting it."""
import collections
import re
from migration.common.runtime import require
from migration.common.storage import Directus
from migration.common.recovered_image_apply import single_request
from migration.common.editorial_category import pin
from migration.common.alias_apply import read, digest, hashes, read_all, compare_after, route_snapshot, CHECKS

PREVIEW="native_alias_preview"
APPLY="native_alias_apply"

def load_plan(ctx,spec):
    st=ctx.state["stages"]["0170"]
    require(spec["plan"]==pin(st["native_plan"]),"native_plan_pin")
    p=read(ctx,spec["plan"])
    require(p["stage"]=="0170" and p["directus_write"] is False and p["counts"]=={"published_native":12,"change":11,"redirect":10,"ambiguous":1,"already_normal":1},"native_plan_scope")
    require(p["source_apply"]==pin(st["import_apply"]),"native_import_binding")
    prior=read(ctx,p["source_apply"])
    require(prior["status"]=="ok" and prior["checks"]==CHECKS and prior["operation"]=="alias_apply" and prior["global_readback_completed"] is True and prior["articles_modified"]==437,"native_import_unverified")
    inv=read(ctx,p["source_inventory"])
    protected={r["id"]:r for r in inv["protected_records"] if r["status"]=="published"}
    rows=p["rows"]; ids={r["id"] for r in rows}
    require(len(rows)==len(ids)==11 and len(protected)==12 and len(p["unchanged"])==1 and ids|{r["id"] for r in p["unchanged"]}==set(protected),"native_inventory_scope")
    require(all(r==protected[r["id"]] for r in p["unchanged"]),"native_unchanged_binding")
    require(not ids.intersection(prior["verified_ids"]),"native_import_overlap")
    for r in rows:
        b=r["before"]; src="/news/"+b["alias"]; dst="/news/"+r["patch"]["alias"]; original=protected[r["id"]]
        require(b["id"]==r["id"] and b["status"]=="published" and not b["hidden"] and b["alias"]==original["alias"] and b["title"]==original["title"] and b["legacy_urls"]==[],"native_source_mismatch")
        require(re.fullmatch(r"/news/[0-9]+",src) and re.fullmatch(r"/news/[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9]+(?:-[a-z0-9]+)*",dst) and r["patch"]["alias"].startswith(b["date"][:10]+"-"),"native_slug_invalid")
        require(r["old_path"]==src and r["new_path"]==dst and r["patch"]=={"alias":r["patch"]["alias"],"legacy_urls":[src]} and r["write_authorized"] is False,"native_patch_scope")
        require(type(r["redirect"]) is bool and (r["conflicting_active_owner"] is None if r["redirect"] else type(r["conflicting_active_owner"]) is int),"native_collision_policy")
    require(len({r["new_path"] for r in rows})==11 and len({r["old_path"] for r in rows})==11 and sum(r["redirect"] for r in rows)==10,"native_duplicate_path")
    return p,prior

def validate(live,p,prior):
    # Require the entire verified baseline; no concurrent editorial writes.
    require(hashes(live)==prior["final_live_hashes"],"native_live_baseline_drift")
    articles=live["articles"]; byid={r["id"]:r for r in articles}
    require(len(articles)==len(byid)==508,"native_live_count")
    active=collections.defaultdict(set); legacy=collections.defaultdict(set)
    for r in articles:
        if isinstance(r["alias"],str): active["/news/"+r["alias"]].add(r["id"])
        paths=r["legacy_urls"] or []
        require(isinstance(paths,list) and all(isinstance(v,str) for v in paths),"native_legacy_type")
        for v in paths: legacy[v.rstrip("/")].add(r["id"])
    for r in p["rows"]:
        i=r["id"]; before=byid[i]
        require(route_snapshot(before)==route_snapshot(r["before"]),"native_record_drift")
        old=r["old_path"]; new=r["new_path"]
        owners={i} if r["redirect"] else {i,r["conflicting_active_owner"]}
        require(active[old]==owners and not legacy[old] and not active[new] and not legacy[new],"native_route_ownership_drift")
        if not r["redirect"]:
            other=byid[r["conflicting_active_owner"]]
            require(other["status"]=="published" and not other["hidden"],"native_other_owner_invalid")
    return byid

def preview(ctx,spec,report):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","operation","plan"},"native_preview_spec")
    p,prior=load_plan(ctx,spec)
    api=Directus(ctx.url,ctx.token); live=read_all(api)
    byid=validate(live,p,prior)
    require(read_all(api)==live,"native_preview_concurrent_drift")
    rows=[dict(r,full_before_sha256=digest(byid[r["id"]])) for r in p["rows"]]
    path=ctx.root+"/journals/native-exact.json"
    j=ctx.private.write(path,{"rows":rows})
    report.update(operation=PREVIEW,plan=spec["plan"],scope_count=11,redirect_path_count=10,ambiguous_count=1,ready_ids=[r["id"] for r in rows],live_hashes=hashes(live),journal={"path":path,"sha":j},article_count=508,articles_modified=0,write_authorized=False)
    print("0170 native preview: 11 changes, 10 safe redirects, one retained ambiguous legacy path",flush=True)
    return True

def apply(ctx,spec,report):
    require(ctx.mode=="apply" and set(spec)=={"stage","mode","state_sha","operation","plan","preview","approval"},"native_apply_spec")
    st=ctx.state["stages"]["0170"]; prev=st["native_preview"]
    approval={"operation":APPLY,"preview_sha":prev["sha"],"scope_count":11,"redirect_path_count":10,"ambiguous_count":1,"retain_ambiguous_legacy_without_redirect":True}
    require(prev["status"]=="verified" and spec["preview"]==pin(prev) and spec["approval"]==approval==st["native_approval"],"native_exact_approval_required")
    proof=read(ctx,prev)
    require(proof["status"]=="ok" and proof["checks"]==CHECKS and proof["operation"]==PREVIEW and proof["directus_write"] is False and proof["plan"]==spec["plan"] and proof["scope_count"]==11 and proof["redirect_path_count"]==10 and proof["ambiguous_count"]==1,"native_preview_proof")
    p,prior=load_plan(ctx,spec); rows=p["rows"]
    api=Directus(ctx.url,ctx.token); live=read_all(api)
    byid=validate(live,p,prior)
    exact=[dict(r,full_before_sha256=digest(byid[r["id"]])) for r in rows]
    require(read(ctx,proof["journal"])["rows"]==exact and proof["ready_ids"]==[r["id"] for r in rows] and hashes(live)==proof["live_hashes"] and read_all(api)==live,"native_apply_drift")
    ctx.private.read("migration/state.json",spec["state_sha"])
    guard="migration/guards/0170/native-"+prev["sha"]+".json"
    guard_sha=ctx.private.write(guard,{"operation":APPLY,"run_root":ctx.root,"plan":spec["plan"],"preview":spec["preview"],"approval":approval,"ready_ids":proof["ready_ids"]})
    ip=ctx.root+"/journals/native-intent.json"
    isha=ctx.private.write(ip,{"rows":exact,"before_articles_sha256":digest(live["articles"])})
    report.update(operation=APPLY,guard={"path":guard,"sha":guard_sha},intent={"path":ip,"sha":isha},plan=spec["plan"],preview=spec["preview"],approval=approval,scope_count=11,articles_modified=0,write_attempted=False,verified_ids=[])
    for r in rows:
        report["directus_write"]=True; report["write_attempted"]=True
        single_request(lambda **kw:api.auth.session.patch(api.base+"/items/article/"+str(r["id"]),**kw),"native_alias_patch",json=r["patch"])
    final=read_all(api)
    require(all(final[k]==v for k,v in live.items() if k!="articles"),"native_other_collections_changed")
    actual=compare_after(live["articles"],final["articles"],rows)
    verified=[{"id":r["id"],"before":route_snapshot(byid[r["id"]]),"after":route_snapshot(actual[r["id"]]),"redirect":r["redirect"],"conflicting_active_owner":r["conflicting_active_owner"]} for r in rows]
    vp=ctx.root+"/journals/native-verified.json"; vsha=ctx.private.write(vp,{"state":"verified","rows":verified})
    report.update(articles_modified=11,verified_ids=[r["id"] for r in rows],verified={"path":vp,"sha":vsha})
    imported=read(ctx,prior["redirect_export"])
    require(imported["status"]=="verified_directus_not_deployed" and len(imported["routes"])==874,"native_prior_export_invalid")
    routes=list(imported["routes"]); ambiguous=[]
    for r in rows:
        a=actual[r["id"]]; src=r["old_path"]; dst="/news/"+a["alias"]
        require(src in a["legacy_urls"],"native_old_path_not_preserved")
        if r["redirect"]: routes.append({"id":r["id"],"source":src,"target":dst})
        else:
            require(actual[r["conflicting_active_owner"]]["alias"]==src.removeprefix("/news/"),"native_active_owner_changed")
            ambiguous.append({"id":r["id"],"source":src,"new_path":dst,"active_owner":r["conflicting_active_owner"]})
    sources={r["source"] for r in routes}; targets={r["target"] for r in routes}
    require(len(routes)==len(sources)==884 and not sources&targets and not any(r["source"] in sources for r in ambiguous),"native_export_collision")
    # Verify every exported redirect against the final live canonical and legacy values.
    for r in routes:
        a=actual[r["id"]]
        require(r["target"]=="/news/"+a["alias"] and r["source"] in {v.rstrip("/") for v in a["legacy_urls"]},"native_export_readback")
    ep=ctx.root+"/journals/combined-redirect-export.json"
    esha=ctx.private.write(ep,{"routes":routes,"ambiguous":ambiguous,"status":"verified_directus_not_deployed","source_article_sha256":digest(final["articles"])})
    report.update(global_readback_completed=True,article_count=508,redirect_export={"path":ep,"sha":esha},redirect_path_count=884,ambiguous_count=1,final_live_hashes=hashes(final),nginx_deployed=False)
    print("0170 native apply verified: 11; combined export 884",flush=True)
    return True

def run(ctx,spec,report):
    if spec["operation"]==PREVIEW:return preview(ctx,spec,report)
    require(spec["operation"]==APPLY,"native_operation")
    return apply(ctx,spec,report)
