"""0170 read-only alias ownership, history and public HTTP preview."""
import base64
import collections
import concurrent.futures
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urlsplit
import requests
from migration.common.runtime import require, request, GH, blob_sha, encode
from migration.common.storage import Directus, sha
from migration.pipeline import verify_proof

ORIGIN="https://sunarodnici.rs"
SLUG=re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
ROUTE=re.compile(r"/(?:news/[a-z0-9-]+|[0-9]{4}/[0-9]{2}/[0-9]{2}/[0-9]+)")
RULE=re.compile(r"location = (/\S+) \{ return 302 https://sunarodnici\.rs/news/([a-z0-9-]+)\$is_args\$args; \}")
FIELDS="id,status,title,alias,date,hidden,legacy_urls,updated_at"

def pin(x): return {k:x[k] for k in ("path","sha")}
def read(ctx,x): return ctx.private.read(x["path"],x["sha"])[0]

def norm(v):
    if not isinstance(v,str): return None
    p=v.rstrip("/")
    return p if ROUTE.fullmatch(p) else None

def article_path(r):
    a=r.get("alias")
    return norm("/news/"+a) if isinstance(a,str) else None

def parse_config(raw):
    exact={}
    for line in raw.splitlines():
        if not line.strip() or line.startswith("#"): continue
        m=RULE.fullmatch(line)
        require(m is not None and norm(m[1]) is not None and SLUG.fullmatch(m[2]),"invalid_historical_rule")
        require(m[1] not in exact,"duplicate_exact_rule")
        exact[m[1]]=m[2]
    paths={}
    for p,s in exact.items():
        n=norm(p)
        require(n not in paths or paths[n]==s,"historical_slash_conflict")
        paths[n]=s
    require(all(exact.get(p)==s==exact.get(p+"/") for p,s in paths.items()),"missing_slash_variant")
    return exact,paths

def raw_config(ctx,p):
    obj=request(GH+"/contents/"+p["path"]+"?ref=main",ctx.private.token,github=True)
    raw=base64.b64decode(obj["content"])
    require(obj["sha"]==p["sha"]==blob_sha(raw),"historical_config_sha_mismatch")
    return raw.decode("utf-8")

def build_plan(rows,candidates,history,merged,protected,duplicates,legal):
    byid={r["id"]:r for r in rows}
    require(len(byid)==len(rows),"duplicate_article_id")
    canonical={d:c for c,d in merged}
    active=collections.defaultdict(set)
    legacy=collections.defaultdict(set)
    invalid=[]
    for r in rows:
        i=r["id"]
        p=article_path(r)
        if p: active[p].add(i)
        else: invalid.append({"id":i,"field":"alias","value":r.get("alias")})
        v=r.get("legacy_urls")
        if v is None: v=[]
        if not isinstance(v,list):
            invalid.append({"id":i,"field":"legacy_urls","value":v})
            continue
        for a in v:
            p=norm(a)
            if p: legacy[p].add(i)
            else: invalid.append({"id":i,"field":"legacy_urls","value":a})
    owners=lambda p:active.get(p,set())|legacy.get(p,set())
    slugs=collections.defaultdict(set)
    for c in candidates:
        if c.get("proposed_alias"): slugs[c["proposed_alias"]].add(c["id"])
    decisions=[]
    for c in candidates:
        i=c["id"]; r=byid.get(i); s=c.get("proposed_alias"); reasons=[]
        if not r: reasons.append("missing_live_article")
        elif r["status"]!="published" or r.get("hidden") or i in protected|duplicates:
            reasons.append("protected_draft_hidden_or_duplicate")
        if r and any(r.get(k)!=c[v] for k,v in (("alias","before_alias"),("date","date"),("title","title"))):
            reasons.append("candidate_snapshot_drift")
        if i in legal: reasons.append("legal_destination_deferred")
        if not s or not SLUG.fullmatch(s) or not re.match(r"^\d{4}-\d{2}-\d{2}-",s):
            reasons.append("missing_or_invalid_candidate")
        elif len(slugs[s])!=1 or owners("/news/"+s)-{i}:
            reasons.append("target_already_claimed")
        old=norm(c["old_path"])
        if old is None or owners(old)-{i}: reasons.append("old_route_ownership_conflict")
        if any(x["id"]==i for x in invalid): reasons.append("unrecognized_live_alias_or_legacy")
        decisions.append({"id":i,"title":c["title"],"before":r,"proposed_alias":s,"state":"blocked" if reasons else "candidate","reasons":reasons,"write_authorized":False})
    proposed={x["id"]:x["proposed_alias"] for x in decisions if x["state"]=="candidate"}
    routes=[]
    blocked=set()
    for p in sorted(set(history)|set(active)|set(legacy)):
        h=history.get(p)
        hist=slugs.get(h,set())
        live=owners(p)
        claims={canonical.get(i,i) for i in hist|live}
        i=next(iter(claims)) if len(claims)==1 else None
        reason=None
        if not claims or len(claims)!=1: reason="unresolved_or_ambiguous_owner"
        elif h and not hist: reason="historical_target_unmatched"
        elif i not in proposed: reason="owner_outside_candidate_scope"
        elif live & duplicates: reason="duplicate_route_retirement_deferred"
        elif p=="/news/"+proposed[i]: reason="already_canonical"
        if reason not in (None,"already_canonical"): blocked.update(claims&proposed.keys())
        routes.append({"source":p,"historical_target":h,"active_owners":sorted(active.get(p,set())),"legacy_owners":sorted(legacy.get(p,set())),"claimed_owners":sorted(claims),"target":"/news/"+proposed[i] if reason is None else None,"reason":reason,"write_authorized":False})
    for d in decisions:
        if d["id"] in blocked:
            d["state"]="blocked"
            d["reasons"].append("one_or_more_routes_unresolved")
    for r in routes:
        if r["target"] and blocked.intersection(r["claimed_owners"]):
            r["target"]=None
            r["reason"]="owner_has_unresolved_route"
    return decisions,routes,invalid

class Metadata(HTMLParser):
    def __init__(self):
        super().__init__(); self.canonical=[]; self.robots=[]; self.title=[]; self.in_title=False
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="link" and "canonical" in (a.get("rel") or "").lower().split(): self.canonical.append(a.get("href"))
        if tag=="meta" and (a.get("name") or "").lower()=="robots": self.robots.append(a.get("content"))
        if tag=="title": self.in_title=True
    def handle_endtag(self,tag):
        if tag=="title": self.in_title=False
    def handle_data(self,data):
        if self.in_title: self.title.append(data)

def probe(path):
    try:
        with requests.get(ORIGIN+path,timeout=(6,12),allow_redirects=False,stream=True,headers={"User-Agent":"ksors-route-preview","Cache-Control":"no-cache"}) as r:
            out={"path":path,"status":r.status_code,"location":r.headers.get("Location"),"content_type":r.headers.get("Content-Type"),"x_robots_tag":r.headers.get("X-Robots-Tag")}
            raw=bytearray()
            for block in r.iter_content(16384):
                raw.extend(block)
                if len(raw)>2*1024*1024:
                    out["body_truncated"]=True; break
            out["bytes_read"]=len(raw)
            if "html" in (out["content_type"] or "").lower():
                p=Metadata(); p.feed(raw.decode("utf-8","replace"))
                out.update(canonical=p.canonical,robots=p.robots,title="".join(p.title))
            if path=="/sitemap.xml" or path.startswith("/sitemap"):
                if r.status_code==200 and not out.get("body_truncated"):
                    try:
                        root=ET.fromstring(raw)
                        out["xml_type"]=root.tag.split("}")[-1]
                        out["locations"]=[e.text for e in root.findall(".//{*}loc") if e.text]
                    except ET.ParseError: out["xml_error"]=True
            return out
    except (requests.RequestException,ValueError) as e:
        return {"path":path,"error":type(e).__name__}

def run(ctx,spec,report):
    if spec.get("operation") in ("residual_alias_preview","residual_alias_apply"):
        from migration.common.residual_alias_apply import run as residual
        return residual(ctx,spec,report)
    if spec.get("operation") in ("native_alias_preview","native_alias_apply"):
        from migration.common.native_alias_apply import run as native
        return native(ctx,spec,report)
    if spec.get("operation") in ("alias_exact_preview","alias_apply"):
        from migration.common.alias_apply import run as guarded
        return guarded(ctx,spec,report)
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","operation","candidates"} and spec["operation"]=="alias_preview","invalid_alias_preview")
    state=ctx.state["stages"]
    checkpoint=state["0170"]["historical_alias_candidates"]
    require(spec["candidates"]==pin(checkpoint),"candidate_pin_mismatch")
    plan=read(ctx,checkpoint)
    require(plan["stage"]=="0170" and plan["directus_write"] is False and plan["counts"]==checkpoint["counts"] and plan["source_config"]==checkpoint["source_config"] and plan["category_apply_proof"]==pin(state["0160"]["category_residual_apply"]),"candidate_proof_mismatch")
    candidates=plan["candidates"]+plan["conflicts"]
    require(len(plan["candidates"])==455 and len(plan["conflicts"])==3 and len({c["id"] for c in candidates})==458,"candidate_scope_mismatch")
    inv=read(ctx,state["0160"]["inventory"])
    protected=set(inv["protected_ids"]); duplicates=set(inv["deferred_duplicate_ids"]); drafts=set(inv["current_draft_ids"])
    merge=verify_proof(ctx.private,state["0150"]["proof"])
    merged=[tuple(r["ids"]) for r in merge["results"]]
    require(set(d for c,d in merged)==duplicates and len(protected)==18 and len(drafts)==27 and not ({c["id"] for c in candidates}&(protected|duplicates|drafts)),"protected_scope_mismatch")
    exact,history=parse_config(raw_config(ctx,plan["source_config"]))
    require(len(exact)==1854 and len(history)==927 and len(set(history.values()))==470,"historical_rule_scope")
    api=Directus(ctx.url,ctx.token)
    rows=api.many("/items/article",FIELDS)
    pages=api.many("/items/page","id,status,alias")
    categories=api.many("/items/article_category","id,status,alias")
    scope={c["id"] for c in candidates}|protected|duplicates|drafts
    require(len(rows)==508 and {r["id"] for r in rows}==scope,"live_route_scope_drift")
    legal={c["id"] for c in candidates if c["legal_reference_deferred"]}
    require(len(legal)==13,"legal_scope_drift")
    decisions,routes,invalid=build_plan(rows,candidates,history,merged,protected,duplicates,legal)
    byid={r["id"]:r for r in rows}
    merge_checks=[]
    for r in merge["results"]:
        c,d=r["ids"]; actual=byid[c].get("legacy_urls") or []; expected=r["canonical_after"].get("legacy_urls") or []
        merge_checks.append({"canonical":c,"duplicate":d,"expected_legacy":expected,"actual_legacy":actual,"preserved":isinstance(actual,list) and set(expected)<=set(actual)})
    ordered=sorted(plan["candidates"],key=lambda x:x["id"])
    sample=ordered[::max(1,len(ordered)//10)][:11]
    paths={"/","/news","/robots.txt","/sitemap.xml","/news/ksors-route-preview-nonexistent-000000"}
    for c in sample+plan["conflicts"]:
        paths.add(c["old_path"])
        if c.get("proposed_alias"): paths.add("/news/"+c["proposed_alias"])
    for r in merge["results"]:
        for redir in r["redirects_pending"]: paths.update((redir["source"],redir["target"]))
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool: http=list(pool.map(probe,sorted(paths)))
    sitemap=next(x for x in http if x["path"]=="/sitemap.xml")
    child_paths=[]
    if sitemap.get("xml_type")=="sitemapindex":
        for u in sitemap.get("locations",[]):
            q=urlsplit(u)
            if q.scheme=="https" and q.netloc=="sunarodnici.rs" and q.path.startswith("/sitemap") and not q.query and not q.fragment: child_paths.append(q.path)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool: http.extend(pool.map(probe,sorted(set(child_paths))[:20]))
    locations={u for x in http if x.get("xml_type")=="urlset" for u in x.get("locations",[])}
    current_in_sitemap=[r["id"] for r in rows if article_path(r) and ORIGIN+article_path(r) in locations]
    require(api.many("/items/article",FIELDS)==rows and api.many("/items/page","id,status,alias")==pages and api.many("/items/article_category","id,status,alias")==categories,"live_route_concurrent_drift")
    journals=[]
    for name,items in [("live",rows),("candidates",decisions),("routes",routes),("http",http)]:
        for offset in range(0,len(items),50):
            p=ctx.root+"/journals/"+name+"-"+str(offset//50+1).zfill(2)+".json"
            journals.append({"path":p,"sha":ctx.private.write(p,{"rows":items[offset:offset+50]})})
    diag={"pages":pages,"categories":categories,"invalid_values":invalid,"merge_checks":merge_checks,"protected_ids":sorted(protected),"duplicate_ids":sorted(duplicates),"draft_ids":sorted(drafts),"legal_ids":sorted(legal),"sitemap_current_ids":current_in_sitemap,"sitemap_child_count":len(set(child_paths))}
    p=ctx.root+"/journals/diagnostics.json"
    journals.append({"path":p,"sha":ctx.private.write(p,diag)})
    report.update(operation="alias_preview",article_count=len(rows),candidate_count=len(decisions),candidate_states=dict(collections.Counter(x["state"] for x in decisions)),route_count=len(routes),route_reasons=dict(collections.Counter(x["reason"] or "proposed" for x in routes)),http_probe_count=len(http),http_status_counts=dict(collections.Counter(str(x.get("status","error")) for x in http)),sitemap_url_count=len(locations),sitemap_current_article_count=len(current_in_sitemap),live_route_sha256=sha(encode(rows)),journal_count=len(journals),journals=journals,ready_ids=[],articles_modified=0,directus_write=False,write_authorized=False,scope_limitations=["HTTP checks are representative, not exhaustive. HTTP 200 alone does not establish route ownership.","Frontend legacy_urls fallback and zero-gap cutover require separate proof; no redirect deployment or duplicate retirement.","Legal aliases deferred; no category, cover or content changes."])
    print("0170 route preview: inventory and representative HTTP probes recorded",flush=True)
    return True
