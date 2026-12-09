import json
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT=Path("legal-audit"); OUT.mkdir(exist_ok=True)
JS=r"""() => {
 const props=['backgroundColor','color','borderRadius','padding','margin','fontFamily','fontSize','fontWeight','lineHeight','display','width','maxWidth','gridTemplateColumns','gap','border','boxShadow'];
 const desc=e=>{const s=getComputedStyle(e);return {tag:e.tagName,cls:e.className,id:e.id,attrs:[...e.attributes].map(x=>[x.name,x.value]),style:Object.fromEntries(props.map(p=>[p,s[p]]))}};
 const tokens={};
 const rules=[];
 function walk(rs,source,context=[]){for(const r of rs){if(r.style){for(const k of r.style){if(k.startsWith('--'))(tokens[k]??=[]).push({value:r.style.getPropertyValue(k).trim(),selector:r.selectorText,source});}if(r.selectorText&&/page-block|\.content\[|\.inner\[|\.main\[|ui-nav|\.banner\[|\.text\[|\.card\[/.test(r.selectorText)&&rules.length<250)rules.push({selector:r.selectorText,css:r.style.cssText,source,context});}if(r.cssRules)walk(r.cssRules,source,[...context,r.conditionText||'group']);}}
 for(const sh of document.styleSheets){try{walk(sh.cssRules,sh.href)}catch{}}
 const root=getComputedStyle(document.documentElement);
 const computed=Object.fromEntries(Object.keys(tokens).map(k=>[k,root.getPropertyValue(k).trim()]).filter(([k,v])=>v));
 const blocks=[...document.querySelectorAll('.page-block')].map(e=>({block:desc(e),children:[...e.children].map(x=>({self:desc(x),children:[...x.children].map(desc)}))}));
 const samples=[...document.querySelectorAll('.banner,.ui-nav,.footer .inner,.page .container,.page-block .main,.page-block .text')].slice(0,25).map(desc);
 return {tokens,computed,rules,blocks,samples};
}"""
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True,args=["--no-sandbox"])
    page=browser.new_page(viewport={"width":1440,"height":1000})
    page.goto("https://sunarodnici.rs/legal",wait_until="domcontentloaded",timeout=30000)
    page.wait_for_timeout(1000)
    data=page.evaluate(JS)
    (OUT/"design-tokens.json").write_text(json.dumps(data,ensure_ascii=False,indent=2))
    print("DESIGN "+json.dumps({"computed":data["computed"],"tokens":data["tokens"],"rules":[r for r in data["rules"] if "ContentBlock" in (r["source"] or "")][:40],"blocks":data["blocks"],"samples":data["samples"][:8]},ensure_ascii=False))
    browser.close()
