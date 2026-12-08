"""Phase 1: read-only connectivity test; reports are private."""
import base64
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.request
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

def main():
    if os.getenv("GITHUB_REPOSITORY") != "Antiokh/ksors" or os.getenv("GITHUB_REF") != "refs/heads/main":
        raise CheckFailed("untrusted_context")
    task = json.loads(Path("automation/request.json").read_text(encoding="utf-8"))
    if set(task) != {"id", "task"} or task["task"] != "smoke" or not isinstance(task["id"], str) or not re.fullmatch(r"[a-z0-9-]{1,64}", task["id"]):
        raise CheckFailed("unsupported_request")
    run = os.environ["GITHUB_RUN_ID"]
    attempt = os.environ["GITHUB_RUN_ATTEMPT"]
    if not run.isdigit() or not attempt.isdigit():
        raise CheckFailed("invalid_run")
    pat = os.getenv("DATA_ACCESS", "")
    token = os.getenv("DIRECTUS_TOKEN", "")
    url = os.getenv("DIRECTUS_URL", "").rstrip("/")
    report = {
        "task_id": task["id"], "task": "smoke",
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
    report["status"] = "ok" if all(report["checks"].get(k) == "ok" for k in (
        "private_repo", "private_read", "directus_auth", "article_read")) else "failed"
    path = "automation/results/" + task["id"] + "-" + run + "-" + attempt + ".json"
    raw = (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode()
    result = request(GH + "/contents/" + path, pat, github=True, body={
        "message": "Record migration connectivity test",
        "content": base64.b64encode(raw).decode(), "branch": "main"})
    sha = result.get("content", {}).get("sha")
    actual = request(GH + "/contents/" + path + "?ref=main", pat, github=True)
    if not sha or actual.get("sha") != sha or base64.b64decode(actual.get("content", "")) != raw:
        raise CheckFailed("private_report_verification_failed")
    print("Private report written and verified.")
    print("Connectivity smoke test: " + report["status"])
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
