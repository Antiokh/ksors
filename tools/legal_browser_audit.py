import json
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT=Path("legal-audit")
OUT.mkdir(exist_ok=True)
CSS = """
.page-block > .inner:has(> .aside:empty) { grid-template-columns:minmax(0,1fr); }
.page-block > .inner > .main { min-width:0; }
.page_faq > .page-block, .page_registration > .page-block { box-sizing:border-box; max-width:1920px; margin-inline:auto; padding-inline:clamp(1em,3.9vw,3.5em); }
.page_faq > .page-block + .page-block { margin-top:clamp(1.5em,3vw,3em); }
.page_faq .page-block > .inner > .main > .text, .page_registration .page-block > .inner > .main > .text { max-width:70.6875em; }
"""
JS=r"""() => {
 const desc=e=>{const s=getComputedStyle(e),r=e.getBoundingClientRect();return {x:Math.round(r.x),width:Math.round(r.width),height:Math.round(r.height),background:s.backgroundColor,color:s.color,radius:s.borderRadius,grid:s.gridTemplateColumns}};
 const blocks=[...document.querySelectorAll('.page-block')].map(e=>{
   const grid=e.querySelector(':scope > .inner'), main=grid?.querySelector(':scope > .main'), aside=grid?.querySelector(':scope > .aside'), card=main?.querySelector('.text > span > div');
   return {id:e.id,block:desc(e),grid:grid&&desc(grid),main:main&&desc(main),aside:aside&&{children:aside.children.length,empty:aside.matches(':empty'),images:aside.querySelectorAll('img').length},card:card&&desc(card),details:e.querySelectorAll('details').length};
 });
 return {url:location.href,viewport:innerWidth,documentWidth:document.documentElement.scrollWidth,details:document.querySelectorAll('.page-block details').length,summaries:document.querySelectorAll('.page-block summary').length,blocks};
}"""
rows=[]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True,args=["--no-sandbox"])
    for route in ("legal","faq","registration"):
        for device,w,h in (("desktop",1440,1000),("mobile",390,844)):
            page=browser.new_page(viewport={"width":w,"height":h},device_scale_factor=1)
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)[:200]))
            res=page.goto("https://sunarodnici.rs/"+route,wait_until="domcontentloaded",timeout=30000)
            page.wait_for_timeout(900)
            before=page.evaluate(JS)
            page.screenshot(path=str(OUT/f"{route}-{device}-live.png"),animations="disabled")
            toggles=[]
            if route=="faq":
                q=page.locator(".page-block details")
                for i in range(q.count()):
                    el=q.nth(i)
                    summary=el.locator(":scope > summary")
                    initially=el.evaluate("(e)=>e.open")
                    summary.click(timeout=7000)
                    opened=el.evaluate("(e)=>e.open")
                    answer_visible=el.locator(":scope > div").is_visible()
                    summary.click(timeout=7000)
                    closed=not el.evaluate("(e)=>e.open")
                    toggles.append({"i":i,"initially":initially,"opened":opened,"answer_visible":answer_visible,"closed":closed})
                page.evaluate("scrollTo(0,0)")
            page.add_style_tag(content=CSS)
            after=page.evaluate(JS)
            page.screenshot(path=str(OUT/f"{route}-{device}-prototype.png"),animations="disabled")
            if route=="faq" and page.locator(".page-block details").count():
                page.locator(".page-block details summary").first.click()
                page.screenshot(path=str(OUT/f"{route}-{device}-prototype-open.png"),animations="disabled")
            rows.append({"route":route,"device":device,"http":res.status if res else None,"errors":errors,"before":before,"prototype":after,"toggles":toggles})
            page.close()
    browser.close()
(OUT/"report.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2))
(OUT/"prototype.css").write_text(CSS)
for row in rows:
    print("VERIFY "+json.dumps(row,ensure_ascii=False))
