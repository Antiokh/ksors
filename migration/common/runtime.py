"""Private GitHub evidence transport; no Directus mutations."""
import base64
import hashlib
import json
import re
import urllib.error
import urllib.request

REPO = "Antiokh/ksors-data"
GH = "https://api.github.com/repos/" + REPO
EXPECTED_URL = "https://sunarodnici.rs/data"
HEX40 = re.compile(r"[0-9a-f]{40}")
# Bounded large stage-0160 journals stay readable as ordinary JSON.
EDITORIAL_JOURNAL_MAX = 2 * 1024 * 1024

def editorial_journal(path):
    return bool(re.fullmatch(r"migration/runs/0160/[^/]+/[^/]+/journals/[^/]+\.json", path))

class MigrationError(Exception):
    pass

def require(ok, code):
    if not ok:
        raise MigrationError(code)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

OPENER = urllib.request.build_opener(NoRedirect)

def request(url, token, *, github=False, body=None, method=None):
    headers = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json" if github else "application/json", "User-Agent": "ksors-numbered-runner"}
    if github:
        headers["X-GitHub-Api-Version"] = "2022-11-28"
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, headers=headers, data=None if body is None else json.dumps(body).encode(), method=method or ("GET" if body is None else "PUT"))
    try:
        with OPENER.open(req, timeout=45) as res:
            raw = res.read(4 * 1024 * 1024 + 1)
            require(len(raw) <= 4 * 1024 * 1024, "response_too_large")
            return json.loads(raw)
    except MigrationError:
        raise
    except urllib.error.HTTPError as exc:
        raise MigrationError("http_" + str(exc.code)) from None
    except Exception:
        raise MigrationError("transport_or_response_error") from None

def blob_sha(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()

def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()

def safe_path(path):
    require(isinstance(path, str) and len(path) <= 300 and re.fullmatch(r"[A-Za-z0-9_.\-/]+", path) and all(p not in ("", ".", "..") for p in path.split("/")), "invalid_private_path")
    return path

class Private:
    def __init__(self, token):
        self.token = token

    def check(self):
        meta = request(GH, self.token, github=True)
        require(meta.get("private") is True and meta.get("full_name") == REPO and meta.get("default_branch") == "main", "unexpected_data_repository")

    def read(self, path, expected_sha=None):
        if expected_sha is not None:
            require(isinstance(expected_sha, str) and HEX40.fullmatch(expected_sha), "invalid_expected_sha")
        obj = request(GH + "/contents/" + safe_path(path) + "?ref=main", self.token, github=True)
        try:
            if obj.get("encoding") == "none" and obj.get("content") == "":
                require(editorial_journal(path) and 1024*1024 < obj.get("size", 0) <= EDITORIAL_JOURNAL_MAX and HEX40.fullmatch(obj.get("sha", "")) and (expected_sha is None or expected_sha == obj["sha"]), "large_evidence_scope")
                blob = request(GH + "/git/blobs/" + obj["sha"], self.token, github=True)
                require(blob.get("sha") == obj["sha"] and blob.get("encoding") == "base64" and blob.get("size") == obj["size"], "large_evidence_metadata_mismatch")
                raw = base64.b64decode(blob["content"])
                require(len(raw) == obj["size"], "large_evidence_size_mismatch")
            else:
                raw = base64.b64decode(obj["content"])
            sha = blob_sha(raw)
            require(obj.get("sha") == sha and (expected_sha is None or sha == expected_sha), "private_blob_sha_mismatch")
            return json.loads(raw), sha
        except MigrationError:
            raise
        except Exception:
            raise MigrationError("invalid_private_json") from None

    def write(self, path, obj):
        raw = encode(obj)
        require(len(raw) <= 700000, "private_report_too_large")
        result = request(GH + "/contents/" + safe_path(path), self.token, github=True, body={"message": "Record numbered migration run", "content": base64.b64encode(raw).decode(), "branch": "main"})
        digest = blob_sha(raw)
        require(result.get("content", {}).get("sha") == digest, "private_write_sha_mismatch")
        actual, sha = self.read(path, digest)
        require(sha == digest and actual == obj, "private_readback_failed")
        return sha
