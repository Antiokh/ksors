import json
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT=Path("manual-audit");OUT.mkdir(exist_ok=True)
JS=r"""() => {
 const rect=e=>{const r=e.getBoundingClientRect();return {x:Math.round(r.x),width:Math.round(r.width),height:Math.round(r.height)}};
 const blocks=[...document.querySelectorAll('.page-block')].map(b=>{
 const inner=b.querySelector(':scope > .inner'), main=inner?.querySelector(':scope > .main'), aside=inner?.querySelector(':scope > .aside'), card=main?.querySelector('.text > span > div');
 return {id:b.id,cls:b.className,title:b.querySelector('h1,h2,h3')?.textContent.trim().slice(0,90),block:rect(b),main:main?rect(main):null,grid:inner?getComputedStyle(inner).gridTemplateColumns:null,aside:aside?{empty:aside.matches(':empty'),images:aside.querySelectorAll('img').length}:null,card:card?{...rect(card),bg:getComputedStyle(card).backgroundColor}:null,styleCount:b.querySelectorAll('style').length,details:b.querySelectorAll('details').length};
 });
 return {title:document.title,viewport:innerWidth,documentWidth:document.documentElement.scrollWidth,pageClass:document.querySelector('.page')?.className,blocks,css:[...document.styleSheets].map(s=>s.href).filter(s=>s?.includes('ContentBlock'))};
}"""
CSS="""
.page-block > .inner:has(> .aside:empty) {grid-template-columns:minmax(0,1fr);}
.page-block > .inner > .main {min-width:0;}
.page > .page-block:has(> .inner > .aside:empty) {box-sizing:border-box;width:100%;max-width:1200px;margin-inline:auto;padding-inline:clamp(16px,3vw,48px);}
.page > .page-block:has(> .inner > .aside:empty) + .page-block:has(> .inner > .aside:empty) {margin-top:clamp(24px,3vw,48px);}
"""
rows=[]
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True,args=["--no-sandbox"])
 for route in ("legal","faq","registration","youth","lawyer","low","law","about","contacts","links"):
  for w,h in ((1440,900),(390,844)):
   page=browser.new_page(viewport={"width":w,"height":h})
   try:
    res=page.goto("https://sunarodnici.rs/"+route,wait_until="domcontentloaded",timeout=20000)
    page.wait_for_timeout(500)
    before=page.evaluate(JS)
    page.add_style_tag(content=CSS)
    after=page.evaluate(JS)
    result={"route":route,"url":page.url,"http":res.status if res else None,"width":w,"before":before,"prototype":after}
    if route in ("legal","faq","registration","youth","lawyer","low","law"):
     page.screenshot(path=str(OUT/f"{route}-{w}.png"),timeout=10000)
   except Exception as exc: result={"route":route,"width":w,"error":str(exc)[:300]}
   rows.append(result)
   print("VERIFY "+json.dumps(result,ensure_ascii=False),flush=True)
   page.close()
 browser.close()
(OUT/"report.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2))
(OUT/"prototype.css").write_text(CSS)
