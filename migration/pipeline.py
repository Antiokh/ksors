"""Resolve only checked-in numbered stages and pinned dependency evidence."""
import importlib.util
import json
import re
from pathlib import Path
from migration.common.runtime import HEX40, MigrationError, require, safe_path

ROOT = Path(__file__).resolve().parent.parent
MODES = {"preview", "apply", "verify"}

def load_manifest(path=None):
    manifest = json.loads((path or ROOT / "migration/pipeline.json").read_text(encoding="utf-8"))
    require(manifest.get("schema_version") == 1 and isinstance(manifest.get("steps"), list), "invalid_manifest")
    seen = {}
    for step in manifest["steps"]:
        sid, name = step.get("id"), step.get("name")
        require(isinstance(sid, str) and re.fullmatch(r"[0-9]{4}", sid) and sid not in seen and (not seen or sid > next(reversed(seen))), "invalid_stage_order")
        require(isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9_]*", name), "invalid_stage_name")
        deps = step.get("depends_on")
        require(isinstance(deps, list) and len(set(deps)) == len(deps) and all(x in seen for x in deps), "invalid_stage_dependencies")
        entry = step.get("entrypoint")
        if entry is not None:
            require(entry == f"migration/steps/{sid}_{name}.py", "invalid_stage_entrypoint")
            modes = step.get("modes")
            require(isinstance(modes, list) and bool(modes) and set(modes) <= MODES, "invalid_stage_modes")
            tools = step.get("tools_by_mode")
            require(isinstance(tools, dict) and set(tools) == set(modes), "invalid_stage_tool_modes")
            for required in tools.values():
                require(isinstance(required, list) and all(isinstance(x, str) and x in ("ffprobe", "ffmpeg") for x in required) and len(set(required)) == len(required), "invalid_stage_tools")
            proofs = step.get("dependency_proofs", {})
            require(isinstance(proofs, dict) and set(proofs) == set(deps) and all(v in ("legacy_storage_batch","legacy_storage_apply","numbered_storage_review","numbered_pdf_video_review","numbered_document_originals_review","numbered_image_recovery_reconciliation","numbered_canonical_content_consolidation","numbered_category_residual_reconciliation") for v in proofs.values()), "invalid_dependency_proof_types")
        seen[sid] = step
    return seen

def resolve(pointer, stages):
    require(isinstance(pointer, dict) and set(pointer) in ({"id","stage","spec_sha"},{"id","stage","mode","spec_sha"}), "invalid_stage_pointer")
    sid, task, sha = pointer["stage"], pointer["id"], pointer["spec_sha"]
    mode = pointer.get("mode", "preview")
    require(isinstance(sid, str) and sid in stages, "unknown_stage")
    require(isinstance(task, str) and re.fullmatch(sid + r"-[a-z0-9-]{1,59}", task), "invalid_task_id")
    require(isinstance(sha, str) and HEX40.fullmatch(sha), "invalid_request_sha")
    step = stages[sid]
    require(step.get("entrypoint") is not None, "stage_not_implemented")
    require(isinstance(mode, str) and mode in step["modes"], "stage_mode_not_enabled")
    return step, mode

def required_tools(pointer, stages):
    step, mode = resolve(pointer, stages)
    return list(step["tools_by_mode"][mode])

def load_stage(step):
    path = ROOT / step["entrypoint"]
    require(path.is_file() and not path.is_symlink() and path.resolve().parent == ROOT / "migration/steps", "stage_file_missing_or_unsafe")
    spec = importlib.util.spec_from_file_location("ksors_stage_" + step["id"], path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    require(callable(getattr(module, "run", None)), "stage_entrypoint_missing")
    return module

def verify_proof(private, proof):
    require(isinstance(proof, dict) and set(proof) == {"path","sha","kind","expected_count"}, "invalid_dependency_proof")
    path, kind, n = safe_path(proof["path"]), proof["kind"], proof["expected_count"]
    require(type(n) is int and n > 0, "invalid_expected_count")
    if kind == "legacy_storage_batch":
        require(re.fullmatch(r"ksors/storage-cleanup/replace-batch-[0-9]+T[0-9]+Z\.json", path) and n == 75, "unexpected_batch_proof")
    elif kind == "legacy_storage_apply":
        require(re.fullmatch(r"automation/results/storage-apply-[a-z0-9-]+-[0-9]+-[0-9]+\.json", path) and n == 25, "unexpected_apply_proof")
    elif kind == "numbered_storage_review":
        require(re.fullmatch(r"migration/runs/0110/0110-[a-z0-9-]+/[0-9]+-[0-9]+/report\.json", path) and n == 51, "unexpected_review_proof")
    elif kind == "numbered_pdf_video_review":
        require(re.fullmatch(r"migration/runs/0120/0120-[a-z0-9-]+/[0-9]+-[0-9]+/report\.json", path) and n == 14, "unexpected_pdf_video_proof")
    elif kind == "numbered_document_originals_review":
        require(re.fullmatch(r"migration/runs/0130/0130-[a-z0-9-]+/[0-9]+-[0-9]+/report\.json", path) and n == 7, "unexpected_document_originals_proof")
    elif kind == "numbered_image_recovery_reconciliation":
        require(re.fullmatch(r"migration/runs/0140/0140-[a-z0-9-]+/[0-9]+-[0-9]+/report\.json", path) and n == 1, "unexpected_image_recovery_proof")
    elif kind == "numbered_canonical_content_consolidation":
        require(re.fullmatch(r"migration/runs/0150/0150-[a-z0-9-]+/[0-9]+-[0-9]+/report\.json", path) and n == 5, "unexpected_content_consolidation_proof")
    elif kind == "numbered_category_residual_reconciliation":
        require(re.fullmatch(r"migration/runs/0160/0160-category-residual-apply-[a-z0-9-]+/[0-9]+-[0-9]+/report\.json", path) and n == 99, "unexpected_category_proof")
    else:
        raise MigrationError("unsupported_proof_kind")
    data, digest = private.read(path, proof["sha"])
    require(isinstance(data, dict), "invalid_proof_report")
    if kind == "legacy_storage_batch":
        counts = data.get("counts", {})
        require(data.get("apply") is True and counts == {"verified":74,"already_verified":1} and len(data.get("files", [])) == n and data.get("file_records_deleted") == 0 and data.get("articles_modified") == 0, "dependency_not_verified")
    elif kind == "legacy_storage_apply":
        rows = data.get("results", [])
        require(data.get("task") == "storage_apply" and data.get("status") == "ok" and data.get("directus_write") is True and data.get("counts") == {"verified":n} and len(rows) == n and all(r.get("state") == "verified" for r in rows) and len({r.get("id") for r in rows}) == n and all(v == "ok" for v in data.get("checks", {}).values()) and data.get("checks", {}).get("storage") == "ok", "dependency_not_verified")
    elif kind == "numbered_storage_review":
        rows = data.get("results", [])
        counts = data.get("counts", {})
        require(data.get("stage") == "0110" and data.get("mode") == "preview" and data.get("status") == "ok" and data.get("directus_write") is False and len(rows) == n and len({r.get("id") for r in rows}) == n and counts == {"blocked_reference":15,"retention_review":35,"protected_review":1} and all(sum(r.get("state")==k for r in rows)==v for k,v in counts.items()) and data.get("ready_ids") == [] and data.get("file_records_deleted") == 0 and data.get("articles_modified") == 0 and data.get("checks",{}).get("stage") == "ok", "dependency_review_incomplete")
    elif kind == "numbered_pdf_video_review":
        rows = data.get("results", [])
        counts = data.get("counts", {})
        require(data.get("stage") == "0120" and data.get("mode") == "preview" and data.get("status") == "ok" and data.get("directus_write") is False and len(rows) == n and len({r.get("id") for r in rows}) == n and counts == {"pdf_keep_original":10,"already_optimized_verified":3,"keep_mp4_no_prior_savings":1} and all(sum(r.get("state")==k for r in rows)==v for k,v in counts.items()) and all(r.get("public_status")==200 and r.get("historical_reference_checks") and all(x.get("uuid_present") is True for x in r["historical_reference_checks"]) for r in rows) and data.get("file_records_deleted")==0 and data.get("articles_modified")==0 and data.get("checks",{}).get("stage")=="ok", "dependency_pdf_video_incomplete")
    elif kind == "numbered_document_originals_review":
        rows = data.get("results", [])
        counts = {"archive_only_review":4,"explicit_link_review":3}
        require(data.get("stage") == "0130" and data.get("mode") == "preview" and data.get("status") == "ok" and data.get("directus_write") is False and len(rows) == n and len({r.get("sha256") for r in rows}) == n and all(r.get("original_verified") is True and isinstance(r.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", r["sha256"]) and type(r.get("bytes")) is int and r["bytes"] > 0 for r in rows) and data.get("counts") == counts and all(sum(r.get("state")==k for r in rows)==v for k,v in counts.items()) and sum(r["bytes"] for r in rows)==data.get("verified_original_bytes")==1047804 and data.get("file_records_deleted")==0 and data.get("articles_modified")==0 and data.get("documents_modified")==0 and data.get("checks")=={"request":"ok","dependencies":"ok","directus_auth":"ok","stage":"ok"}, "dependency_document_originals_incomplete")
    elif kind == "numbered_image_recovery_reconciliation":
        rows=data.get("results", [])
        require(data.get("stage")=="0140" and data.get("mode")=="preview" and data.get("status")=="ok" and data.get("directus_write") is False and data.get("checks")=={"request":"ok","dependencies":"ok","directus_auth":"ok","stage":"ok"} and data.get("counts")=={"verified":1,"unresolved":6} and data.get("prior_files_uploaded")==data.get("prior_articles_modified")==1 and data.get("files_uploaded")==data.get("articles_modified")==data.get("file_records_deleted")==0 and len(rows)==n, "dependency_image_recovery_incomplete")
        row=rows[0]
        diff=row.get("diff",{})
        require(row.get("state")=="verified" and row.get("public_verified") is True and row.get("other_fields_unchanged") is True and diff.get("text_matches_intent") is True and diff.get("unexpected_fields")==[] and diff.get("keys_equal") is True and diff.get("current_new_url_count")==1 and diff.get("current_old_url_count")==0 and row.get("bytes_after")==42050 and row.get("bytes_before_original")==130016, "dependency_image_reference_unverified")
    elif kind == "numbered_canonical_content_consolidation":
        rows=data.get("results",[])
        require(data.get("stage")=="0150" and data.get("mode")=="apply" and data.get("status")=="ok" and data.get("directus_write") is True and data.get("checks")=={"request":"ok","dependencies":"ok","directus_auth":"ok","stage":"ok"} and data.get("counts")=={"canonical_content_verified":n} and data.get("articles_modified")==n and len(rows)==n and all(r.get("state")=="canonical_content_verified" and r.get("duplicate_unchanged") is True for r in rows) and len({r["ids"][0] for r in rows})==n and data.get("remaining_duplicate_ids")==[r["ids"][1] for r in rows] and data.get("duplicates_retired")==data.get("articles_deleted")==data.get("file_records_deleted")==data.get("files_uploaded")==data.get("documents_modified")==0 and data.get("category_relations_added")==3 and data.get("gallery_relations_added")==14 and data.get("assets_verified")==73 and data.get("redirect_count")==12, "dependency_content_consolidation_incomplete")
    elif kind == "numbered_category_residual_reconciliation":
        ids = data.get("verified_ids", [])
        require(data.get("stage")=="0160" and data.get("mode")=="apply" and data.get("operation")=="category_residual_apply" and data.get("status")=="ok" and data.get("directus_write") is True and data.get("checks")=={"request":"ok","dependencies":"ok","directus_auth":"ok","stage":"ok"} and data.get("global_readback_completed") is True and data.get("scope_count")==n and len(ids)==len(set(ids))==n and data.get("article_count")==508 and data.get("category_relations_added")==126 and data.get("category_relations_removed")==17 and data.get("junction_count_before")==1223 and data.get("junction_count_after")==1332 and all(data.get(k)==0 for k in ("articles_modified","categories_created","documents_modified","files_uploaded","file_records_deleted")), "dependency_category_reconciliation_incomplete")
    return data

def check_dependencies(private, step, state):
    require(isinstance(state, dict) and state.get("schema_version") == 1 and isinstance(state.get("stages"), dict), "invalid_state")
    result = []
    for sid in step["depends_on"]:
        entry = state["stages"].get(sid, {})
        kind = step["dependency_proofs"][sid]
        expected_status = "review_completed" if kind in ("numbered_storage_review","numbered_pdf_video_review","numbered_document_originals_review") else "verified"
        if kind == "numbered_canonical_content_consolidation":
            expected_status = "content_consolidation_verified_retirement_deferred"
        if kind == "numbered_category_residual_reconciliation":
            # Early routing preview depends only on verified category work, not editorial closure.
            category = entry.get("category_residual_apply", {})
            require(category.get("status")=="applied_verified" and category.get("global_readback_completed") is True and category.get("scope_count")==99, "dependency_category_reconciliation_pending")
            expected_status = "applied_verified"
            proof = {"path":category.get("path"),"sha":category.get("sha"),"kind":kind,"expected_count":99}
        else:
            require(entry.get("status") == expected_status, "dependency_not_verified")
            proof = entry.get("proof")
        require(isinstance(proof, dict) and proof.get("kind") == step["dependency_proofs"][sid], "dependency_proof_kind_mismatch")
        verify_proof(private, proof)
        result.append({"stage":sid,"status":expected_status,"proof":proof})
    return result
