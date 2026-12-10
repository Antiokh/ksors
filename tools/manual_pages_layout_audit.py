import json
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT=Path("manual-audit");OUT.mkdir(exist_ok=True)
JS=r"""() => {
const r=e=>{let b=e.getBoundingClientRect(),s=getComputedStyle(e);return {cls:e.className,id:e.id,tag:e.tagName,x:Math.round(b.x),w:Math.round(b.width),y:Math.round(b.y),padding:s.padding,margin:s.margin,maxWidth:s.maxWidth,grid:s.gridTemplateColumns}};
const p=document.querySelector('.page');
return {doc:document.documentElement.scrollWidth,cls:p?.className,children:[...p.children].map(r),headings:[...p.querySelectorAll('h1,h2')].slice(0,5).map(e=>({text:e.textContent.trim().slice(0,70),chain:[e,e.parentElement,e.parentElement.parentElement,e.parentElement.parentElement.parentElement].map(r)})),blocks:[...p.querySelectorAll('.page-block')].map(b=>({b:r(b),inner:r(b.querySelector('.inner')),main:r(b.querySelector('.main')),card:b.querySelector('.text > span > div')?r(b.querySelector('.text > span > div')):null,aside:b.querySelector('.aside')?.matches(':empty')})),home:[...p.querySelectorAll(':scope > div > .container > .inner')].map(r)};
}"""
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True,args=["--no-sandbox"])
 for route in ("","registration","faq","legal","youth"):
  for w in (1440,1920,390):
   page=browser.new_page(viewport={"width":w,"height":900 if w>390 else 844})
   page.goto("https://sunarodnici.rs/"+route,wait_until="domcontentloaded",timeout=20000)
   page.wait_for_timeout(400)
   data=page.evaluate(JS)
   print("LAYOUT "+json.dumps({"route":route,"width":w,**data},ensure_ascii=False),flush=True)
   page.close()
 browser.close()
