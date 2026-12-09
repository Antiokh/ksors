"""Stage-aware orchestration. No arbitrary command execution or legacy replay."""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from migration.common.runtime import Private, MigrationError, require, request, EXPECTED_URL, HEX40
from migration.common.buffered_evidence import BufferedPrivate
from migration.pipeline import load_manifest, resolve, load_stage, check_dependencies

def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()

def revision(local):
    sha = subprocess.check_output(["git","rev-parse","HEAD"], cwd=ROOT, text=True).strip()
    require(HEX40.fullmatch(sha), "invalid_code_revision")
    if local:
        require(not subprocess.check_output(["git","status","--porcelain","--untracked-files=normal"], cwd=ROOT, text=True).strip(), "dirty_local_checkout")
        # Read-only local runs are allowed only from the same reviewed code as main.
        import urllib.request
        with urllib.request.urlopen("https://api.github.com/repos/Antiokh/ksors/git/ref/heads/main", timeout=20) as res:
            require(json.load(res)["object"]["sha"] == sha, "local_revision_not_main")
    else:
        require(os.getenv("GITHUB_REPOSITORY") == "Antiokh/ksors" and os.getenv("GITHUB_REF") == "refs/heads/main" and os.getenv("GITHUB_SHA") == sha, "untrusted_context")
    return sha

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", action="store_true", help="Use trusted clean main checkout and existing environment credentials; read-only")
    parser.add_argument("--request", type=Path, help="Local pointer JSON only")
    args = parser.parse_args()
    require(args.local or args.request is None, "custom_pointer_requires_local")
    stages = load_manifest()
    pointer = json.loads((args.request or ROOT / "automation/request.json").read_text(encoding="utf-8"))
    step, mode = resolve(pointer, stages)
    # Only reviewed guarded write stages may apply on trusted main Actions; never locally.
    require(mode in ("preview","verify") or (mode=="apply" and step["id"] in ("0140","0150","0160","0170") and not args.local), "apply_not_enabled")
    code_sha = revision(args.local)
    stage_id, task_id = step["id"], pointer["id"]
    run_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M%S%f") if args.local else os.getenv("GITHUB_RUN_ID","")
    attempt = "1" if args.local else os.getenv("GITHUB_RUN_ATTEMPT","")
    require(run_id.isdigit() and attempt.isdigit(), "invalid_run_id")
    pat, token = os.getenv("DATA_ACCESS",""), os.getenv("DIRECTUS_TOKEN","")
    url = os.getenv("DIRECTUS_URL","").rstrip("/")
    require(pat and token and url == EXPECTED_URL, "missing_or_invalid_configuration")
    private = Private(pat)
    private.check()
    root = f"migration/runs/{stage_id}/{task_id}/{run_id}-{attempt}"
    # Editorial and routing previews publish evidence in one commit after execution.
    if stage_id in ("0160", "0170"):
        private = BufferedPrivate(pat, root)
    ctx = SimpleNamespace(private=private, mode=mode, url=url, token=token, root=root)
    report = {"schema_version":1,"stage":stage_id,"mode":mode,"task_id":task_id,"run_id":run_id,"attempt":attempt,"code_sha":code_sha,"entrypoint":step["entrypoint"],"entrypoint_sha256":hashlib.sha256((ROOT / step["entrypoint"]).read_bytes()).hexdigest(),"manifest_sha256":hashlib.sha256((ROOT / "migration/pipeline.json").read_bytes()).hexdigest(),"spec_sha":pointer["spec_sha"],"started_at":now(),"directus_write":False,"checks":{}}
    print(f"Stage {stage_id} mode {mode}: starting", flush=True)
    private.write(root + "/metadata.json", report)
    try:
        spec, _ = private.read(f"migration/requests/{stage_id}/{task_id}.json", pointer["spec_sha"])
        require(isinstance(spec, dict) and spec.get("stage") == stage_id and spec.get("mode") == mode and isinstance(spec.get("state_sha"),str) and HEX40.fullmatch(spec["state_sha"]), "request_binding_mismatch")
        private.write(root + "/request.json", spec)
        report["checks"]["request"] = "ok"
        ctx.state, state_sha = private.read("migration/state.json", spec["state_sha"])
        report["state_sha"] = state_sha
        report["dependencies"] = check_dependencies(private, step, ctx.state)
        report["checks"]["dependencies"] = "ok"
        print("Dependency evidence verified.", flush=True)
        require(bool(request(url + "/users/me?fields=id", token).get("data",{}).get("id")), "directus_auth_failed")
        report["checks"]["directus_auth"] = "ok"
        report["checks"]["stage"] = "ok" if load_stage(step).run(ctx, spec, report) else "verification_failed"
        report["status"] = "ok" if report["checks"]["stage"] == "ok" else "failed"
    except MigrationError as exc:
        report["status"] = "failed"
        report["error"] = str(exc)
    except Exception:
        report["status"] = "failed"
        report["error"] = "unexpected_error"
    report["finished_at"] = now()
    private.write(root + "/report.json", report)
    if isinstance(private, BufferedPrivate):
        private.flush()
    print("Private report written and verified. Stage status: " + report["status"], flush=True)
    return 0 if report["status"] == "ok" else 1

if __name__ == "__main__":
    try:
        sys.exit(main())
    except MigrationError as exc:
        print("Runner stopped: " + str(exc), flush=True)
        sys.exit(1)
    except Exception:
        print("Runner stopped: unexpected_error", flush=True)
        sys.exit(1)
