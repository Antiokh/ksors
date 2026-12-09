import json
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT=Path("legal-audit")
OUT.mkdir(exist_ok=True)
JS=r"""() => {
 const rect=e=>{let r=e.getBoundingClientRect();return [Math.round(r.x),Math.round(r.y+scrollY),Math.round(r.width),Math.round(r.height)]};
 const describe=e=>{let s=getComputedStyle(e);return {tag:e.tagName,id:e.id,cls:typeof e.className==='string'?e.className:'',rect:rect(e),display:s.display,width:s.width,maxWidth:s.maxWidth,minWidth:s.minWidth,grid:s.gridTemplateColumns,flex:s.flex,flexDirection:s.flexDirection,align:s.alignItems,overflow:s.overflowX,whiteSpace:s.whiteSpace,wrap:s.overflowWrap,padding:s.padding,margin:s.margin}};
 const chain=e=>{let a=[];while(e&&a.length<8){a.push(describe(e));e=e.parentElement}return a};
 const main=document.querySelector('main')||document.body;
 const headings=[...main.querySelectorAll('h1,h2,h3,h4')].filter(e=>e.getBoundingClientRect().width>0);
 const samples=headings.filter(e=>e.tagName==='H1'||/^(Юридическая консультация|УЧРЕДИТЕЛЬ|Что относится к Консульским вопросам)/i.test(e.textContent.trim())).slice(0,12);
 return {title:document.title,viewport:innerWidth,documentWidth:document.documentElement.scrollWidth,bodyWidth:document.body.scrollWidth,main:describe(main),headings:headings.slice(0,12).map(e=>({text:e.textContent.trim().slice(0,100),tag:e.tagName,rect:rect(e)})),chains:samples.map(e=>({text:e.textContent.trim().slice(0,100),chain:chain(e),following:e.nextElementSibling?describe(e.nextElementSibling):null})),overflow:[...main.querySelectorAll('*')].filter(e=>{let r=e.getBoundingClientRect();return r.width>0&&(r.right>innerWidth+2||r.left< -2)}).slice(0,15).map(describe),legacyWrappers:main.querySelectorAll('.wpsm_panel-body,.wp-block-paragraph,[style*="border-radius: 20px"]').length,stylesheets:[...document.styleSheets].map(x=>x.href).filter(Boolean)};
}"""
rows=[]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True,args=["--no-sandbox"])
    for route in ("legal","faq","registration"):
        for name,w,h in (("desktop",1440,1000),("mobile",390,844)):
            page=browser.new_page(viewport={"width":w,"height":h},device_scale_factor=1)
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)[:200]))
            try:
                res=page.goto("https://sunarodnici.rs/"+route,wait_until="domcontentloaded",timeout=30000)
                page.wait_for_timeout(1500)
                data=page.evaluate(JS)
                data.update(route=route,device=name,http=res.status if res else None,errors=errors)
                page.screenshot(path=str(OUT/f"{route}-{name}.png"),animations="disabled",timeout=15000)
                for term in (["Юрист","Консульские вопросы"] if route=="legal" else ["Вопросы по гражданскому праву"] if route=="faq" else []):
                    locator=page.get_by_role("heading",name=term,exact=True).first
                    if locator.count():
                        locator.scroll_into_view_if_needed(timeout=5000)
                        page.screenshot(path=str(OUT/f"{route}-{name}-{len(list(OUT.glob('*.png')))}.png"),animations="disabled",timeout=15000)
                rows.append(data)
            except Exception as exc:
                rows.append({"route":route,"device":name,"error":str(exc)[:500]})
            finally:
                page.close()
    browser.close()
(OUT/"report.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2))
for r in rows:
    print(json.dumps(r,ensure_ascii=False))
