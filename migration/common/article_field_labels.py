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
