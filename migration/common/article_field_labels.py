"""Read and preview Article field labels; no item or schema writes."""
from copy import deepcopy
import re
from migration.common.runtime import Private, require, HEX40
from migration.common.storage import Directus

LANG = "ru-RU"

def inventory(api):
    rows = api.get("/fields/article")
    require(isinstance(rows, list) and rows, "article_fields_empty")
    fields = {}
    for row in rows:
        key = row.get("field")
        require(row.get("collection") == "article" and isinstance(key, str)
                and re.fullmatch(r"[a-zA-Z0-9_]+", key) and key not in fields,
                "invalid_article_field")
        require(isinstance(row.get("meta"), dict), "missing_field_metadata")
        fields[key] = row
    return fields

def proposed(fields, labels):
    require(isinstance(labels, dict) and labels and all(isinstance(k, str)
            and isinstance(v, str) and v.strip() == v and 0 < len(v) <= 100
            and re.search(r"[А-Яа-яЁё]", v) for k, v in labels.items()), "invalid_labels")
    rows=[]
    for key, field in sorted(fields.items()):
        old = field["meta"].get("translations")
        require(old is None or isinstance(old,list), "invalid_translations")
        translations = deepcopy(old or [])
        require(all(isinstance(t,dict) and isinstance(t.get("language"),str)
                    and isinstance(t.get("translation"),str) for t in translations),
                "invalid_translation_entry")
        ru = [t for t in translations if t["language"] == LANG]
        require(len(ru) <= 1, "duplicate_russian_translation")
        before = ru[0]["translation"] if ru else None
        target = labels.get(key)
        if target is None:
            state="review_unmapped"
            after=old
        elif before == target:
            state="unchanged"
            after=old
        else:
            state="missing" if not before else "review_existing"
            if ru:
                ru[0]["translation"]=target
            else:
                translations.append({"language":LANG,"translation":target})
            after=translations
        rows.append({"field":key,"before_label":before,"proposed_label":target,
                     "state":state,"before":field,"after_translations":after})
    return rows

def run(ctx,spec,report):
    require(ctx.mode=="preview" and spec.get("operation")=="article_field_labels_preview"
            and set(spec)=={"stage","mode","state_sha","operation","labels"},
            "article_labels_preview_request")
    pin=spec["labels"]
    require(isinstance(pin,dict) and set(pin)=={"path","sha"} and
            re.fullmatch(r"migration/decisions/0160-article-field-labels-[a-z0-9-]+\.json",pin["path"])
            and HEX40.fullmatch(pin["sha"]), "article_labels_pin")
    labels,_=ctx.private.read(pin["path"],pin["sha"])
    require(labels.get("collection")=="article" and labels.get("language")==LANG, "article_labels_scope")
    fields=inventory(Directus(ctx.url,ctx.token))
    rows=proposed(fields,labels["labels"])
    path="migration/backups/0160/article-fields-"+ctx.root.split("/")[-1]+".json"
    remote=Private(ctx.private.token)
    digest=remote.write(path,fields)
    require(remote.read(path,digest)[0]==fields,"article_fields_backup_mismatch")
    journal=ctx.root+"/journals/exact-field-labels.json"
    ctx.private.write(journal,{"collection":"article","language":LANG,"rows":rows,
                               "missing_from_live":sorted(set(labels["labels"])-set(fields))})
    report.update(operation=spec["operation"],labels=pin,backup={"path":path,"sha":digest},
                  journal=journal,scope_count=len(rows),
                  counts={s:sum(r["state"]==s for r in rows) for s in
                          ("missing","review_existing","unchanged","review_unmapped")},
                  results=[{k:r[k] for k in ("field","before_label","proposed_label","state")} for r in rows],
                  missing_from_live=sorted(set(labels["labels"])-set(fields)),
                  exact_preview_verified=True,fields_modified=0,articles_modified=0)
    return True

def expected_field(row):
    result=deepcopy(row["before"])
    result["meta"]["translations"]=row["after_translations"]
    return result

def apply(ctx,spec,report):
    from migration.common.runtime import request
    require(ctx.mode=="apply" and spec.get("operation")=="article_field_labels_apply"
            and set(spec)=={"stage","mode","state_sha","operation","labels","preview","journal","approval"},
            "article_labels_apply_request")
    pin=spec["labels"]
    require(isinstance(pin,dict) and set(pin)=={"path","sha"} and
            re.fullmatch(r"migration/decisions/0160-article-field-labels-[a-z0-9-]+\.json",pin["path"])
            and HEX40.fullmatch(pin["sha"]), "article_labels_pin")
    labels,_=ctx.private.read(pin["path"],pin["sha"])
    require(labels.get("collection")=="article" and labels.get("language")==LANG,"article_labels_scope")
    prev=spec["preview"]
    require(set(prev)=={"path","sha"} and
            re.fullmatch(r"migration/runs/0160/0160-article-field-labels-preview-[a-z0-9-]+/[0-9]+-[0-9]+/report\.json",prev["path"])
            and HEX40.fullmatch(prev["sha"]), "article_labels_preview_pin")
    proof,_=ctx.private.read(prev["path"],prev["sha"])
    require(proof.get("status")=="ok" and proof.get("operation")=="article_field_labels_preview"
            and proof.get("directus_write") is False and proof.get("labels")==pin
            and proof.get("exact_preview_verified") is True and proof.get("scope_count")==21
            and proof.get("counts")=={"missing":20,"review_existing":0,"unchanged":1,"review_unmapped":0}
            and proof.get("missing_from_live")==[] and proof.get("fields_modified")==0
            and proof.get("checks")=={"request":"ok","dependencies":"ok","directus_auth":"ok","stage":"ok"},
            "article_labels_preview_not_verified")
    journal=spec["journal"]
    require(set(journal)=={"path","sha"} and journal["path"]==proof["journal"]
            and HEX40.fullmatch(journal["sha"]), "article_labels_journal_pin")
    require(spec["approval"]=={"actor":"Anton Nazarov","preview_sha":prev["sha"],
                               "journal_sha":journal["sha"],"labels_sha":pin["sha"]},
            "article_labels_exact_approval_missing")
    prior,_=ctx.private.read(proof["backup"]["path"],proof["backup"]["sha"])
    prior_journal,_=ctx.private.read(journal["path"],journal["sha"])
    api=Directus(ctx.url,ctx.token)
    fields=inventory(api)
    require(fields==prior,"article_fields_metadata_drift")
    rows=proposed(fields,labels["labels"])
    require(prior_journal=={"collection":"article","language":LANG,"rows":rows,"missing_from_live":[]},
            "article_fields_preview_journal_drift")
    require(len(rows)==21 and set(labels["labels"])==set(fields)
            and sum(r["state"]=="missing" for r in rows)==20
            and sum(r["state"]=="unchanged" for r in rows)==1,"article_fields_apply_scope")
    remote=Private(ctx.private.token)
    backup_path="migration/backups/0160/article-fields-"+ctx.root.split("/")[-1]+".json"
    backup_sha=remote.write(backup_path,fields)
    require(remote.read(backup_path,backup_sha)[0]==prior,"article_fields_backup_mismatch")
    backup={"path":backup_path,"sha":backup_sha}
    guard="migration/guards/0160/article-field-labels-"+prev["sha"]+".json"
    remote.write(guard,{"preview":prev,"journal":journal,"approval":spec["approval"],
                        "backup":backup,"run_root":ctx.root})
    report.update(operation=spec["operation"],preview=prev,journal=journal,labels=pin,
                  backup=backup,guard=guard,scope_count=21,fields_modified=0,articles_modified=0,
                  results=[{k:r[k] for k in ("field","before_label","proposed_label","state")} for r in rows])
    expected=deepcopy(fields)
    for row,result in zip(rows,report["results"]):
        if row["state"]=="unchanged":
            continue
        key=row["field"]
        path="/fields/article/"+key
        require(api.get(path)==row["before"],"article_field_prepatch_drift")
        # No mutation except meta.translations, and no automated retry.
        ctx.private.write(ctx.root+"/journals/intent-"+key+".json",row)
        report["directus_write"]=True
        result["state"]="patch_attempted"
        request(ctx.url+path,ctx.token,body={"meta":{"translations":row["after_translations"]}},method="PATCH")
        actual=api.get(path)
        expected[key]=expected_field(row)
        require(actual==expected[key],"article_field_readback_mismatch")
        ctx.private.write(ctx.root+"/journals/verified-"+key+".json",actual)
        result["state"]="verified"
        report["fields_modified"]+=1
    require(inventory(api)==expected,"article_fields_global_readback_mismatch")
    report["global_readback_completed"]=True
    report["counts"]={"verified":20,"unchanged":1}
    return True
