import json, hashlib, io, urllib.request, urllib.error
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from PIL import Image, ImageOps, ImageDraw

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args): return None

root=Path("cover-audit")
root.mkdir(exist_ok=True)
groups=json.loads(Path("audit/cover-input.json").read_text())
def check(item):
    result={**item}
    thumb=None
    try:
        opener=urllib.request.build_opener(NoRedirect())
        with opener.open(urllib.request.Request(item["url"],headers={"User-Agent":"KSORS-cover-audit/1.0","Accept-Encoding":"identity"}),timeout=20) as r:
            data=r.read(16*1024*1024+1)
            result.update(status=r.status,mime=r.headers.get_content_type(),actual_bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
            if len(data)>16*1024*1024: raise ValueError("oversize")
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            result.update(actual_width=im.width,actual_height=im.height,format=im.format)
            result["metadata_match"]=(im.width,im.height,len(data))==(item["width"],item["height"],item["bytes"])
            if result["mime"]!="image/webp" or im.format!="WEBP": raise ValueError("unexpected media type")
            thumb=ImageOps.contain(im.convert("RGB"),(300,200))
        result["result"]="ok" if result["metadata_match"] else "metadata_drift"
    except Exception as e:
        result["result"]="error"
        result["error"]=str(e)
    return result,thumb
report=[]
with ThreadPoolExecutor(max_workers=4) as pool:
    for group in groups:
        items=list(pool.map(check,group["images"]))
        cols=min(3,len(items))
        rows=(len(items)+cols-1)//cols
        sheet=Image.new("RGB",(cols*320,rows*238+36),"white")
        draw=ImageDraw.Draw(sheet)
        draw.text((10,10),"Group "+group["group"],fill="black")
        for i,(result,thumb) in enumerate(items):
            x,y=i%cols*320,i//cols*238+36
            if thumb: sheet.paste(thumb,(x+(320-thumb.width)//2,y))
            draw.text((x+10,y+205),result["label"]+" | "+str(result.get("actual_width","?"))+"x"+str(result.get("actual_height","?"))+" | "+result["result"],fill="black")
            report.append({"group":group["group"],**result})
        sheet.save(root/("group-"+group["group"]+".jpg"),quality=90)
from collections import Counter
summary=dict(Counter(x["result"] for x in report))
(root/"report.json").write_text(json.dumps({"production_write":False,"scope":len(report),"counts":summary,"rows":report},indent=2)+"\n")
print(summary)
