"""Pinned single-page editorial change with a verified backup and replay guard."""
import re
from migration.common.legal_html import PAGE_FIELDS, BLOCK_FIELDS, inventory
from migration.common.runtime import Private, require, request, HEX40
from migration.common.storage import Directus

PIN = "cc1086e44693f5a35de74fc2d02447a1e6b35bd3"


def changes(data, plan):
    page, block = plan["page"], plan["block"]
    require(page["contents"] == [block["id"]] and block["page_id"] == page["id"], "page_relation")
    for group, before, field, value, collection, fields in (
        ("blocks", block, "text", plan["html"], "page_content", BLOCK_FIELDS),
        ("pages", page, "title", plan["title"], "page", PAGE_FIELDS),
    ):
        require([r for r in data[group] if r["id"] == before["id"]] == [before], "document_drift")
        yield group, before, field, dict(before, **{field: value}), collection, fields


def run(ctx, spec, report):
    apply = ctx.mode == "apply"
    require(ctx.mode in ("preview", "apply") and spec["operation"] == "document_" + ctx.mode, "document_mode")
    pin = spec["plan"]
    require(pin["sha"] == PIN and re.fullmatch(r"migration/decisions/[a-z0-9-]+\.json", pin["path"]), "document_pin")
    plan, _ = ctx.private.read(pin["path"], PIN)
    api = Directus(ctx.url, ctx.token)
    data = inventory(api)
    scoped = list(changes(data, plan))
    backup = {group: before for group, before, *_ in scoped}
    rows = [row for row in scoped if row[1] != row[3]]
    require(bool(rows), "document_no_changes")
    remote = Private(ctx.private.token)
    path = "migration/backups/0160/document-" + ctx.root.split("/")[-1] + ".json"
    saved = {"path": path, "sha": remote.write(path, backup)}
    results = [{"collection": col, "id": b["id"], "field": f, "before_bytes": len(b[f].encode()),
                "after_bytes": len(a[f].encode()), "state": "preview_verified"}
               for _, b, f, a, col, _ in rows]
    report.update(operation=spec["operation"], plan=pin, backup=saved, results=results)
    ctx.private.write(ctx.root + "/journals/exact-plan.json", plan)
    if not apply:
        return True
    prev = spec["preview"]
    require(HEX40.fullmatch(prev["sha"]) and re.fullmatch(
        r"migration/runs/0160/0160-legal-html-preview-[a-z0-9-]+/\d+-\d+/report\.json", prev["path"]), "document_preview")
    proof, _ = ctx.private.read(prev["path"], prev["sha"])
    require(proof["status"] == "ok" and proof["operation"] == "document_preview"
            and proof["directus_write"] is False and proof["plan"] == pin
            and proof["state_sha"] == spec["state_sha"] and proof["results"] == results
            and saved["sha"] == proof["backup"]["sha"], "document_preview_drift")
    require(spec["approval"] == {"actor": "Anton Nazarov", "preview_sha": prev["sha"],
                                  "plan_sha": PIN}, "document_approval")
    report["guard"] = "migration/guards/0160/document-" + PIN + ".json"
    remote.write(report["guard"], {"preview": prev, "backup": saved, "root": ctx.root})
    expected = {k: {r["id"]: r for r in v} for k, v in data.items()}
    for (group, before, field, after, col, fields), result in zip(rows, results):
        route = "/items/" + col + "/" + str(before["id"])
        require(api.get(route, {"fields": fields}) == before, "document_prepatch")
        ctx.private.write(ctx.root + "/journals/intent-" + col + ".json", {"before": before, "after": after})
        report["directus_write"] = True
        result["state"] = "attempted"
        request(ctx.url + route, ctx.token, body={field: after[field]}, method="PATCH")
        actual = api.get(route, {"fields": fields})
        require(actual == after, "document_readback")
        ctx.private.write(ctx.root + "/journals/verified-" + col + ".json", actual)
        result["state"] = "verified"
        expected[group][before["id"]] = after
    require({k: {r["id"]: r for r in v} for k, v in inventory(api).items()} == expected, "document_global")
    report["global_readback_completed"] = True
    return True
