import json
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT=Path("manual-audit");OUT.mkdir(exist_ok=True)
CSS="@media (max-width:1024px){.page_faq .navbar:not(.bar){max-width:calc(100% - 2em);overflow:hidden;}.page_faq .navbar:not(.bar)>.ui-nav{min-width:0;width:100%;height:100%;overflow-x:auto;overflow-y:hidden;scrollbar-width:none;overscroll-behavior-x:contain;}.page_faq .navbar:not(.bar)>.ui-nav>.item{flex:0 0 auto;white-space:nowrap;}.page_faq .navbar:not(.bar)>.ui-nav>.item .text{white-space:nowrap;}}"
JS=r"""() => {const root=document.querySelector('.page_faq .navbar:not(.bar)'),nav=root?.querySelector('.ui-nav'); const r=e=>{let b=e.getBoundingClientRect();return {x:Math.round(b.x),y:Math.round(b.y),w:Math.round(b.width),h:Math.round(b.height),scrollWidth:e.scrollWidth,clientWidth:e.clientWidth,overflow:getComputedStyle(e).overflowX}};return {root:r(root),nav:r(nav),items:[...nav.querySelectorAll('.item')].map(r),doc:document.documentElement.scrollWidth}}"""
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True,args=["--no-sandbox"])
 for w,h in ((320,640),(390,844),(768,1024),(1024,768),(1440,900)):
  page=browser.new_page(viewport={"width":w,"height":h},has_touch=w<=1024)
  page.goto("https://sunarodnici.rs/faq",wait_until="domcontentloaded",timeout=20000)
  page.wait_for_timeout(500)
  page.evaluate("scrollTo(0,1200)")
  page.wait_for_timeout(500)
  before=page.evaluate(JS)
  assert page.locator(".page_faq .page-block style").first.evaluate("(e)=>e.textContent").find(CSS)>=0, "deployed CSS missing"
  after=page.evaluate(JS)
  assert after["root"]["scrollWidth"] <= after["root"]["clientWidth"]+1, "root overflow"
  assert after["doc"]==w, "document overflow"
  if w<=1024:
   assert after["nav"]["overflow"]=="auto", "scroll not enabled"
  page.screenshot(path=str(OUT/f"faq-nav-{w}.png"))
  nav=page.locator(".page_faq .navbar:not(.bar)>.ui-nav")
  nav.evaluate("(e)=>e.scrollLeft=e.scrollWidth")
  scrolled=nav.evaluate("(e)=>e.scrollLeft")
  nav.locator(".item").last.click(timeout=5000)
  page.wait_for_timeout(1200)
  dest=page.locator("#faq5").evaluate("(e)=>Math.round(e.getBoundingClientRect().top)")
  assert page.url.endswith("#faq5"), "section navigation failed"
  if w<=768: assert scrolled>0, "scroll failed"
  print("NAVFIX "+json.dumps({"width":w,"before":before,"after":after,"scrollLeft":scrolled,"lastTargetY":dest,"url":page.url},ensure_ascii=False),flush=True)
  page.close()
 browser.close()
(OUT/"prototype.css").write_text(CSS)
