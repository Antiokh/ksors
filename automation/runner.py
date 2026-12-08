"""Read-only Directus jobs; inputs and reports remain private."""
import base64
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.request
import urllib.parse
from pathlib import Path

REPO = "Antiokh/ksors-data"
GH = "https://api.github.com/repos/" + REPO
EXPECTED_URL = "https://sunarodnici.rs/data"

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

class CheckFailed(Exception):
    pass

OPENER = urllib.request.build_opener(NoRedirect)

def request(url, token, *, github=False, body=None):
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json" if github else "application/json",
        "User-Agent": "ksors-migration-runner",
    }
    if github:
        headers["X-GitHub-Api-Version"] = "2022-11-28"
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, headers=headers,
        data=None if body is None else json.dumps(body).encode(),
        method="GET" if body is None else "PUT")
    try:
        with OPENER.open(req, timeout=30) as res:
            return json.loads(res.read(4 * 1024 * 1024))
    except urllib.error.HTTPError as exc:
        raise CheckFailed("http_" + str(exc.code)) from None
    except Exception:
        raise CheckFailed("transport_or_response_error") from None

def check(report, label, func):
    try:
        if not func():
            raise CheckFailed("unexpected_response")
        report["checks"][label] = "ok"
    except CheckFailed as exc:
        report["checks"][label] = str(exc)
    except Exception:
        report["checks"][label] = "unexpected_error"

COLLECTIONS = {
    "article", "article_article_category", "article_category", "article_files",
    "document", "document_type", "history", "location", "organization",
    "page", "page_content", "partner", "person", "settings",
}
ALLOWED_PARAMS = {"fields", "filter", "sort", "limit", "offset", "page", "search", "meta"}
SENSITIVE_FIELDS = {"token", "password", "password_hash", "secret", "tfa_secret", "access_token", "refresh_token", "email", "auth_data"}
REPORT_LIMIT = 700000

def validated_query(query):
    if not isinstance(query, dict) or set(query) != {"path", "params"}:
        raise CheckFailed("invalid_query")
    path, params = query["path"], query["params"]
    if not isinstance(path, str) or not isinstance(params, dict) or set(params) - ALLOWED_PARAMS:
        raise CheckFailed("invalid_query")
    segments = path.split("/")
    if segments[0] != "":
        raise CheckFailed("unsupported_path")
    if len(segments) in (3, 4) and segments[1] == "items" and segments[2] in COLLECTIONS:
        item = segments[3] if len(segments) == 4 else None
    elif len(segments) in (2, 3) and segments[1] == "files":
        item = segments[2] if len(segments) == 3 else None
    else:
        raise CheckFailed("unsupported_path")
    if item is not None and not re.fullmatch(r"[0-9]+|[0-9a-fA-F-]{36}", item):
        raise CheckFailed("invalid_item_id")
    fields = params.get("fields")
    if not isinstance(fields, str) or not fields or len(fields) > 2048:
        raise CheckFailed("explicit_fields_required")
    for field in fields.split(","):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*", field):
            raise CheckFailed("invalid_field")
        if any(part.lower() in SENSITIVE_FIELDS for part in field.split(".")):
            raise CheckFailed("sensitive_field")
    args = dict(params)
    if item is None:
        args.setdefault("limit", 50)
    if "limit" in args and (type(args["limit"]) is not int or not 1 <= args["limit"] <= 200):
        raise CheckFailed("invalid_limit")
    for key in ("offset", "page"):
        if key in args and (type(args[key]) is not int or not (0 if key == "offset" else 1) <= args[key] <= 100000):
            raise CheckFailed("invalid_pagination")
    if "offset" in args and "page" in args:
        raise CheckFailed("ambiguous_pagination")
    if "filter" in args:
        if not isinstance(args["filter"], dict):
            raise CheckFailed("invalid_filter")
        args["filter"] = json.dumps(args["filter"], ensure_ascii=False, separators=(",", ":"))
    for key in ("sort", "search", "meta"):
        if key in args and (not isinstance(args[key], str) or len(args[key]) > 1024):
            raise CheckFailed("invalid_parameter")
    encoded = urllib.parse.urlencode(args)
    if len(encoded) > 12000:
        raise CheckFailed("query_too_large")
    return path + "?" + encoded

def read_job(task, report, pat, token, url):
    spec = request(GH + "/contents/automation/requests/" + task["id"] + ".json?ref=main", pat, github=True)
    if spec.get("sha") != task["spec_sha"]:
        raise CheckFailed("request_sha_mismatch")
    try:
        raw = base64.b64decode(spec.get("content", ""))
        body = json.loads(raw)
    except Exception:
        raise CheckFailed("invalid_request_spec") from None
    if not isinstance(body, dict) or set(body) != {"queries"}:
        raise CheckFailed("invalid_request_spec")
    queries = body["queries"]
    if not isinstance(queries, list) or not 1 <= len(queries) <= 10:
        raise CheckFailed("invalid_query_count")
    # Validate every query before executing any.
    paths = [validated_query(q) for q in queries]
    report["spec_sha"] = task["spec_sha"]
    results = []
    for index, path in enumerate(paths):
        result = request(url + path, token)
        if not isinstance(result, dict) or "data" not in result:
            raise CheckFailed("unexpected_query_response")
        results.append({"index": index, "data": result["data"], "meta": result.get("meta")})
        if len(json.dumps(results, ensure_ascii=False).encode()) > REPORT_LIMIT - 20000:
            raise CheckFailed("result_too_large_split_request")
    report["results"] = results
    return True

def main():
    if os.getenv("GITHUB_REPOSITORY") != "Antiokh/ksors" or os.getenv("GITHUB_REF") != "refs/heads/main":
        raise CheckFailed("untrusted_context")
    task = json.loads(Path("automation/request.json").read_text(encoding="utf-8"))
    if not isinstance(task, dict) or not isinstance(task.get("id"), str) or not re.fullmatch(r"[a-z0-9-]{1,64}", task["id"]):
        raise CheckFailed("unsupported_request")
    if task.get("task") == "smoke" and set(task) == {"id", "task"}:
        pass
    elif task.get("task") in ("read", "storage_preview", "storage_apply") and set(task) == {"id", "task", "spec_sha"} and isinstance(task["spec_sha"], str) and re.fullmatch(r"[0-9a-f]{40}", task["spec_sha"]):
        pass
    else:
        raise CheckFailed("unsupported_request")
    run = os.environ["GITHUB_RUN_ID"]
    attempt = os.environ["GITHUB_RUN_ATTEMPT"]
    if not run.isdigit() or not attempt.isdigit():
        raise CheckFailed("invalid_run")
    pat = os.getenv("DATA_ACCESS", "")
    token = os.getenv("DIRECTUS_TOKEN", "")
    url = os.getenv("DIRECTUS_URL", "").rstrip("/")
    report = {
        "task_id": task["id"], "task": task["task"],
        "run_id": run, "attempt": attempt,
        "time": dt.datetime.now(dt.timezone.utc).isoformat(),
        "directus_write": False, "checks": {}
    }
    if not pat:
        raise CheckFailed("missing_data_access")
    meta = request(GH, pat, github=True)
    if meta.get("private") is not True or meta.get("full_name") != REPO or meta.get("default_branch") != "main":
        raise CheckFailed("unexpected_data_repository")
    report["checks"]["private_repo"] = "ok"
    check(report, "private_read", lambda: bool(request(
        GH + "/contents/HANDOFF.md?ref=main", pat, github=True).get("sha")))
    if not token:
        report["checks"]["directus_auth"] = "missing_directus_token"
    elif url != EXPECTED_URL:
        report["checks"]["directus_auth"] = "unexpected_directus_url"
    else:
        check(report, "directus_auth", lambda: bool(request(
            url + "/users/me?fields=id", token).get("data", {}).get("id")))
        if report["checks"]["directus_auth"] == "ok":
            check(report, "article_read", lambda: isinstance(request(
                url + "/items/article?fields=id&limit=1", token).get("data"), list))
    required = ["private_repo", "private_read", "directus_auth", "article_read"]
    if task["task"] == "read":
        required.append("read")
        if all(report["checks"].get(k) == "ok" for k in required[:-1]):
            check(report, "read", lambda: read_job(task, report, pat, token, url))
    if task["task"] in ("storage_preview", "storage_apply"):
        required.append("storage")
        if all(report["checks"].get(k) == "ok" for k in required[:-1]):
            def run_storage():
                from storage_job import job, StorageError
                try:
                    return job(task, report, pat, token, url, request)
                except StorageError as exc:
                    raise CheckFailed(str(exc)) from None
            check(report, "storage", run_storage)
    report["status"] = "ok" if all(report["checks"].get(k) == "ok" for k in required) else "failed"
    path = "automation/results/" + task["id"] + "-" + run + "-" + attempt + ".json"
    raw = (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode()
    if len(raw) > REPORT_LIMIT:
        report.pop("results", None)
        report["checks"]["read"] = "result_too_large_split_request"
        report["status"] = "failed"
        raw = (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode()
    result = request(GH + "/contents/" + path, pat, github=True, body={
        "message": "Record migration job result",
        "content": base64.b64encode(raw).decode(), "branch": "main"})
    sha = result.get("content", {}).get("sha")
    actual = request(GH + "/contents/" + path + "?ref=main", pat, github=True)
    if not sha or actual.get("sha") != sha or base64.b64decode(actual.get("content", "")) != raw:
        raise CheckFailed("private_report_verification_failed")
    print("Private report written and verified.")
    print("Migration job: " + report["status"])
    return 0 if report["status"] == "ok" else 1

if __name__ == "__main__":
    try:
        sys.exit(main())
    except CheckFailed as exc:
        print("Runner stopped: " + str(exc))
        sys.exit(1)
    except Exception:
        print("Runner stopped: unexpected_error")
        sys.exit(1)
