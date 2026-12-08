"""Guarded 0150: rewire one document to identical existing bytes. No deletion."""
from migration.common.runtime import require
from migration.common.storage import Directus, inventory, raw_check, UUID, HEX64
from migration.common.recovered_image_apply import single_request

OP="patch_document_file_only"

def expected_documents(rows,op):
    require(len(rows)==len({r["id"] for r in rows}),"duplicate_document_ids")
    byid={r["id"]:r for r in rows}
    require(op["document_id"]==4 and op["keep_document_ids"]==[2,4] and byid.get(4)==op["before"] and byid.get(2,{}).get("file")==op["canonical_file"],"document_snapshot_drift")
    require(op["before"]["file"]==op["previous_file"] and op["after"]==dict(op["before"],file=op["canonical_file"]),"unexpected_document_patch")
    return [op["after"] if r["id"]==4 else r for r in rows]

def checked_files(api,selected,op,expected_refs):
    files,refs,blockers,counts=inventory(api,selected)
    ids={op["canonical_file"],op["previous_file"],op["additional_unreferenced_file"]}
    require(len(ids)==3 and ids=={r["id"] for r in selected} and all(UUID.fullmatch(x) for x in ids) and ids<=set(files) and HEX64.fullmatch(op["sha256"]),"invalid_file_scope")
    result=[]
    for old in selected:
        uid=old["id"]
        f=files[uid]
        require(f==old["file"] and old["sha256"]==op["sha256"] and int(f["filesize"])==op["bytes_each"]==74627,"file_metadata_drift")
        require(not blockers.get(uid,[]),"unclassified_reference")
        observed=refs.get(uid,[])
        require(all(r.get("collection")=="document" and r.get("field")=="file" and r.get("kind")=="relation" for r in observed) and sorted(r["item"] for r in observed)==expected_refs[uid],"file_reference_drift")
        raw_check(api.asset(uid),op["sha256"],int(f["filesize"]),f["type"])
        public_status=raw_check(api.asset(uid,public=True),op["sha256"],int(f["filesize"]),f["type"])
        result.append({"id":uid,"file":f,"sha256":op["sha256"],"public_status":public_status,"references":observed,"unclassified_references":[]})
    return result,counts,len(files)

def rewire(ctx,spec,report):
    require(ctx.mode=="apply" and set(spec)=={"stage","mode","state_sha","plan","approval","operation"} and spec["operation"]==OP,"invalid_document_apply_spec")
    state=ctx.state["stages"]["0150"]
    require(state["status"]=="document_rewire_approved" and spec["plan"]==state["proposed_plan"] and spec["approval"]=={"path":state["approval"]["path"],"sha":state["approval"]["sha"]} and state["approval"]["document_rewire"] is True,"missing_exact_document_approval")
    plan,_=ctx.private.read(spec["plan"]["path"],spec["plan"]["sha"])
    approval,_=ctx.private.read(spec["approval"]["path"],spec["approval"]["sha"])
    op=plan["document_rewire"]
    require(plan["stage"]=="0150" and plan["status"]=="proposed_exact_plan" and plan["directus_write"] is False and approval["approved_plan"]==spec["plan"] and approval["document_operation"]==op and op["operation"]==OP,"plan_approval_mismatch")
    prior,_=ctx.private.read(plan["initial_preview"]["path"],plan["initial_preview"]["sha"])
    require(prior["stage"]=="0150" and prior["mode"]=="preview" and prior["status"]=="ok" and prior["directus_write"] is False and prior["exact_document_duplicates"]==3 and prior["document_records"] and len(prior["document_file_results"])==3 and all(r["public_status"]==200 and r["sha256"]==op["sha256"] for r in prior["document_file_results"]),"invalid_document_preview")
    selected=prior["document_file_results"]
    api=Directus(ctx.url,ctx.token)
    before=api.many("/items/document","*")
    expected=expected_documents(before,op)
    require(all(next((r for r in before if r["id"]==old["id"]),None)==old for old in prior["document_records"]),"document_preview_drift")
    oldrefs={op["canonical_file"]:[2],op["previous_file"]:[4],op["additional_unreferenced_file"]:[]}
    newrefs={op["canonical_file"]:[2,4],op["previous_file"]:[],op["additional_unreferenced_file"]:[]}
    files_before,counts,number=checked_files(api,selected,op,oldrefs)
    require(api.many("/items/document","*")==before,"document_drift_before_intent")
    ctx.private.read("migration/state.json",spec["state_sha"])
    guard="migration/guards/0150/document-rewire.json"
    intent={"operation":OP,"run_root":ctx.root,"plan":spec["plan"],"approval":spec["approval"],"before_documents":before,"expected_documents":expected,"files_before":files_before}
    ctx.private.write(guard,intent)
    ctx.private.write(ctx.root+"/journals/intent.json",intent)
    report.update(guard=guard,plan=spec["plan"],approval=spec["approval"],documents_modified=0,articles_modified=0,file_records_deleted=0,files_uploaded=0,patch_attempted=False,reference_collection_counts=counts,file_records_scanned=number,scope_limitations=["No concurrent manual editing during operation; Directus conditional CAS is not used.","File deletion is deferred to 0180; no physical savings claimed."])
    require(api.many("/items/document","*")==before,"document_drift_before_patch")
    ctx.private.read("migration/state.json",spec["state_sha"])
    report["directus_write"]=True
    report["patch_attempted"]=True
    single_request(lambda **kw:api.auth.session.patch(api.base+"/items/document/4",**kw),"document_patch",json={"file":op["canonical_file"]})
    after=api.many("/items/document","*")
    require(after==expected,"document_readback_mismatch_reconcile")
    files_after,after_counts,after_number=checked_files(api,selected,op,newrefs)
    require(after_counts==counts and after_number==number and api.many("/items/document","*")==expected,"post_reference_snapshot_drift_reconcile")
    result={"state":"verified","document_id":4,"old_file":op["previous_file"],"new_file":op["canonical_file"],"sha256":op["sha256"],"bytes_each":op["bytes_each"],"all_other_documents_and_fields_unchanged":True,"preserved_document_ids":[2,4],"before":op["before"],"after":op["after"],"file_results":files_after,"defer_file_deletion_ids":op["defer_file_deletion_ids"],"theoretical_savings_bytes":op["theoretical_savings_bytes"],"actual_savings_bytes":0}
    ctx.private.write(ctx.root+"/journals/verified.json",result)
    report.update(results=[result],counts={"verified":1},documents_modified=1)
    print("0150 shared document file verified; all records and assets preserved.",flush=True)
    return True
