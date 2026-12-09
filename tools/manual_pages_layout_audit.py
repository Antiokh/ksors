import json
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT=Path("manual-audit");OUT.mkdir(exist_ok=True)
JS=r"""() => {
 const d=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return {tag:e.tagName,cls:typeof e.className==='string'?e.className:'',attrs:[...e.attributes].map(a=>[a.name,a.value]),text:e.textContent.trim().slice(0,200),x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.width),h:Math.round(r.height),scrollWidth:e.scrollWidth,clientWidth:e.clientWidth,display:s.display,position:s.position,overflow:s.overflowX,whiteSpace:s.whiteSpace,flex:s.flex,flexWrap:s.flexWrap,align:s.alignItems,gap:s.gap,padding:s.padding,font:s.fontSize,lineHeight:s.lineHeight}};
 const roots=[...document.querySelectorAll('.page .navbar,.page .bar')];
 const rules=[];
 function walk(rs,source,ctx=[]){for(const r of rs){if(r.style&&r.selectorText&&(/navbar|ui-nav|\.bar\[|\.dropdown\[/.test(r.selectorText)||roots.some(e=>{try{return e.matches(r.selectorText)}catch{return false}})))rules.push({selector:r.selectorText,css:r.style.cssText,source,ctx});if(r.cssRules)walk(r.cssRules,source,[...ctx,r.conditionText||'group']);}}
 for(const sh of document.styleSheets){try{walk(sh.cssRules,sh.href)}catch{}}
 return {viewport:innerWidth,doc:document.documentElement.scrollWidth,roots:roots.map(e=>({root:d(e),html:e.outerHTML.slice(0,14000),nodes:[...e.querySelectorAll('*')].slice(0,65).map(d)})),rules:rules.slice(0,160)};
}"""
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True,args=["--no-sandbox"])
 for route in ("faq","legal","youth"):
  for w,h in ((390,844),(1440,900)):
   page=browser.new_page(viewport={"width":w,"height":h})
   page.goto("https://sunarodnici.rs/"+route,wait_until="domcontentloaded",timeout=20000)
   page.wait_for_timeout(500)
   page.evaluate("scrollTo(0,Math.min(1200,document.body.scrollHeight-innerHeight))")
   page.wait_for_timeout(400)
   data=page.evaluate(JS)
   (OUT/f"{route}-{w}.json").write_text(json.dumps(data,ensure_ascii=False,indent=2))
   page.screenshot(path=str(OUT/f"{route}-{w}.png"))
   print("NAV "+json.dumps({"route":route,"width":w,**data},ensure_ascii=False),flush=True)
   page.close()
 browser.close()
