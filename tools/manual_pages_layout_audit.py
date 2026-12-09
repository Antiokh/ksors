import json
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT=Path("manual-audit");OUT.mkdir(exist_ok=True)
CSS="@media (max-width:1024px) and (orientation:portrait), (max-width:480px){.page-index #memorial>.container>.inner{grid-template-columns:minmax(0,1fr);}.page-index #memorial>.container>.inner>.list{grid-template-columns:minmax(0,1fr);min-width:0;}.page-index #memorial .memorial-item,.page-index #memorial .wrapper{min-width:0;max-width:100%;}.page-index #memorial .memorial-item .title,.page-index #memorial .memorial-item .description{overflow-wrap:anywhere;}}"
JS=r"""() => {
const m=document.querySelector('#memorial');const r=e=>{let a=e.getBoundingClientRect(),s=getComputedStyle(e);return {x:Math.round(a.x),w:Math.round(a.width),right:Math.round(a.right),scroll:e.scrollWidth,client:e.clientWidth,grid:s.gridTemplateColumns}};
return {doc:document.documentElement.scrollWidth,section:r(m),inner:r(m.querySelector('.inner')),items:[...m.querySelectorAll('.memorial-item')].map(r),carrier:[...document.querySelectorAll('.page-index > .about span,.page-index > .legal span')].filter(e=>e.textContent.includes('Координационный совет')||e.textContent.includes('правовой поддержки')).slice(0,6).map(e=>({html:e.outerHTML.slice(0,1300),parent:e.parentElement.className}))};
}"""
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True,args=["--no-sandbox"])
 for w,h in ((320,640),(390,844),(768,1024),(1024,768),(1440,900)):
  page=browser.new_page(viewport={"width":w,"height":h},has_touch=w<=1024)
  page.goto("https://sunarodnici.rs/",wait_until="domcontentloaded",timeout=20000)
  page.wait_for_timeout(750)
  before=page.evaluate(JS)
  assert page.locator(".page-index > .legal style").first.evaluate("(e)=>e.textContent").find(CSS)>=0, "deployed CSS missing"
  after=page.evaluate(JS)
  assert after["doc"]==w, "document overflow"
  states=[]
  if w<1024:
   for i in range(4):
    item=page.locator("#memorial .memorial-item").nth(i)
    item.locator("h1").click(timeout=6000)
    page.wait_for_timeout(400)
    states.append(page.evaluate(JS))
    assert states[-1]["doc"]==w, "expanded overflow"
    assert all(x["right"]<=w and x["scroll"]<=x["client"]+1 for x in states[-1]["items"]), "card overflow"
    if w==390: page.screenshot(path=str(OUT/f"home-open-{i}.png"))
  print("FIX "+json.dumps({"width":w,"before":before,"after":after,"states":states},ensure_ascii=False),flush=True)
  page.close()
 browser.close()
(OUT/"prototype.css").write_text(CSS)
