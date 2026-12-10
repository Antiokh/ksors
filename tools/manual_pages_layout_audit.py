import json
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT=Path("manual-audit");OUT.mkdir(exist_ok=True)
def css(route):
 p=".page_"+route
 b=p+" .page-block:has(> .inner > .aside:empty)"
 direct=p+">.page-block:has(> .inner > .aside:empty)"
 return "@media (min-width:1024px) and (orientation:landscape){"+p+" .hero .banner{padding-inline:3em;}"+b+"{max-width:none;}"+direct+"{padding-inline:3.888888889vw;}"+direct+">.inner>.main>.text>span>div{margin-inline:0!important;}}"
JS=r"""() => {
const r=e=>{let a=e.getBoundingClientRect(),s=getComputedStyle(e);return {x:Math.round(a.x),w:Math.round(a.width),right:Math.round(a.right),grid:s.gridTemplateColumns,pad:s.padding,margin:s.margin}};
const p=document.querySelector('.page');
return {doc:document.documentElement.scrollWidth,title:r(p.querySelector('.hero h1')),blocks:[...p.querySelectorAll('.page-block')].map(b=>({id:b.id,block:r(b),inner:r(b.querySelector('.inner')),main:r(b.querySelector('.main')),card:b.querySelector('.text > span > div')?r(b.querySelector('.text > span > div')):null,aside:b.querySelector('.aside')?.matches(':empty')})),details:p.querySelectorAll('details').length};
}"""
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True,args=["--no-sandbox"])
 for route in ("registration","faq","legal","youth"):
  for w,h in ((1024,768),(1280,800),(1440,900),(1920,1080),(1024,1366),(390,844)):
   page=browser.new_page(viewport={"width":w,"height":h})
   page.goto("https://sunarodnici.rs/"+route,wait_until="domcontentloaded",timeout=20000)
   page.wait_for_timeout(350)
   before=page.evaluate(JS)
   assert page.locator(".page_"+route+" .page-block style").first.evaluate("(e)=>e.textContent").find(css(route))>=0, "production CSS missing"
   after=page.evaluate(JS)
   print("PROTOTYPE "+json.dumps({"route":route,"width":w,"height":h,"before":before,"after":after},ensure_ascii=False),flush=True)
   assert after["doc"]==w,"document overflow"
   assert before["details"]==after["details"],"FAQ details drift"
   if route=="faq": assert after["details"]==28,"FAQ question count"
   for i,b in enumerate(after["blocks"]):
    if not b["aside"]:assert before["blocks"][i]==b,"image block geometry drift"
    elif w>=1024 and w>=h:
     boundary=b["card"]["x"] if route in ("registration","faq") and b["card"] else b["main"]["x"]
     assert abs(boundary-after["title"]["x"])<=2,("alignment",route,w,boundary,after["title"]["x"])
   if w<h:
    assert before==after,"mobile drift"
    expected=26 if w==390 else 32
    assert abs(after["title"]["x"]-expected)<=1,"portrait title drift"
   if w==1440:page.screenshot(path=str(OUT/f"{route}-desktop.png"))
   page.close()
 browser.close()
