import json
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT=Path("manual-audit");OUT.mkdir(exist_ok=True)
JS=r"""() => {
 const rect=e=>{const r=e.getBoundingClientRect();return {x:Math.round(r.x),width:Math.round(r.width),height:Math.round(r.height)}};
 const blocks=[...document.querySelectorAll('.page-block')].map(b=>{
 const inner=b.querySelector(':scope > .inner'),main=inner?.querySelector(':scope > .main'),aside=inner?.querySelector(':scope > .aside'),card=main?.querySelector('.text > span > div');
 return {id:b.id,heading:b.querySelector('h1,h2,h3')?.textContent.trim().slice(0,100),block:rect(b),main:main?rect(main):null,grid:inner?getComputedStyle(inner).gridTemplateColumns:null,aside:aside?{empty:aside.matches(':empty'),display:getComputedStyle(aside).display,images:aside.querySelectorAll('img').length}:null,card:card?{...rect(card),background:getComputedStyle(card).backgroundColor}:null,styleCount:b.querySelectorAll('style').length,details:b.querySelectorAll('details').length};
 });
 return {viewport:innerWidth,documentWidth:document.documentElement.scrollWidth,blocks};
}"""
rows=[]
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True,args=["--no-sandbox"])
 for route in ("legal","faq","registration","youth","","news"):
  for w,h in ((1440,900),(390,844)):
   page=browser.new_page(viewport={"width":w,"height":h})
   errors=[]
   page.on("pageerror",lambda e:errors.append(str(e)[:200]))
   try:
    res=page.goto("https://sunarodnici.rs/"+route,wait_until="domcontentloaded",timeout=20000)
    page.wait_for_timeout(600)
    data=page.evaluate(JS)
    toggles=[]
    if route=="faq":
     for i in (0,27):
      el=page.locator(".page-block details").nth(i)
      if el.count():
       el.locator("summary").click(timeout=5000)
       opened=el.evaluate("(e)=>e.open")
       el.locator("summary").click(timeout=5000)
       closed=not el.evaluate("(e)=>e.open")
       toggles.append({"index":i,"opened":opened,"closed":closed})
     page.evaluate("scrollTo(0,0)")
    result={"route":route,"width":w,"http":res.status if res else None,"errors":errors,"data":data,"toggles":toggles}
    page.screenshot(path=str(OUT/f"{route or 'home'}-{w}.png"),timeout=10000)
   except Exception as exc: result={"route":route,"width":w,"error":str(exc)[:300]}
   rows.append(result)
   print("VERIFY "+json.dumps(result,ensure_ascii=False),flush=True)
   page.close()
 browser.close()
(OUT/"report.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2))
