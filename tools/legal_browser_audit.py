import json
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT=Path("legal-audit"); OUT.mkdir(exist_ok=True)
CSS=".page_registration > .page-block {box-sizing:border-box;max-width:1200px;margin-inline:auto;padding-inline:clamp(8px,2vw,24px);}.page_registration > .page-block > .inner:has(> .aside:empty) {grid-template-columns:minmax(0,1fr);}.page_registration > .page-block > .inner > .main {min-width:0;}.page_registration > .page-block > .inner > .main > .text p {max-width:100%;}"
JS=r"""() => {
const describe=e=>{if(!e)return null;const r=e.getBoundingClientRect(),s=getComputedStyle(e);return {x:Math.round(r.x),width:Math.round(r.width),height:Math.round(r.height),grid:s.gridTemplateColumns,background:s.backgroundColor}};
const b=document.querySelector('.page_registration > .page-block');
return {viewport:innerWidth,documentWidth:document.documentElement.scrollWidth,block:describe(b),grid:describe(b?.querySelector(':scope > .inner')),main:describe(b?.querySelector('.main')),card:describe(b?.querySelector('.text > span > div')),stylePresent:!!b?.querySelector('style'),textLength:b?.innerText.length};
}"""
rows=[]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True,args=["--no-sandbox"])
    for w,h in [(1920,1080),(1440,900),(1024,768),(768,1024),(390,844)]:
        page=browser.new_page(viewport={"width":w,"height":h})
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)[:200]))
        res=page.goto("https://sunarodnici.rs/registration",wait_until="domcontentloaded",timeout=30000)
        page.wait_for_timeout(600)
        before=page.evaluate(JS)
        page.evaluate("""css=>{const target=document.querySelector('.page_registration .page-block .text > span'); if(!target) throw Error('missing text wrapper'); const s=document.createElement('style');s.textContent=css;target.prepend(s);}""",CSS)
        after=page.evaluate(JS)
        page.screenshot(path=str(OUT/f"registration-{w}.png"),animations="disabled")
        rows.append({"width":w,"http":res.status,"before":before,"after":after,"errors":errors})
        page.close()
    browser.close()
(OUT/"report.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2))
for r in rows: print("VERIFY "+json.dumps(r,ensure_ascii=False))
