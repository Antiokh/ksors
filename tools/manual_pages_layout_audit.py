import json
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT=Path("manual-audit");OUT.mkdir(exist_ok=True)
JS=r"""() => {
 const d=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return {tag:e.tagName,cls:typeof e.className==='string'?e.className:'',id:e.id,scope:[...e.attributes].filter(a=>a.name.startsWith('data-v-')).map(a=>a.name),x:Math.round(r.x),y:Math.round(r.y+scrollY),w:Math.round(r.width),h:Math.round(r.height),scrollWidth:e.scrollWidth,clientWidth:e.clientWidth,display:s.display,position:s.position,minWidth:s.minWidth,maxWidth:s.maxWidth,width:s.width,grid:s.gridTemplateColumns,flex:s.flex,overflow:s.overflowX,margin:s.margin,padding:s.padding}};
 const m=document.querySelector('.page > .memorial')||document.querySelector('.page .memorial');
 const chain=e=>{let a=[];while(e&&a.length<8){a.push(d(e));e=e.parentElement}return a};
 const rules=[];function walk(rs,source,ctx=[]){for(const r of rs){if(r.style&&r.selectorText&&(/memorial|accordion/i.test(r.selectorText)||m&&[m,...m.querySelectorAll('*')].slice(0,150).some(e=>{try{return e.matches(r.selectorText)&&/width|grid|flex|overflow|position|margin/.test(r.style.cssText)}catch{return false}})))rules.push({selector:r.selectorText,css:r.style.cssText,source,ctx});if(r.cssRules)walk(r.cssRules,source,[...ctx,r.conditionText||'group']);}}
 for(const sh of document.styleSheets){try{walk(sh.cssRules,sh.href)}catch{}}
 return {viewport:innerWidth,doc:document.documentElement.scrollWidth,body:document.body.scrollWidth,memorial:m?chain(m):[],children:m?[...m.querySelectorAll('*')].filter(e=>e.getBoundingClientRect().width>0).slice(0,100).map(d):[],overflows:[...document.querySelectorAll('.page *')].filter(e=>{const r=e.getBoundingClientRect();return r.width>0&&(r.right>innerWidth+2||r.left< -2)&&getComputedStyle(e).position!=='fixed'}).slice(0,65).map(d),rules:rules.slice(0,180),styles:m?[...m.querySelectorAll('style')].length:0,html:m?.outerHTML.slice(0,9000)};
}"""
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True,args=["--no-sandbox"])
 for w,h in ((390,844),(1440,900)):
  page=browser.new_page(viewport={"width":w,"height":h},has_touch=w==390)
  page.goto("https://sunarodnici.rs/",wait_until="domcontentloaded",timeout=20000)
  page.wait_for_timeout(1000)
  m=page.locator(".page > .memorial").first
  if m.count():m.scroll_into_view_if_needed()
  page.wait_for_timeout(300)
  data=page.evaluate(JS)
  (OUT/f"home-{w}.json").write_text(json.dumps(data,ensure_ascii=False,indent=2))
  page.screenshot(path=str(OUT/f"home-{w}.png"))
  print("HOME "+json.dumps(data,ensure_ascii=False),flush=True)
  page.close()
 browser.close()
