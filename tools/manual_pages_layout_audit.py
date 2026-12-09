import json
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT=Path("manual-audit");OUT.mkdir(exist_ok=True)
CSS="@media (max-width:1024px) and (orientation:portrait), (max-width:480px){.page-index #memorial .memorial-item .title,.page-index #memorial .memorial-item .description{word-break:normal;overflow-wrap:normal;hyphens:auto;}}"
JS=r"""() => {let m=document.querySelector('#memorial');const lines=e=>{let w=document.createTreeWalker(e,NodeFilter.SHOW_TEXT),out={};while(w.nextNode()){let n=w.currentNode;for(let i=0;i<n.length;i++){let r=new Range();r.setStart(n,i);r.setEnd(n,i+1);let b=r.getBoundingClientRect();if(b.width||b.height){let k=Math.round(b.top);out[k]=(out[k]||'')+n.textContent[i]}}}return Object.values(out)};return {doc:document.documentElement.scrollWidth,lang:document.documentElement.lang,items:[...m.querySelectorAll('.memorial-item')].map(e=>({width:e.clientWidth,scroll:e.scrollWidth,fields:[...e.querySelectorAll('.title,.description')].filter(t=>t.getBoundingClientRect().height>0).map(t=>{let s=getComputedStyle(t);return {text:t.textContent,lines:lines(t),width:t.clientWidth,scroll:t.scrollWidth,wordBreak:s.wordBreak,overflowWrap:s.overflowWrap,hyphens:s.hyphens,whiteSpace:s.whiteSpace,lang:t.closest('[lang]')?.lang}})}))}}"""
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True,args=["--no-sandbox"])
 for w,h in ((280,640),(320,640),(360,800),(390,844),(768,1024),(1440,900)):
  page=browser.new_page(viewport={"width":w,"height":h},has_touch=w<=1024)
  page.goto("https://sunarodnici.rs/",wait_until="domcontentloaded",timeout=20000)
  page.wait_for_timeout(500)
  before=page.evaluate(JS)
  page.locator(".page-index > .legal style").first.evaluate("(e)=>{e.textContent=e.textContent.replace('overflow-wrap:anywhere;','word-break:normal;overflow-wrap:normal;hyphens:manual;')}")
  page.locator("#memorial .memorial-item .title span").evaluate_all("(es)=>es.forEach(e=>{e.textContent=e.textContent.replace(/\\u00a0/g,' ')})")
  after=page.evaluate(JS)
  states=[]
  if w<=768:
   for i in range(4):
    item=page.locator("#memorial .memorial-item").nth(i)
    item.locator("h1").click(timeout=6000)
    page.wait_for_timeout(300)
    states.append(page.evaluate(JS))
  if w==390:page.screenshot(path=str(OUT/"word-wrap-390.png"))
  print("WRAP "+json.dumps({"width":w,"before":before,"after":after,"states":states},ensure_ascii=False),flush=True)
  page.close()
 browser.close()
(OUT/"prototype.css").write_text(CSS)
