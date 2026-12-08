"""0120: PDF compression candidates and live video verification. No Directus writes."""
import base64
import collections
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pymupdf
from migration.common.runtime import MigrationError, require, safe_path, request, GH
from migration.pipeline import verify_proof
from migration.common.storage import (
    Client, Directus, StorageError, UUID, HEX40, ROOT, private_bytes, blob_sha,
    sha, raw_check, inventory,
)

class ReadOnlyDirectus(Directus):
    def replace(self, *args, **kwargs):
        raise StorageError("write_disabled_in_preview")

def select(plan, ids):
    rows = [r for r in plan if r["state"] == "pdf_review" or r["file"]["type"].startswith("video/")]
    require(len(rows)==14 and len({r["file"]["id"] for r in rows})==14 and [r["file"]["id"] for r in rows]==ids, "selection_mismatch")
    require(sum(r["state"]=="pdf_review" for r in rows)==10, "pdf_count_mismatch")
    return rows

def freeze(v):
    if isinstance(v, dict):
        return {k:freeze(x) for k,x in v.items() if k not in ("xref","id")}
    if isinstance(v,(list,tuple)):
        return [freeze(x) for x in v]
    if isinstance(v,(pymupdf.Point,pymupdf.Rect,pymupdf.Quad)):
        return list(v)
    return v

def pdf_preflight(doc, diagnostics=None):
    if diagnostics is None:
        diagnostics = {}
    diagnostics.update(page_count=len(doc), xref_count=doc.xref_length())
    if doc.needs_pass or doc.is_encrypted:
        return "encrypted_pdf"
    if doc.is_repaired:
        return "repaired_pdf"
    if not 1<=len(doc)<=100 or doc.xref_length()>30000:
        return "document_complexity_limit"
    if doc.is_form_pdf or doc.embfile_count() or doc.get_sigflags()>0:
        return "form_attachment_or_signature"
    xml=doc.get_xml_metadata() or ""
    if re.search(r"pdfaid:|pdfuaid:|pdfxid:",xml,re.I):
        return "archival_or_accessibility_standard"
    markers=re.compile(r"/(?:ByteRange|Sig|DocMDP|JavaScript|JS|Launch|RichMedia|XFA|EmbeddedFiles|EmbeddedFile|AcroForm|OpenAction|AA|StructTreeRoot|OCProperties|Encrypt|Collection|OutputIntents)\b")
    # Record names and object numbers only, never raw private PDF object text.
    found=collections.defaultdict(list)
    for x in range(1,doc.xref_length()):
        for name in {m.group(0)[1:] for m in markers.finditer(doc.xref_object(x,compressed=True))}:
            found[name].append(x)
    if found:
        diagnostics["sensitive_markers"]={k:{"count":len(v),"xref_sample":v[:20]} for k,v in sorted(found.items())}
        return "sensitive_pdf_structure"
    for page in doc:
        if page.first_annot or page.first_widget:
            return "annotations_or_widgets"
        if page.rect.width<=0 or page.rect.height<=0 or page.rect.width*page.rect.height>2500000:
            return "page_size_limit"
        if any(l.get("kind") not in (pymupdf.LINK_GOTO,pymupdf.LINK_URI) for l in page.get_links()):
            return "unsupported_link_action"
    return None

def snapshot(doc):
    pages=[]
    for page in doc:
        pix=page.get_pixmap(matrix=pymupdf.Matrix(2,2),alpha=False,annots=True)
        pages.append({"geometry":[list(page.mediabox),list(page.cropbox),page.rotation],
                      "text_sha256":sha(page.get_text("text").encode("utf-8")),
                      "render_sha256":sha(pix.samples),
                      "render_size":[pix.width,pix.height],
                      "links":freeze(page.get_links())})
    return {"pages":pages,"metadata":doc.metadata,"xml_sha256":sha((doc.get_xml_metadata() or "").encode()),"toc":freeze(doc.get_toc(simple=False)),"page_labels":doc.get_page_labels()}

def optimize_pdf(data):
    with pymupdf.open(stream=data,filetype="pdf") as doc:
        diagnostics={}
        reason=pdf_preflight(doc,diagnostics)
        if reason:
            return None,{"reason":reason,"preflight":diagnostics}
        before=snapshot(doc)
        candidate=doc.tobytes(garbage=4,deflate=True,deflate_images=True,deflate_fonts=True,use_objstms=1)
    with pymupdf.open(stream=candidate,filetype="pdf") as doc:
        candidate_diagnostics={}
        reason=pdf_preflight(doc,candidate_diagnostics)
        after=snapshot(doc) if not reason else None
    checks={"page_count":after is not None and len(before["pages"])==len(after["pages"]),
            "page_geometry":after is not None and [p["geometry"] for p in before["pages"]]==[p["geometry"] for p in after["pages"]],
            "text_exact":after is not None and [p["text_sha256"] for p in before["pages"]]==[p["text_sha256"] for p in after["pages"]],
            "render_exact_144dpi":after is not None and [(p["render_sha256"],p["render_size"]) for p in before["pages"]]==[(p["render_sha256"],p["render_size"]) for p in after["pages"]],
            "links_exact":after is not None and [p["links"] for p in before["pages"]]==[p["links"] for p in after["pages"]],
            "document_metadata":after is not None and all(before[k]==after[k] for k in ("metadata","xml_sha256","toc","page_labels"))}
    info={"pages":len(before["pages"]),"links":sum(len(p["links"]) for p in before["pages"]),"checks":checks,
          "candidate_bytes":len(candidate),"candidate_sha256":sha(candidate),"reason":reason,"preflight":diagnostics,"candidate_preflight":candidate_diagnostics}
    if not all(checks.values()):
        info["reason"]="content_or_structure_difference"
        return None,info
    if len(candidate)>=len(data):
        info["reason"]="no_savings"
        return None,info
    return candidate,info

def persist_bytes(ctx,gh,path,data):
    path=safe_path(path)
    require(len(data)<=16*1024*1024,"backup_size_limit")
    obj=request(GH+"/contents/"+path,ctx.private.token,github=True,body={"message":"Store private PDF preview bytes","content":base64.b64encode(data).decode(),"branch":"main"})
    commit=obj.get("commit",{}).get("sha")
    digest=blob_sha(data)
    require(obj.get("content",{}).get("sha")==digest and isinstance(commit,str) and HEX40.fullmatch(commit),"private_binary_write_failed")
    require(private_bytes(gh,commit,path)==data,"private_binary_readback_failed")
    return {"path":path,"git_blob":digest,"commit":commit,"sha256":sha(data),"bytes":len(data)}

def ref_checks(api,row):
    results=[]
    for ref in row["references"]:
        col, item, field=ref["collection"],ref["item"],ref["field"]
        require(col in ("article","settings") and re.fullmatch(r"[A-Za-z0-9_]+",field) and type(item) is int,"unexpected_reference_path")
        url="/items/settings" if col=="settings" else "/items/article/"+str(item)
        fields=field+(",status" if col=="article" else "")
        record=api.get(url,{"fields":fields})
        value=record.get(field)
        uid=row["file"]["id"]
        exact=isinstance(value,str) and uid.lower() in {u.lower() for u in UUID.findall(value)}
        results.append({**ref,"uuid_present":exact,"status":record.get("status"),"field_sha256":sha(value.encode()) if isinstance(value,str) else None})
    return results

def media_probe(data,ext):
    require(shutil.which("ffprobe"),"ffprobe_missing")
    with tempfile.TemporaryDirectory() as d:
        f=Path(d)/("asset"+ext)
        f.write_bytes(data)
        result=subprocess.run(["ffprobe","-v","error","-protocol_whitelist","file,pipe","-show_format","-show_streams","-of","json",str(f)],capture_output=True,timeout=60,check=False)
        require(result.returncode==0,"video_probe_failed")
        v=json.loads(result.stdout)
        streams=[{k:s.get(k) for k in ("codec_type","codec_name","width","height","duration","channels","sample_rate") if s.get(k) is not None} for s in v["streams"]]
        require(any(s["codec_type"]=="video" for s in streams),"video_stream_missing")
        return {"format":v["format"].get("format_name"),"duration":float(v["format"]["duration"]),"streams":streams}

def video_path(row,optimized=False):
    uid=row["file"]["id"]
    digest=row["sha256"] if optimized else row["source_sha256"]
    require(UUID.fullmatch(uid) and re.fullmatch(r"[0-9a-f]{64}",digest),"invalid_backup_identity")
    expected="optimized/"+digest+".webm" if optimized else "originals/"+uid+"-"+digest+".mp4"
    require(row["optimized" if optimized else "original"].replace("\\","/")==expected,"unexpected_video_path")
    return ROOT+expected

def review_video(ctx,api,gh,commit,row,current,refs,record):
    uid=row["file"]["id"]
    old=private_bytes(gh,commit,video_path(row))
    require(len(old)==row["before_bytes"] and sha(old)==row["source_sha256"],"original_video_backup_mismatch")
    record["original_probe"]=media_probe(old,".mp4")
    record["original_sha256"]=row["source_sha256"]
    if row["state"]=="prepared":
        expected=private_bytes(gh,commit,video_path(row,True))
        require(len(expected)==row["after_bytes"] and sha(expected)==row["sha256"],"optimized_video_backup_mismatch")
        require(current["type"]=="video/webm" and int(current["filesize"])==len(expected) and current["id"]==uid,"video_metadata_drift")
        digest,mime,data=row["sha256"],"video/webm",expected
        record["current_probe"]=media_probe(data,".webm")
        orig_types=collections.Counter(s["codec_type"] for s in record["original_probe"]["streams"])
        new_types=collections.Counter(s["codec_type"] for s in record["current_probe"]["streams"])
        require(orig_types==new_types and abs(record["original_probe"]["duration"]-record["current_probe"]["duration"])<=0.5,"video_stream_or_duration_drift")
        record["historical_savings_bytes"]=len(old)-len(data)
        record["state"]="already_optimized_verified"
    else:
        require(row["state"]=="no_savings" and all(current.get(k)==v for k,v in row["file"].items()),"video_metadata_drift")
        digest,mime,data=row["source_sha256"],"video/mp4",old
        record["current_probe"]=record["original_probe"]
        record["state"]="keep_mp4_no_prior_savings"
    raw_check(api.asset(uid),digest,len(data),mime)
    public=raw_check(api.asset(uid,public=True),digest,len(data),mime,allow_private=True)
    require(not any(r.get("status")=="published" for r in refs) or public==200,"published_video_not_public")
    record["public_status"]=public
    record["current_sha256"]=digest

def run(ctx,spec,report):
    require(ctx.mode=="preview" and set(spec)=={"stage","mode","state_sha","plan","ids","expected_count"} and spec["expected_count"]==14,"invalid_pdf_video_spec")
    require(shutil.which("ffprobe"),"ffprobe_missing")
    version=subprocess.run(["ffprobe","-version"],capture_output=True,text=True,timeout=15,check=False)
    require(version.returncode==0 and version.stdout.startswith("ffprobe version "),"ffprobe_unavailable")
    report["ffprobe_version"]=version.stdout.splitlines()[0]
    p=spec["plan"]
    require(set(p)=={"plan_commit","plan_path","plan_blob"} and p["plan_path"]=="ksors/storage-cleanup/plan-20261208T122959982472Z.json" and HEX40.fullmatch(p["plan_commit"]) and HEX40.fullmatch(p["plan_blob"]),"invalid_plan_identity")
    batch=verify_proof(ctx.private,ctx.state["stages"]["0090"]["proof"])
    gh=Client(ctx.private.token,pace=0.04)
    raw=private_bytes(gh,p["plan_commit"],p["plan_path"])
    require(blob_sha(raw)==p["plan_blob"],"plan_blob_mismatch")
    rows=select(json.loads(raw),spec["ids"])
    applied={r["id"] for r in batch["files"]}
    require(all((r["file"]["id"] in applied)==(r["state"]=="prepared") for r in rows if r["file"]["type"].startswith("video/")),"video_history_mismatch")
    api=ReadOnlyDirectus(ctx.url,ctx.token)
    report["plan"]=p
    report["pdf_engine"]=pymupdf.VersionBind
    print("0120: scanning live file inventory and references",flush=True)
    files,refs,blockers,counts=inventory(api,rows)
    report["collections_scanned"]=counts
    report["file_records_scanned"]=len(files)
    report["results"]=results=[]
    for i,row in enumerate(rows,1):
        uid=row["file"]["id"]
        current=files.get(uid)
        result={"id":uid,"before":row["file"],"current":current,"state":"verification_error",
                "live_classified_references":refs.get(uid,[]),"unclassified_references":blockers.get(uid,[])}
        try:
            require(current and api.file(uid)==current,"live_metadata_drift")
            actual=ref_checks(api,row)
            result["historical_reference_checks"]=actual
            require(all(r["uuid_present"] for r in actual),"historical_reference_drift")
            if row["state"]=="pdf_review":
                require(all(current.get(k)==v for k,v in row["file"].items()) and current["type"]=="application/pdf","pdf_metadata_drift")
                status,mime,data=api.asset(uid)
                require(status==200 and mime=="application/pdf" and len(data)==int(current["filesize"]) and data.startswith(b"%PDF-"),"pdf_source_mismatch")
                digest=sha(data)
                name=current["filename_download"]
                if name.startswith("ksors-wp-"):
                    require(name=="ksors-wp-"+digest+".pdf","content_addressed_pdf_hash_mismatch")
                public=raw_check(api.asset(uid,public=True),digest,len(data),mime,allow_private=True)
                require(not any(r.get("status")=="published" for r in actual) or public==200,"published_pdf_not_public")
                result["public_status"]=public
                result["original"]=persist_bytes(ctx,gh,ctx.root+"/assets/"+uid+"/original.pdf",data)
                candidate,info=optimize_pdf(data)
                result["pdf_verification"]=info
                if candidate is not None:
                    result["candidate"]=persist_bytes(ctx,gh,ctx.root+"/assets/"+uid+"/optimized.pdf",candidate)
                    result["potential_savings_bytes"]=len(data)-len(candidate)
                    result["state"]="pdf_candidate_review"
                else:
                    result["state"]="pdf_keep_original"
                    result["reason"]=info["reason"]
            else:
                review_video(ctx,api,gh,p["plan_commit"],row,current,actual,result)
        except (MigrationError,StorageError) as exc:
            result["state"]="verification_error"
            result["reason"]=str(exc)
        except (ValueError,TypeError,KeyError,OSError,RuntimeError,subprocess.SubprocessError):
            result["state"]="verification_error"
            result["reason"]="document_or_media_processing_error"
        results.append(result)
        ctx.private.write(ctx.root+"/journals/"+uid+"/review.json",result)
        print(f"0120 preview {i}/{len(rows)}: {result['state']}",flush=True)
    report["counts"]=dict(collections.Counter(r["state"] for r in results))
    report["potential_savings_bytes"]=sum(r.get("potential_savings_bytes",0) for r in results if r["state"]=="pdf_candidate_review")
    report["historical_video_savings_bytes"]=sum(r.get("historical_savings_bytes",0) for r in results if r["state"]=="already_optimized_verified")
    report["new_savings_bytes"]=0
    report["file_records_deleted"]=0
    report["articles_modified"]=0
    report["scope_limitations"]=["PDF candidates require separate approval; no universal equivalence guarantee from one renderer at 144 dpi","video stream/duration and hash verification is not a new quality comparison","external asset consumers not fully covered","no Directus writes"]
    return not report["counts"].get("verification_error")
