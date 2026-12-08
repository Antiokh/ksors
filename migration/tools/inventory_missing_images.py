"""Read-only search for the exact residual image paths and conservative name variants."""
import argparse
import collections
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path, PurePosixPath
from PIL import Image

PREFIX = "wp-content/uploads/"
IMAGE = re.compile(r"\.(?:jpe?g|png|webp|gif|tiff?|bmp)$", re.I)
SIZE = re.compile(r"-(?:\d+x\d+|scaled|rotated)(?=\.[^.]+$)", re.I)
COPY = re.compile(r"(?:-\d+)+$")

def safe_rel(path):
    return isinstance(path,str) and not any(c in path for c in ("\\","\x00")) and all(p not in ("",".","..") for p in path.split("/")) and bool(IMAGE.search(path))

def residual_rows(report):
    if report.get("apply") is not True or report.get("counts") != {"already_verified":27}:
        raise ValueError("unexpected historical residual report")
    rows = [{"article_id":a["article_id"],"wp_id":a["wp_id"],"path":p,"previous_error":report["media_errors"][p]} for a in report["articles"] for p in a["remaining"]]
    if len(rows)!=7 or len({r["path"] for r in rows})!=7 or len({r["article_id"] for r in rows})!=4 or not all(safe_rel(r["path"]) and type(r["article_id"]) is int and r["article_id"]>0 and type(r["wp_id"]) is int and r["wp_id"]>0 for r in rows):
        raise ValueError("unexpected residual scope")
    return rows

def keys(path):
    p=PurePosixPath(path.casefold())
    stem=PurePosixPath(SIZE.sub("",p.name)).stem
    return p.name,stem,COPY.sub("",stem)

def relation(target,candidate):
    if target==candidate: return "exact"
    if target.casefold()==candidate.casefold(): return "case_variant"
    a,b=keys(target),keys(candidate)
    if a[0]==b[0]: return "basename_elsewhere"
    if a[1]==b[1]: return "size_or_extension_variant"
    if len(a[2])>=6 and a[2]==b[2]: return "copy_suffix_variant"
    return None

def inspect(z,info):
    row={"bytes":info.file_size,"crc32":f"{info.CRC:08x}"}
    if info.file_size>32*1024*1024:
        return dict(row,state="size_limit")
    try:
        raw=z.read(info)
        row["sha256"]=hashlib.sha256(raw).hexdigest()
        with Image.open(io.BytesIO(raw)) as im:
            row.update(format=im.format,width=im.width,height=im.height)
            im.verify()
        with Image.open(io.BytesIO(raw)) as im:
            im.load()
        return dict(row,state="decoded")
    except Exception as exc:
        return dict(row,state="unreadable",error_type=type(exc).__name__)

def collect(report, archive):
    rows=residual_rows(report)
    with zipfile.ZipFile(archive) as z:
        index=collections.defaultdict(list)
        for info in z.infolist():
            if not info.is_dir() and info.filename.startswith(PREFIX):
                path=info.filename[len(PREFIX):]
                if safe_rel(path):
                    index[path].append(info)
        for row in rows:
            matches=[(p,relation(row["path"],p)) for p in index]
            matches=[(p,k) for p,k in matches if k]
            row["candidate_count"]=len(matches)
            row["truncated"]=len(matches)>100
            row["candidates"]=[]
            priority={"exact":0,"case_variant":1,"size_or_extension_variant":2,"basename_elsewhere":3,"copy_suffix_variant":4}
            for p,k in sorted(matches,key=lambda x:(priority[x[1]],x[0]))[:100]:
                entries=index[p]
                result=inspect(z,entries[0]) if len(entries)==1 else {"state":"duplicate_member","member_count":len(entries)}
                row["candidates"].append(dict(result,path=p,relation=k))
    return {"schema_version":1,"stage":"0140","mode":"offline_archive_inventory","source":"local_zip","rows":rows,"directus_write":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--report",required=True,type=Path)
    p.add_argument("--archive",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    a=p.parse_args()
    if a.out.exists(): raise SystemExit("Output exists; choose a fresh path")
    result=collect(json.loads(a.report.read_text(encoding="utf-8-sig")),a.archive)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2); f.write("\n")
    for row in result["rows"]:
        print(row["article_id"],row["path"],"candidates:",row["candidate_count"])
        for c in row["candidates"]:
            print(" ",c["relation"],c["state"],c["path"],c.get("bytes",""))
    print("Inventory:",a.out)

if __name__=="__main__": main()
