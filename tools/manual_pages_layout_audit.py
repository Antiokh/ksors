import json,re
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT=Path("manual-audit");OUT.mkdir(exist_ok=True)
JS=r"""() => {
 const d=e=>{let s=getComputedStyle(e),r=e.getBoundingClientRect();return {tag:e.tagName,cls:typeof e.className==='string'?e.className:'',id:e.id,scope:[...e.attributes].filter(a=>a.name.startsWith('data-v-')).map(a=>a.name),x:Math.round(r.x),width:Math.round(r.width),display:s.display,grid:s.gridTemplateColumns,maxWidth:s.maxWidth,padding:s.padding,margin:s.margin,bg:s.backgroundColor}};
 const roots=[...document.querySelectorAll('.page-block')];
 return {title:document.title,blocks:roots.map(b=>({self:d(b),heading:b.querySelector('h1,h2,h3')?.textContent.trim().slice(0,120),children:[...b.children].map(e=>({self:d(e),children:[...e.children].slice(0,8).map(d)}))})),page:[...document.querySelectorAll('.page > *, .page > .container > .inner > *')].slice(0,20).map(d),scripts:[...new Set([...document.querySelectorAll('script[src],link[rel=modulepreload]')].map(e=>e.src||e.href).concat(performance.getEntriesByType('resource').map(e=>e.name)))].filter(u=>u.includes('/_nuxt/')&&u.endsWith('.js')),css:[...document.styleSheets].map(s=>s.href).filter(Boolean)};
}"""
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True,args=["--no-sandbox"])
 urls=set()
 for route in ("","news","legal","faq","registration","about","youth","links","lawyer"):
  page=browser.new_page(viewport={"width":1440,"height":900})
  try:
   res=page.goto("https://sunarodnici.rs/"+route,wait_until="domcontentloaded",timeout=20000)
   page.wait_for_timeout(800)
   data=page.evaluate(JS);urls.update(data["scripts"])
   data.update(route=route,http=res.status if res else None)
   print("PAGE "+json.dumps(data,ensure_ascii=False),flush=True)
   (OUT/(route or "home")).with_suffix(".json").write_text(json.dumps(data,ensure_ascii=False,indent=2))
  except Exception as exc: print("ERROR "+route+" "+str(exc)[:300],flush=True)
  page.close()
 # Read public compiled modules only; search for the actual component selection and block renderer.
 queue=list(urls);seen=set();hits=[]
 while queue and len(seen)<150:
  u=queue.pop(0)
  if u in seen:continue
  seen.add(u)
  try:
   r=browser.new_context().request.get(u,timeout=10000)
   if not r.ok:continue
   s=r.text()
   for name in re.findall(r'["\x27]\./([A-Za-z0-9_.-]+\.js)["\x27]',s):
    v="https://sunarodnici.rs/_nuxt/"+name
    if v not in seen and v not in queue:queue.append(v)
   terms=["page-block_","page-block","partners-full","codename","data-v-2985ba45","data-v-0a09defd","data-v-9ceee4f4"]
   for term in terms:
    starts=[m.start() for m in re.finditer(re.escape(term),s)]
    if starts:
     for i in starts[:8]:
      hits.append({"url":u,"term":term,"excerpt":s[max(0,i-350):i+650]})
   if any(t in s for t in ("page-block_","data-v-2985ba45","data-v-0a09defd","data-v-9ceee4f4")):
    (OUT/u.split("/")[-1]).write_text(s)
  except Exception as exc: print("FETCH_ERROR "+u+" "+str(exc)[:200],flush=True)
 (OUT/"bundle-hits.json").write_text(json.dumps(hits,ensure_ascii=False,indent=2))
 print("BUNDLES "+json.dumps({"count":len(seen),"hits":hits[:85]},ensure_ascii=False),flush=True)
 browser.close()
