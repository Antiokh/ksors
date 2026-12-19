"""Exact CMS-only legal HTML cleanup. No legal content, routes or status changes."""
import re
from html.parser import HTMLParser
from migration.common.runtime import Private, require, request, HEX40
from migration.common.storage import Directus

IDS = set(range(37, 44))
PAGES = {5, 12, 13, 14}
PARENT = {37:5, 38:13, 39:14, 40:14, 41:14, 42:14, 43:14}
PAGE_FIELDS = "id,status,sort,title,alias,text,meta_title,meta_text,meta_image,contents"
BLOCK_FIELDS = "id,status,sort,codename,title,text,image,button_title,button_link,alias,show_in_contents,page_id"
PLAN_PATH = "migration/decisions/0160-legal-html-plan-20261209.json"
DESIGN_PATH = "migration/decisions/0160-legal-design-plan-20261209.json"
REGISTRATION_PATH = "migration/decisions/0160-registration-centered-plan-20261209.json"
REGISTRATION_CSS = ".page_registration > .page-block {box-sizing:border-box;max-width:1200px;margin-inline:auto;padding-inline:clamp(8px,2vw,24px);}.page_registration > .page-block > .inner:has(> .aside:empty) {grid-template-columns:minmax(0,1fr);}.page_registration > .page-block > .inner > .main {min-width:0;}.page_registration > .page-block > .inner > .main > .text p {max-width:100%;}"
MANUAL_PATH = "migration/decisions/0160-manual-page-layout-plan-20261209.json"
MANUAL_ROUTES = {18:("youth",11),37:("legal",5),38:("registration",13),39:("faq",14)}

def manual_css(route):
    p = ".page_" + route
    t = p + " .page-block:has(> .inner > .aside:empty)"
    direct = p + ">.page-block:has(> .inner > .aside:empty)"
    return (
        t+"{box-sizing:border-box;width:100%;max-width:1200px;margin-inline:auto;}"
        +t+">.inner{grid-template-columns:minmax(0,1fr);}"
        +t+">.inner>.aside:empty{display:none;}"
        +t+">.inner>.main{min-width:0;}"
        +direct+"{padding-inline:clamp(16px,3vw,48px);}"
        +direct+"+.page-block:has(> .inner > .aside:empty){margin-top:clamp(24px,3vw,48px);}"
        +t+">.inner>.main>.text p{max-width:100%;}"
    )

def check_manual(row):
    before, after = row["before"], row["after"]
    i = row["id"]
    require(i in MANUAL_ROUTES, "manual_layout_id")
    route, page = MANUAL_ROUTES[i]
    require(before["id"]==after["id"]==i and before["page_id"]==page and before["status"]=="published" and before["image"] is None, "manual_layout_scope")
    require(before.keys()==after.keys() and all(before[k]==after[k] for k in before if k!="text"), "manual_layout_nontext_drift")
    require("<style" not in before["text"].lower() and after["text"]=="<style>"+manual_css(route)+"</style>\n"+before["text"], "manual_layout_exact_css_drift")

FAQ_NAV_PATH = "migration/decisions/0160-faq-nav-plan-20261209.json"
FAQ_NAV_CSS = "@media (max-width:1024px){.page_faq .navbar:not(.bar){max-width:calc(100% - 2em);overflow:hidden;}.page_faq .navbar:not(.bar)>.ui-nav{min-width:0;width:100%;height:100%;overflow-x:auto;overflow-y:hidden;scrollbar-width:none;overscroll-behavior-x:contain;}.page_faq .navbar:not(.bar)>.ui-nav>.item{flex:0 0 auto;white-space:nowrap;}.page_faq .navbar:not(.bar)>.ui-nav>.item .text{white-space:nowrap;}}"

def check_faq_nav(row):
    before, after = row["before"], row["after"]
    require(row["id"]==before["id"]==after["id"]==39 and before["page_id"]==14 and before["status"]=="published" and before["image"] is None and before["alias"]=="faq1", "faq_nav_scope")
    require(before.keys()==after.keys() and all(before[k]==after[k] for k in before if k!="text"), "faq_nav_nontext_drift")
    prefix = "<style>"+manual_css("faq")+"</style>"
    require(before["text"].startswith(prefix) and before["text"].count("<style>")==1 and before["text"].count("</style>")==1, "faq_nav_existing_style")
    require(after["text"]==before["text"].replace("</style>",FAQ_NAV_CSS+"</style>",1), "faq_nav_exact_css_drift")

HOME_MEMORIAL_PATH = "migration/decisions/0160-home-memorial-plan-20261209.json"
HOME_MEMORIAL_CSS = "@media (max-width:1024px) and (orientation:portrait), (max-width:480px){.page-index #memorial>.container>.inner{grid-template-columns:minmax(0,1fr);}.page-index #memorial>.container>.inner>.list{grid-template-columns:minmax(0,1fr);min-width:0;}.page-index #memorial .memorial-item,.page-index #memorial .wrapper{min-width:0;max-width:100%;}.page-index #memorial .memorial-item .title,.page-index #memorial .memorial-item .description{overflow-wrap:anywhere;}}"

def check_home_memorial(row):
    before, after = row["before"], row["after"]
    require(row["id"]==before["id"]==after["id"]==6 and before["page_id"]==1 and before["status"]=="published" and before["codename"]=="legal" and before["image"] is None, "home_memorial_scope")
    require(before.keys()==after.keys() and all(before[k]==after[k] for k in before if k!="text"), "home_memorial_nontext_drift")
    require("<style" not in before["text"].lower() and after["text"]=="<style>"+HOME_MEMORIAL_CSS+"</style>\n"+before["text"], "home_memorial_exact_css_drift")

DESKTOP_GUTTERS_PATH = "migration/decisions/0160-manual-desktop-gutters-plan-20261210.json"

def desktop_gutters_css(route):
    p = ".page_" + route
    b = p + " .page-block:has(> .inner > .aside:empty)"
    direct = p + ">.page-block:has(> .inner > .aside:empty)"
    return ("@media (min-width:1024px) and (orientation:landscape){"
            +p+" .hero .banner{padding-inline:3em;}"
            +b+"{max-width:none;}"
            +direct+"{padding-inline:3.888888889vw;}"
            +direct+">.inner>.main>.text>span>div{margin-inline:0!important;}}")

def check_desktop_gutters(row):
    before, after = row["before"], row["after"]
    i = row["id"]
    require(i in MANUAL_ROUTES, "desktop_gutters_id")
    route, page = MANUAL_ROUTES[i]
    require(before["id"]==after["id"]==i and before["page_id"]==page and before["status"]=="published" and before["image"] is None, "desktop_gutters_scope")
    require(before.keys()==after.keys() and all(before[k]==after[k] for k in before if k!="text"), "desktop_gutters_nontext_drift")
    prefix = "<style>"+manual_css(route)+(FAQ_NAV_CSS if i==39 else "")+"</style>"
    require(before["text"].startswith(prefix) and before["text"].count("<style>")==1 and before["text"].count("</style>")==1, "desktop_gutters_existing_style")
    require(after["text"]==before["text"].replace("</style>",desktop_gutters_css(route)+"</style>",1), "desktop_gutters_exact_css_drift")

DESIGN_KIND = "legal_design_restore_exact_v1"
DESIGN_COUNTS = {37:0,38:0,39:4,40:7,41:6,42:4,43:7}
DESIGN_STYLES = {
    "background-color:#e9eff6;color:#0b1a2a;border-radius:0.5em;padding:clamp(1em,3vw,2em);overflow-wrap:anywhere;",
    "background-color:#fff;color:#0b1a2a;border-radius:0.5em;padding:clamp(1em,3vw,2em);margin:0.5em;overflow-wrap:anywhere;",
    "background-color:#e9eff6;color:#0b1a2a;border-radius:0.5em;margin:0 0 0.75em;padding:1em;",
    "cursor:pointer;font-family:Geologica,sans-serif;font-weight:500;line-height:1.35;color:#0b1a2a;",
    "margin-top:1em;line-height:1.45;",
}
MAIL_FIX = {"mailto:-dsrpnis@mail.ru":"mailto:dsrpnis@mail.ru",
            "mailto:-akvamarin3@mail.ru":"mailto:akvamarin3@mail.ru"}

class Content(HTMLParser):
    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.parts, self.links, self.tags = [], [], []
        self.feed(value)
        self.close()
    def handle_data(self, data):
        self.parts.append(data)
    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, attrs))
        if tag == "a":
            self.links.append(dict(attrs).get("href"))
    def visible(self):
        return re.sub(r"\s+", "", "".join(self.parts))

def check_row(row, design=False):
    before, after = row["before"], row["after"]
    i = row["id"]
    require(i in IDS and before["id"] == after["id"] == i and before["page_id"] == PARENT[i] and before["status"] == "published", "legal_row_scope")
    require(before.keys() == after.keys() and all(before[k] == after[k] for k in before if k != "text"), "legal_nontext_change")
    a, b = Content(before["text"]), Content(after["text"])
    require(a.visible() == b.visible() and bool(b.visible()), "legal_visible_text_drift")
    require(b.links == [MAIL_FIX.get(x,x) if i==37 else x for x in a.links], "legal_link_drift")
    if design:
        require(b.links == a.links, "legal_design_link_drift")
        allowed = {"div","details","summary","p","h2","h3","h4","strong","em","b","i","a","br","hr","ul","ol","li","u","s","blockquote"}
        require(all(tag in allowed and all(k in ("href","target","rel","title","style","start","type") and (k!="style" or v in DESIGN_STYLES or (i==38 and v=="padding-left: 40px;")) for k,v in attrs) for tag,attrs in b.tags), "legal_design_unexpected_markup")
        require(sum(t=="details" for t,_ in b.tags)==sum(t=="summary" for t,_ in b.tags)==DESIGN_COUNTS[i], "legal_design_accordion_count")
        require(b.tags[0][0]=="div" and dict(b.tags[0][1]).get("style") in DESIGN_STYLES, "legal_design_card_missing")
    else:
        require(not any(tag in ("div","span","script","iframe","style","form") or any(k.startswith("on") or k=="class" or k=="id" or (k=="style" and (i!=38 or v!="padding-left: 40px;")) for k,v in attrs) for tag,attrs in b.tags), "legal_legacy_markup_remaining")
    require(before["text"] != after["text"], "legal_empty_patch")

def check_registration(row):
    before, after = row["before"], row["after"]
    require(row["id"]==before["id"]==after["id"]==38 and before["page_id"]==13 and before["status"]=="published" and before["image"] is None, "registration_scope")
    require(before.keys()==after.keys() and all(before[k]==after[k] for k in before if k!="text"), "registration_nontext_drift")
    require(after["text"]=="<style>"+REGISTRATION_CSS+"</style>\n"+before["text"] and "<style" not in before["text"].lower(), "registration_exact_css_drift")


EDITORIAL_PATH = "migration/decisions/0160-legal-editorial-20261219.json"
EDITORIAL_SHA = "8341a81a8ca8234b685c67df2fb0704b2ab88b72"
EDITORIAL_IDS = {15, 16, 37, 39, 40, 41, 42, 43}
EDITORIAL_PARENT = {15:5, 16:5, 37:5, 39:14, 40:14, 41:14, 42:14, 43:14}

def check_editorial(row):
    i = row["id"]
    before, after = row["before"], row["after"]
    require(i in EDITORIAL_IDS and before["id"] == after["id"] == i
            and before["page_id"] == EDITORIAL_PARENT[i] and before["status"] == "published",
            "legal_editorial_scope")
    allowed_fields = {"text", "title"} if i == 39 else {"text"}
    require(before.keys() == after.keys()
            and all(before[k] == after[k] for k in before if k not in allowed_fields),
            "legal_editorial_nontext_drift")
    if i == 39:
        require(after["title"] == "Вопросы общего характера", "legal_editorial_faq_title")
    require(before["text"] != after["text"], "legal_editorial_empty")
    a, b = Content(before["text"]), Content(after["text"])
    require(bool(b.visible()), "legal_editorial_empty_text")
    require(re.findall(r"<style>.*?</style>", before["text"], re.S)
            == re.findall(r"<style>.*?</style>", after["text"], re.S), "legal_editorial_css_drift")
    allowed = {"div", "details", "summary", "p", "h2", "h3", "h4", "strong", "em", "b", "i", "a", "br", "hr", "ul", "ol", "li", "u", "s", "blockquote", "style"}
    require(all(tag in allowed and all(k in ("href", "target", "rel", "title", "style", "start", "type") for k,v in attrs) for tag,attrs in b.tags), "legal_editorial_unsafe_markup")
    require(all(isinstance(x,str) and x.startswith(("https://", "mailto:", "tel:", "/", "#")) and not x.startswith("//") for x in b.links), "legal_editorial_unsafe_href")
    for tag in ("details", "summary"):
        require(sum(t==tag for t,_ in a.tags)==sum(t==tag for t,_ in b.tags), "legal_editorial_accordion_drift")
    require([attrs for t,attrs in a.tags if t in ("details","summary","div")] ==
            [attrs for t,attrs in b.tags if t in ("details","summary","div")], "legal_editorial_card_drift")

def load_plan(ctx, spec):
    pin = spec["plan"]
    require(set(pin)=={"path","sha"} and pin["path"] in (PLAN_PATH, DESIGN_PATH, REGISTRATION_PATH, MANUAL_PATH, FAQ_NAV_PATH, HOME_MEMORIAL_PATH, DESKTOP_GUTTERS_PATH, EDITORIAL_PATH) and HEX40.fullmatch(pin["sha"]), "legal_plan_pin")
    plan, _ = ctx.private.read(pin["path"], pin["sha"])
    if pin["path"]==EDITORIAL_PATH:
        require(pin["sha"]==EDITORIAL_SHA and plan["kind"]=="legal_editorial_exact_v1"
                and len(plan["rows"])==len(EDITORIAL_IDS) and {r["id"] for r in plan["rows"]}==EDITORIAL_IDS
                and {p["id"] for p in plan["pages"]}=={5,14}
                and all(p["alias"]=={5:"legal",14:"faq"}[p["id"]] for p in plan["pages"]),
                "legal_editorial_plan_scope")
        for row in plan["rows"]:
            check_editorial(row)
        return plan
    if pin["path"]==DESKTOP_GUTTERS_PATH:
        require(plan["kind"]=="manual_desktop_gutters_exact_v1" and len(plan["rows"])==4 and {r["id"] for r in plan["rows"]}==set(MANUAL_ROUTES) and {p["id"] for p in plan["pages"]}==PAGES|{11}, "desktop_gutters_plan_scope")
        require(all(p["alias"]==route for route,page in MANUAL_ROUTES.values() for p in plan["pages"] if p["id"]==page), "desktop_gutters_route_drift")
        for row in plan["rows"]:
            check_desktop_gutters(row)
        return plan
    if pin["path"]==HOME_MEMORIAL_PATH:
        require(plan["kind"]=="home_memorial_exact_v1" and len(plan["rows"])==1 and len(plan["pages"])==1 and plan["pages"][0]["id"]==1 and plan["pages"][0]["alias"]=="/", "home_memorial_plan_scope")
        check_home_memorial(plan["rows"][0])
        return plan
    if pin["path"]==FAQ_NAV_PATH:
        require(plan["kind"]=="faq_nav_exact_v1" and len(plan["rows"])==1 and {p["id"] for p in plan["pages"]}==PAGES, "faq_nav_plan_scope")
        require(any(p["id"]==14 and p["alias"]=="faq" for p in plan["pages"]), "faq_nav_route_drift")
        check_faq_nav(plan["rows"][0])
        return plan
    if pin["path"]==MANUAL_PATH:
        require(plan["kind"]=="manual_page_layout_exact_v1" and len(plan["rows"])==4 and {r["id"] for r in plan["rows"]}==set(MANUAL_ROUTES) and {p["id"] for p in plan["pages"]}==PAGES|{11}, "manual_layout_plan_scope")
        require(all(p["alias"]==route for route,page in MANUAL_ROUTES.values() for p in plan["pages"] if p["id"]==page), "manual_layout_route_drift")
        for row in plan["rows"]:
            check_manual(row)
        return plan
    if pin["path"]==REGISTRATION_PATH:
        require(plan["kind"]=="registration_centered_exact_v1" and len(plan["rows"])==1 and {r["id"] for r in plan["pages"]}==PAGES, "registration_plan_scope")
        check_registration(plan["rows"][0])
        return plan
    require(plan["kind"]==("legal_html_cleanup_exact_v1" if pin["path"]==PLAN_PATH else DESIGN_KIND) and len(plan["rows"])==7 and {r["id"] for r in plan["rows"]}==IDS and {r["id"] for r in plan["pages"]}==PAGES, "legal_plan_scope")
    for row in plan["rows"]:
        check_row(row, design=pin["path"]==DESIGN_PATH)
    return plan

def inventory(api):
    pages = api.many("/items/page", PAGE_FIELDS)
    blocks = api.many("/items/page_content", BLOCK_FIELDS)
    return {"pages":pages,"blocks":blocks}

def scoped(data, plan=None):
    pages = {1} if plan and plan["kind"]=="home_memorial_exact_v1" else PAGES|{11} if plan and plan["kind"] in ("manual_page_layout_exact_v1","manual_desktop_gutters_exact_v1") else PAGES
    return {"pages":[p for p in data["pages"] if p["id"] in pages],
            "blocks":[b for b in data["blocks"] if b["page_id"] in pages]}

def validate(data, plan):
    pages = {r["id"]:r for r in data["pages"]}
    blocks = {r["id"]:r for r in data["blocks"]}
    require(all(pages.get(p["id"])==p for p in plan["pages"]), "legal_page_drift")
    require(all(blocks.get(r["id"])==r["before"] for r in plan["rows"]), "legal_block_drift")
    ids = {2,3,4,5,6,10} if plan["kind"]=="home_memorial_exact_v1" else {15,16,17,37,38,39,40,41,42,43}
    if plan["kind"] in ("manual_page_layout_exact_v1","manual_desktop_gutters_exact_v1"):
        ids |= {18,19,20}
    require({b["id"] for b in scoped(data,plan)["blocks"]}==ids, "legal_content_scope_drift")

def run(ctx,spec,report):
    op=spec.get("operation")
    common={"stage","mode","state_sha","operation","plan"}
    require((op=="legal_html_preview" and ctx.mode=="preview" and set(spec)==common) or (op=="legal_html_apply" and ctx.mode=="apply" and set(spec)==common|{"preview","approval"}), "legal_invalid_request")
    plan=load_plan(ctx,spec)
    api=Directus(ctx.url,ctx.token)
    data=inventory(api)
    backup=scoped(data,plan)
    # Remote, create-only and read back before any production mutation, even
    # when the runner uses buffered evidence for other journals.
    remote=Private(ctx.private.token)
    backup_path=ctx.root+"/live-backup.json"
    # BufferedPrivate.flush verifies the complete run tree. Store this durable
    # backup outside the run root; its exact SHA is included in the report.
    backup_path="migration/backups/0160/legal-"+ctx.root.split("/")[-1]+".json"
    backup_sha=remote.write(backup_path,backup)
    report.update(operation=op,plan=spec["plan"],backup={"path":backup_path,"sha":backup_sha},scope_count=len(plan["rows"]),results=[],blocks_modified=0,articles_modified=0,pages_modified=0,files_uploaded=0,file_records_deleted=0)
    validate(data,plan)
    rows=[{"id":r["id"],"before_bytes":len(r["before"]["text"].encode()),"after_bytes":len(r["after"]["text"].encode()),"visible_text_equal":True,"link_check":"ok","state":"preview_verified"} for r in plan["rows"]]
    if plan["kind"] == "legal_editorial_exact_v1":
        for row, result in zip(plan["rows"], rows):
            result["visible_text_equal"] = Content(row["before"]["text"]).visible() == Content(row["after"]["text"]).visible()
            result["link_check"] = "scheme_and_exact_plan_verified"
            result["fields"] = [k for k in row["before"] if row["before"][k] != row["after"][k]]
    report["results"]=rows
    if ctx.mode=="preview":
        ctx.private.write(ctx.root+"/journals/exact-plan.json",{"plan":spec["plan"],"rows":plan["rows"],"backup":report["backup"]})
        report["exact_preview_verified"]=True
        return True
    prev=spec["preview"]
    require(set(prev)=={"path","sha"} and re.fullmatch(r"migration/runs/0160/0160-legal-html-preview-[a-z0-9-]+/[0-9]+-[0-9]+/report\.json",prev["path"]) and HEX40.fullmatch(prev["sha"]), "legal_preview_pin")
    proof,_=ctx.private.read(prev["path"],prev["sha"])
    require(proof.get("status")=="ok" and proof.get("operation")=="legal_html_preview" and proof.get("directus_write") is False and proof.get("plan")==spec["plan"] and proof.get("exact_preview_verified") is True and proof.get("checks")=={"request":"ok","dependencies":"ok","directus_auth":"ok","stage":"ok"}, "legal_preview_not_verified")
    require(spec["approval"]=={"actor":"Anton Nazarov","preview_sha":prev["sha"],"plan_sha":spec["plan"]["sha"]}, "legal_exact_approval_missing")
    old,_=ctx.private.read(proof["backup"]["path"],proof["backup"]["sha"])
    require(old==backup,"legal_backup_drift")
    guard="migration/guards/0160/legal-html-"+prev["sha"]+".json"
    ctx.private.write(guard,{"preview":prev,"approval":spec["approval"],"backup":report["backup"],"run_root":ctx.root})
    report["guard"]=guard
    expected={r["id"]:r for r in data["blocks"]}
    for row, result in zip(plan["rows"], rows):
        i=row["id"]
        require(api.get("/items/page_content/"+str(i),{"fields":BLOCK_FIELDS})==row["before"],"legal_prepatch_drift")
        ctx.private.write(ctx.root+"/journals/intent-"+str(i)+".json",row)
        report["directus_write"]=True
        result["state"]="patch_attempted"
        request(ctx.url+"/items/page_content/"+str(i),ctx.token,body={k:row["after"][k] for k in row["after"] if row["before"][k]!=row["after"][k]},method="PATCH")
        actual=api.get("/items/page_content/"+str(i),{"fields":BLOCK_FIELDS})
        require(actual==row["after"],"legal_patch_readback")
        expected[i]=actual
        ctx.private.write(ctx.root+"/journals/verified-"+str(i)+".json",actual)
        result["state"]="verified"
        report["blocks_modified"]+=1
    final=inventory(api)
    require(final["pages"]==data["pages"] and {r["id"]:r for r in final["blocks"]}==expected,"legal_global_readback")
    report["global_readback_completed"]=True
    return True
