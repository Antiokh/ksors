#!/usr/bin/env python3
"""Read-only audit of KSORS legacy paths and candidate media. Python 3.9+."""
import argparse
import csv
import json
import urllib.request
import urllib.error
import urllib.parse as u
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from collections import Counter

HOST = 'sunarodnici.rs'
BASE = 'https://' + HOST
PROBE = 'ksors_redirect_probe=1'

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def canonical(url):
    p = u.urlsplit(url)
    if p.scheme != 'https' or p.netloc != HOST or p.fragment:
        raise ValueError('Unexpected URL: ' + url)
    return u.urlunsplit((p.scheme, p.netloc, u.quote(p.path, safe='/%:@!$&\'()*+,;=-._~'), p.query, ''))

def request(url, image=False):
    try:
        url = canonical(url)
        opener = urllib.request.build_opener(NoRedirect())
        try:
            response = opener.open(urllib.request.Request(url, headers={'User-Agent':'KSORS-migration-verifier/1.0','Accept-Encoding':'identity'}), timeout=15)
        except urllib.error.HTTPError as e:
            response = e
        with response as r:
            result = {'status':r.code, 'location':r.headers.get('Location'), 'mime':r.headers.get_content_type()}
            if image and r.code == 200:
                data = r.read(16*1024*1024+1)
                result.update(bytes=len(data), dimensions=webp_size(data), truncated=len(data)>16*1024*1024)
            return result
    except (OSError, ValueError, urllib.error.URLError) as e:
        return {'error':str(e)}

def webp_size(b):
    if len(b)<30 or b[:4]!=b'RIFF' or b[8:12]!=b'WEBP' or int.from_bytes(b[4:8],'little')+8!=len(b):
        return None
    kind=b[12:16]
    if kind==b'VP8X':
        return [1+int.from_bytes(b[24:27],'little'),1+int.from_bytes(b[27:30],'little')]
    if kind==b'VP8L' and b[20]==0x2f:
        bits=int.from_bytes(b[21:25],'little')
        return [1+(bits&0x3fff),1+((bits>>14)&0x3fff)]
    if kind==b'VP8 ' and b[23:26]==b'\x9d\x01\x2a':
        return [int.from_bytes(b[26:28],'little')&0x3fff,int.from_bytes(b[28:30],'little')&0x3fff]
    return None

def same_location(source, location, expected):
    if not location: return False
    a,b=u.urlsplit(u.urljoin(source,location)),u.urlsplit(expected)
    return (a.scheme,a.netloc,u.unquote(a.path),a.fragment)==(b.scheme,b.netloc,u.unquote(b.path),b.fragment) and Counter(u.parse_qsl(a.query,keep_blank_values=True))==Counter(u.parse_qsl(b.query,keep_blank_values=True))

def add_query(url, query):
    p=u.urlsplit(url)
    return u.urlunsplit(p._replace(query='&'.join(x for x in [p.query,query] if x)))

def variants(url, full):
    p=u.urlsplit(url)
    if not full: return [url]
    path=p.path.rstrip('/')
    return [u.urlunsplit(p._replace(path=s,query=q)) for s in [path,path+'/'] for q in ['',PROBE]]

def check_route(row, phase, full, get=request):
    old,new=row['old_url'],row['new_url']
    target=get(new)
    checks=[]
    for source in variants(old,full):
        observed=get(source)
        expected=add_query(new,u.urlsplit(source).query)
        code=observed.get('status')
        if phase=='before':
            state='source_missing' if code==404 else 'source_exists_review' if code==200 else 'unexpected_source'
        else:
            state='redirect_ok' if code==int(phase) and same_location(source,observed.get('location'),expected) else 'source_exists_review' if code==200 else 'redirect_failed'
        checks.append({'source':source,'expected_target':expected,'observed':observed,'result':state})
    good='source_missing' if phase=='before' else 'redirect_ok'
    return {'old_url':old,'new_url':new,'target':target,'checks':checks,'result':'ok' if target.get('status')==200 and target.get('mime')=='text/html' and all(c['result']==good for c in checks) else 'review'}

def check_attachment(row,get=request):
    source=get(row['old_url']); target=get(row['new_url'],True)
    acceptable=source.get('status')==404 and target.get('status')==200 and target.get('mime')=='image/webp' and target.get('dimensions') and not target.get('truncated')
    return {**row,'source_http':source,'target_http':target,'result':('technical_ok_visual_review_required' if acceptable else 'review')}

def load(path):
    with open(path,encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f))
    seen=set()
    for row in rows:
        old,new=canonical(row['old_url']),canonical(row['new_url'])
        k=u.unquote(u.urlsplit(old).path).rstrip('/')
        if k in seen or u.urlsplit(old).query or old==new: raise ValueError('Duplicate, query-bearing or self source: '+old)
        seen.add(k)
    return rows

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--phase',choices=['before','302','301'],default='before')
    p.add_argument('--scope',choices=['routes','attachments','all'],default='attachments')
    p.add_argument('--directory',type=Path,default=Path(__file__).resolve().parent)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--workers',type=int,choices=range(1,9),default=4)
    p.add_argument('--full',action='store_true',help='Check slash and query variants of every route; recommended for final verification')
    args=p.parse_args()
    report={'created_at':datetime.now(timezone.utc).isoformat(),'phase':args.phase,'scope':args.scope,'full':args.full,'production_write':False}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        if args.scope in ('routes','all'):
            rows=load(args.directory/'legacy-redirects.csv')
            report['routes']=list(pool.map(lambda r:check_route(r,args.phase,args.full),rows))
            report['unknown_route']=request(BASE+'/news/ksors-route-preview-nonexistent-000000')
        if args.scope in ('attachments','all'):
            rows=load(args.directory/'attachment-redirect-candidates.csv')
            report['attachments']=list(pool.map(check_attachment,rows))
    report['counts']={k:dict(Counter(x['result'] for x in report[k])) for k in ('routes','attachments') if k in report}
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report['counts'],ensure_ascii=False))
    return int(any(v.get('review',0) for v in report['counts'].values()) or ('unknown_route' in report and report['unknown_route'].get('status')!=404))

if __name__=='__main__': raise SystemExit(main())
