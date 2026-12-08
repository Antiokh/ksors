"""Local, read-only WordPress document inventory. Never executes SQL or exports raw SQL."""
import argparse
import collections
import hashlib
import html
import json
import re
import zipfile
from pathlib import Path, PurePosixPath
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

EXT=re.compile(r"\.(?:pdf|docx?|xlsx?|pptx?|odt|ods|odp|rtf)$",re.I)
TOKEN = re.compile(r"\s*(?:('(?:\\[\s\S]|''|[^'\\])*')|([^,();\s]+)|([(),;]))")
ESC = {'0':'\0','b':'\b','n':'\n','r':'\r','t':'\t','Z':'\x1a'}

def tables(sql, table):
    # Same INSERT format validated by the historical migration parser.
    header = re.compile(r'^INSERT INTO `'+re.escape(table)+r'` \(([^\n]+)\) VALUES\s*', re.M)
    for m in header.finditer(sql):
        cols = re.findall(r'`([^`]+)`', m[1]); i=m.end()
        while True:
            x=TOKEN.match(sql,i)
            if not x or x[3]!='(': raise ValueError(f'{table}: expected row at {i}')
            i=x.end(); values=[]
            while True:
                x=TOKEN.match(sql,i)
                if not x or x[3]: raise ValueError(f'{table}: expected value at {i}')
                if x[1] is not None:
                    v=re.sub(r"\\([\s\S])|('')",lambda a: ESC.get(a[1],a[1]) if a[1] is not None else "'",x[1][1:-1])
                else: v=None if x[2]=='NULL' else x[2]
                values.append(v); i=x.end(); x=TOKEN.match(sql,i)
                if not x or x[3] not in (',',')'): raise ValueError(f'{table}: expected separator at {i}')
                i=x.end()
                if x[3]==')': break
            if len(cols)!=len(values): raise ValueError(f'{table}: column mismatch at {i}')
            yield dict(zip(cols,values)); x=TOKEN.match(sql,i)
            if not x or x[3] not in (',',';'): raise ValueError(f'{table}: expected row separator at {i}')
            i=x.end()
            if x[3]==';': break

def safe_rel(path):
    if not isinstance(path,str) or not path or "\\" in path or path.startswith("/") or any(p in ("",".","..") for p in path.split("/")) or not EXT.search(path):
        return None
    return path

def wp_path(url):
    try:
        u=urlsplit(html.unescape(url))
        if u.scheme not in ("","http","https") or (u.netloc and u.hostname not in ("sunarodnici.rs","www.sunarodnici.rs")):
            return None
        path=unquote(u.path)
        prefix="/wp-content/uploads/"
        if not path.startswith(prefix):
            return None
        return safe_rel(path[len(prefix):])
    except ValueError:
        return None

class Links(HTMLParser):
    def __init__(self, body):
        super().__init__(convert_charrefs=True)
        self.paths=set()
        self.feed(body or "")
        self.close()
    def handle_starttag(self, tag, attrs):
        for key,value in attrs:
            if key in ("href","src","data","data-src") and value:
                path=wp_path(value)
                if path:
                    self.paths.add(path)
    handle_startendtag=handle_starttag

def collect(sql, archive):
    rows=list(tables(sql,"wp_posts"))
    if not rows:
        raise ValueError("No wp_posts parsed; unsupported dump")
    public={r["ID"]:r for r in rows if r["post_type"] in ("page","post") and r["post_status"]=="publish" and not r["post_password"]}
    if not any(r["post_type"]=="page" for r in public.values()):
        raise ValueError("No public WordPress pages parsed")
    parents=collections.defaultdict(list)
    attachments=collections.defaultdict(list)
    for pid,r in public.items():
        for path in Links(r["post_content"]).paths:
            parents[path].append({"wp_id":int(pid),"post_type":r["post_type"],"title":r["post_title"],"slug":r["post_name"],"date":r["post_date"][:10],"kind":"explicit_link"})
    metadata={r["post_id"]:r["meta_value"] for r in tables(sql,"wp_postmeta") if r["meta_key"]=="_wp_attached_file"}
    unclassified=0
    for r in rows:
        if r["post_type"]!="attachment":
            continue
        path=safe_rel(metadata.get(r["ID"])) or wp_path(r.get("guid") or "")
        if not path:
            continue
        parent=public.get(r["post_parent"])
        if not parent and path not in parents:
            unclassified+=1
            continue
        attachments[path].append({"attachment_id":int(r["ID"]),"parent_id":int(r["post_parent"] or 0),"title":r["post_title"],"mime":r["post_mime_type"]})
        if parent:
            parents[path].append({"wp_id":int(parent["ID"]),"post_type":parent["post_type"],"title":parent["post_title"],"slug":parent["post_name"],"date":parent["post_date"][:10],"kind":"attachment_parent"})
    with zipfile.ZipFile(archive) as z:
        members=collections.defaultdict(list)
        prefix="wp-content/uploads/"
        for entry in z.infolist():
            if entry.is_dir() or not entry.filename.startswith(prefix):
                continue
            rel=safe_rel(entry.filename[len(prefix):])
            if rel:
                members[rel].append(entry)
        results=[]
        for path in sorted(parents):
            entries=members.get(path,[])
            item={"path":path,"references":parents[path],"attachments":attachments[path],"archive_state":"missing"}
            if len(entries)>1:
                item["archive_state"]="duplicate_member"
            elif entries:
                entry=entries[0]
                if entry.file_size>64*1024*1024:
                    item["archive_state"]="size_limit"
                else:
                    h=hashlib.sha256()
                    with z.open(entry) as fp:
                        for chunk in iter(lambda:fp.read(65536),b""):
                            h.update(chunk)
                    item.update(archive_state="verified",sha256=h.hexdigest(),bytes=entry.file_size)
            results.append(item)
    # No unclassified/private filenames, raw page content, users, credentials or file bytes.
    return {"schema_version":1,"source":"local_wp_sql_and_zip","published_posts":sum(r["post_type"]=="post" for r in public.values()),"published_pages":sum(r["post_type"]=="page" for r in public.values()),"document_archive_members":sum(len(v) for v in members.values()),"unclassified_document_attachment_count":unclassified,"unclassified_archive_member_count":sum(len(v) for k,v in members.items() if k not in parents),"documents":results}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sql",required=True,type=Path)
    parser.add_argument("--archive",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    a=parser.parse_args()
    if a.out.exists():
        raise SystemExit("Output already exists; use a new path")
    result=collect(a.sql.read_text(encoding="utf-8-sig"),a.archive)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
        f.write("\n")
    print(json.dumps({k:v for k,v in result.items() if k!="documents"},ensure_ascii=False))
    print("Public document paths:",len(result["documents"]))
    for item in result["documents"]:
        print(item["archive_state"],item["path"],item.get("bytes",""))
    print("Inventory:",a.out)

if __name__=="__main__":
    main()
