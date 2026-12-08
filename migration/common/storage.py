"""Guarded JPEG -> WebP replacements from a pinned private backup.

Preview is read-only in Directus. Apply requires the exact successful preview
and an unchanged live snapshot, and writes a durable private intent before
each PATCH. Existing HTML and relationships are not edited.
"""
import base64
import collections
import hashlib
import html
import io
import json
import re
import time
import uuid
from html.parser import HTMLParser
from urllib.parse import parse_qsl, quote, unquote, urlsplit

import requests
from PIL import Image

ROOT = "ksors/storage-cleanup/"
GH = "https://api.github.com/repos/Antiokh/ksors-data"
UUID = re.compile(r"(?i)(?<![0-9a-f])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9a-f])")
HEX40 = re.compile(r"[0-9a-f]{40}")
HEX64 = re.compile(r"[0-9a-f]{64}")
FIELDS = "id,filename_disk,filename_download,title,type,filesize,width,height,folder,storage,modified_on,focal_point_x,focal_point_y"
ATTR = re.compile(r"""(?P<key>[\w:-]+)\s*=\s*(?P<q>["'])(?P<value>.*?)(?P=q)""", re.S)
LEGACY = ("/uploads/legacy/uploads/", "/uploads/legacy/wp-content/uploads/", "/wp-content/uploads/")


class StorageError(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise StorageError(reason)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def blob_sha(b):
    return hashlib.sha1(b"blob " + str(len(b)).encode() + b"\0" + b).hexdigest()


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


class Client:
    def __init__(self, token=None, pace=0.12):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "ksors-storage-runner", "Accept-Encoding": "identity"})
        if token:
            self.session.headers["Authorization"] = "Bearer " + token
        self.pace = pace

    def get(self, url, *, params=None, headers=None, allowed=(200,), cap=16*1024*1024):
        for attempt in range(7):
            time.sleep(self.pace)
            try:
                with self.session.get(url, params=params, headers=headers, timeout=(20, 75),
                                      allow_redirects=False, stream=True) as r:
                    status = r.status_code
                    if status == 429 and attempt < 6:
                        try:
                            delay = max(1, float(r.headers.get("Retry-After", 2**attempt)))
                        except ValueError:
                            delay = 2**attempt
                        require(delay <= 90, "rate_limit_long_cooldown")
                        time.sleep(delay)
                        continue
                    require(status in allowed, "get_http_" + str(status))
                    if status != 200:
                        return status, "", b""
                    data = bytearray()
                    for block in r.iter_content(65536):
                        data.extend(block)
                        require(len(data) <= cap, "response_too_large")
                    return status, r.headers.get("Content-Type", "").split(";")[0].lower(), bytes(data)
            except requests.RequestException:
                raise StorageError("get_transport_error") from None
        raise StorageError("rate_limit_exhausted")

    def json(self, url, params=None):
        try:
            return json.loads(self.get(url, params=params)[2])
        except (ValueError, UnicodeError):
            raise StorageError("invalid_json") from None


class Directus:
    def __init__(self, base, token):
        require(base == "https://sunarodnici.rs/data", "unexpected_directus_url")
        self.base = base
        self.auth = Client(token)
        self.public = Client()

    def get(self, path, params=None):
        result = self.auth.json(self.base + path, params)
        require(isinstance(result, dict) and "data" in result, "missing_directus_data")
        return result["data"]

    def many(self, path, fields, pk="id"):
        out, seen = [], set()
        while True:
            rows = self.get(path, {"fields": fields, "sort": pk, "limit": 100, "offset": len(out)})
            require(isinstance(rows, list), "expected_list")
            if not rows:
                return out
            for row in rows:
                key = row.get(pk)
                require(key is not None and key not in seen, "pagination_drift")
                seen.add(key)
                out.append(row)
            require(len(out) <= 20000, "collection_limit")

    def file(self, uid):
        return self.get("/files/" + uid, {"fields": FIELDS})

    def asset(self, uid, public=False, suffix="", query=()):
        client = self.public if public else self.auth
        return client.get(self.base + "/assets/" + uid + suffix,
                          params=[*query, ("v", uuid.uuid4().hex)],
                          headers={"Cache-Control": "no-cache"},
                          allowed=(200, 403, 404) if public else (200,))

    def replace(self, uid, name, data, old):
        # No automatic retry of PATCH. A timeout is an uncertain outcome.
        try:
            r = self.auth.session.patch(
                self.base + "/files/" + uid,
                data={"storage": old["storage"], "filename_download": name, "title": old["title"]},
                files={"file": (name, data, "image/webp")},
                timeout=(60, 180), allow_redirects=False,
            )
            require(200 <= r.status_code < 300, "patch_http_" + str(r.status_code))
        except requests.RequestException:
            raise StorageError("patch_transport_uncertain") from None


def private_bytes(client, commit, path, cap=16*1024*1024):
    require(isinstance(commit, str) and HEX40.fullmatch(commit), "invalid_data_commit")
    require(isinstance(path, str) and not path.startswith("/") and
            all(p not in ("", ".", "..") for p in path.split("/")), "invalid_private_path")
    return client.get(GH + "/contents/" + quote(path, safe="/"),
                      params={"ref": commit},
                      headers={"Accept": "application/vnd.github.raw+json"}, cap=cap)[2]


def persist(request, pat, path, obj):
    raw = encode(obj)
    result = request(GH + "/contents/" + path, pat, github=True, body={
        "message": "Record guarded storage operation",
        "content": base64.b64encode(raw).decode(), "branch": "main",
    })
    actual = request(GH + "/contents/" + path + "?ref=main", pat, github=True)
    require(result.get("content", {}).get("sha") == blob_sha(raw)
            and actual.get("sha") == blob_sha(raw)
            and base64.b64decode(actual.get("content", "")) == raw, "journal_readback_failed")


def walk(v, path=""):
    if isinstance(v, dict):
        for k, x in v.items():
            yield from walk(x, f"{path}.{k}" if path else str(k))
    elif isinstance(v, list):
        for i, x in enumerate(v):
            yield from walk(x, f"{path}[{i}]")
    elif isinstance(v, str):
        yield path, v


def local_url(value):
    try:
        u = urlsplit(html.unescape(value))
    except ValueError:
        return None
    if u.netloc:
        if u.scheme != "https" or u.netloc.lower() != "sunarodnici.rs":
            return None
    elif u.scheme:
        return None
    if u.fragment:
        return None
    return u


def asset_url(value, ids):
    u = local_url(value)
    if not u:
        return None
    m = re.fullmatch(r"/data/assets/([0-9a-f-]{36})(\.jpg)?", u.path, re.I)
    if not m or m[1].lower() not in ids:
        return None
    try:
        q = parse_qsl(u.query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return None
    if len({k for k, _ in q}) != len(q):
        return None
    if any(k not in ("width", "height") or not re.fullmatch(r"[0-9]{1,4}", v)
           or not 1 <= int(v) <= 4096 for k, v in q):
        return None
    return m[1].lower(), (m[2] or "").lower(), q


def matches(value, ids, names):
    s = unquote(html.unescape(value))
    hits = {x.lower() for x in UUID.findall(s)} & ids
    for name in re.findall(r"""[^\s<>"'?#/\\,;()]+""", s):
        hits.update(names.get(name.casefold(), ()))
    return hits


class Images(HTMLParser):
    def __init__(self, body, ids, names):
        super().__init__(convert_charrefs=False)
        self.body, self.ids, self.names = body, ids, names
        self.starts = [0] + [m.end() for m in re.finditer("\n", body)]
        self.spans, self.urls = [], collections.defaultdict(list)
        self.feed(body)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag != "img":
            return
        raw = self.get_starttag_text()
        line, col = self.getpos()
        start = self.starts[line-1] + col
        require(self.body[start:start+len(raw)] == raw, "html_position_mismatch")
        # A tag with duplicate src or a hard-coded type is not considered safe.
        if sum(k == "src" for k, _ in attrs) != 1 or any(k == "type" for k, _ in attrs):
            return
        for m in ATTR.finditer(raw):
            if m["key"].lower() != "src":
                continue
            value = m["value"]
            direct = asset_url(value, self.ids)
            if direct:
                uid, suffix, query = direct
                self.urls[uid].append({"suffix": suffix, "query": [list(x) for x in query]})
            else:
                u = local_url(value)
                if not u or not unquote(u.path).startswith(LEGACY):
                    continue
                name = unquote(u.path).rsplit("/", 1)[-1].casefold()
                # These are separate legacy paths. Never infer their identity from basename.
                if name not in self.names or set(x.lower() for x in UUID.findall(value)) & self.ids:
                    continue
            self.spans.append((start + m.start("value"), start + m.end("value")))

    handle_startendtag = handle_starttag

    def remaining(self):
        s = self.body
        for a, b in sorted(self.spans, reverse=True):
            s = s[:a] + " " + s[b:]
        return s


def inventory(api, selected):
    ids = {r["file"]["id"] for r in selected}
    names = collections.defaultdict(set)
    for r in selected:
        for k in ("filename_disk", "filename_download"):
            if r["file"].get(k):
                names[r["file"][k].casefold()].add(r["file"]["id"])
    schema = api.get("/schema/snapshot")
    require(isinstance(schema, dict) and isinstance(schema.get("collections"), list), "schema_unavailable")
    file_relations = {(r["collection"], r["field"]) for r in schema.get("relations", []) + schema.get("systemRelations", [])
                      if r.get("related_collection") == "directus_files"}
    file_relations.add(("directus_users", "avatar"))
    files = api.many("/files", FIELDS)
    byid = {r["id"]: r for r in files}
    refs, blockers = collections.defaultdict(list), collections.defaultdict(list)
    counts = {}

    def scan(rows, collection, pk="id"):
        if isinstance(rows, dict):
            rows = [rows]
        require(isinstance(rows, list), "invalid_scan_rows")
        counts[collection] = len(rows)
        for n, row in enumerate(rows):
            item = row.get(pk, n)
            for field, value in walk(row):
                found = matches(value, ids, names)
                if not found:
                    continue
                if collection == "directus_files_metadata":
                    found.discard(item)
                    if field == "title" and value.casefold() in names:
                        found -= names[value.casefold()] - {x.lower() for x in UUID.findall(value)}
                if not found:
                    continue
                info = {"collection": collection, "item": item, "field": field, "field_sha": sha(value.encode())}
                if collection == "article" and field == "text":
                    parser = Images(value, ids, names)
                    for uid, urls in parser.urls.items():
                        for u in urls:
                            refs[uid].append({**info, "kind": "image_src", "status": row.get("status"), **u})
                    for uid in matches(parser.remaining(), ids, names):
                        blockers[uid].append({**info, "reason": "unclassified_html_reference"})
                    continue
                for uid in found:
                    if value.lower() == uid and (collection, field) in file_relations:
                        refs[uid].append({**info, "kind": "relation"})
                    else:
                        blockers[uid].append({**info, "reason": "unclassified_reference"})

    for c in schema["collections"]:
        col = c["collection"]
        if col.startswith("directus_") or c.get("schema") is None:
            continue
        fields = [f for f in schema["fields"] if f["collection"] == col and f.get("schema") is not None]
        pk = [f["field"] for f in fields if f["schema"].get("is_primary_key")]
        require(len(pk) == 1, "unknown_primary_key")
        fieldlist = ",".join(f["field"] for f in fields)
        rows = api.get("/items/" + col, {"fields": fieldlist}) if (c.get("meta") or {}).get("singleton") else api.many("/items/" + col, fieldlist, pk[0])
        scan(rows, col, pk[0])
    systems = [
        ("directus_settings", "/settings", "*", True), ("directus_users", "/users", "id,avatar", False),
        ("directus_flows", "/flows", "*", False), ("directus_operations", "/operations", "*", False),
        ("directus_dashboards", "/dashboards", "*", False), ("directus_panels", "/panels", "*", False),
        ("directus_presets", "/presets", "*", False), ("directus_shares", "/shares", "id,collection,item", False),
        ("directus_versions", "/versions", "*", False),
    ]
    for col, endpoint, fields, singleton in systems:
        scan(api.get(endpoint, {"fields": fields}) if singleton else api.many(endpoint, fields), col)
    scan(api.many("/files", "id,title,description,tags,metadata"), "directus_files_metadata")
    require(all(c in counts or c == "directus_files" for c, _ in file_relations), "unscanned_file_relation")
    def canonical(values):
        return sorted(values, key=lambda x: json.dumps(x, sort_keys=True))
    return byid, {k: canonical(v) for k, v in refs.items()}, {k: canonical(v) for k, v in blockers.items()}, counts


def picture(data, expected=None):
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            require(im.format in ("JPEG", "WEBP", "PNG") and not getattr(im, "is_animated", False), "invalid_image_format")
            if expected:
                require(im.format == "WEBP" and list(im.size) == expected, "optimized_image_mismatch")
            return (list(im.size), sha(im.convert("RGBA").tobytes()))
    except StorageError:
        raise
    except Exception:
        raise StorageError("image_decode_failed") from None


def raw_check(response, digest, size, mime, allow_private=False):
    status, typ, data = response
    if allow_private and status in (403, 404):
        return status
    require(status == 200 and typ == mime and len(data) == size and sha(data) == digest, "asset_hash_or_mime_mismatch")
    return status


def transformed(api, uid, ref, compare_suffix=False):
    public = ref.get("status") == "published"
    status, mime, data = api.asset(uid, public=public, suffix=ref["suffix"], query=ref["query"])
    require(status == 200 and mime in ("image/jpeg", "image/webp", "image/png"), "transformed_asset_unavailable")
    pixels = picture(data)
    if compare_suffix and ref["suffix"]:
        s, m, b = api.asset(uid, public=public, query=ref["query"])
        require(s == 200 and m in ("image/jpeg", "image/webp", "image/png") and picture(b) == pixels, "asset_suffix_not_equivalent")
    return True


def probe(api, r):
    uid = r["file"]["id"]
    current = api.file(uid)
    require(r["new_type"] == "image/webp" and current["type"] == "image/webp", "probe_not_webp")
    raw_check(api.asset(uid), r["sha256"], r["after_bytes"], "image/webp")
    raw_check(api.asset(uid, public=True), r["sha256"], r["after_bytes"], "image/webp")
    transformed(api, uid, {"status": "published", "suffix": ".jpg", "query": [["width", "1000"], ["height", "1000"]]}, compare_suffix=True)


def paths_for(r):
    uid = r["file"]["id"]
    h, nh = r["source_sha256"], r["sha256"]
    require(UUID.fullmatch(uid) and HEX64.fullmatch(h) and HEX64.fullmatch(nh), "invalid_plan_hash")
    before = r["original"].replace("\\", "/")
    after = r["optimized"].replace("\\", "/")
    require(before == "originals/" + uid + "-" + h + ".jpg" and after == "optimized/" + nh + ".webp", "unexpected_backup_path")
    return ROOT + before, ROOT + after


def name_for(r):
    prefix = "ksors-wp-" if r["file"]["filename_download"].startswith("ksors-wp-") else "ksors-opt-" + r["file"]["id"] + "-"
    return prefix + r["sha256"] + ".webp"


def recheck_refs(api, refs):
    for ref in refs:
        c, i, field = ref["collection"], ref["item"], ref["field"]
        require(re.fullmatch(r"[A-Za-z0-9_]+", field), "unsupported_reference_field")
        if c == "directus_users":
            path = "/users/" + str(i)
        elif c.startswith("directus_"):
            raise StorageError("unsupported_system_reference")
        elif c == "settings":
            path = "/items/settings"
        else:
            path = "/items/" + c + "/" + str(i)
        row = api.get(path, {"fields": field + (",status" if ref["kind"] == "image_src" else "")})
        value = row.get(field)
        require(isinstance(value, str) and sha(value.encode()) == ref["field_sha"], "reference_drift")
        if ref["kind"] == "image_src":
            require(row.get("status") == ref["status"], "article_status_drift")


def ready(api, gh, commit, r, current, refs, blockers, names, probe_ok):
    uid = r["file"]["id"]
    old = r["file"]
    require(r["state"] == "prepared" and old["type"] == "image/jpeg" and r["new_type"] == "image/webp", "unsupported_plan_row")
    require(current and all(current.get(k) == v for k, v in old.items()), "metadata_drift")
    require(current.get("focal_point_x") is None and current.get("focal_point_y") is None, "focal_point_present")
    require(refs and not blockers, "unverified_references")
    require(not any(x["kind"] == "image_src" and x["suffix"] for x in refs) or probe_ok, "suffix_probe_failed")
    new_name = name_for(r)
    require(not (names.get(new_name, set()) - {uid}), "target_name_exists")
    orig_path, opt_path = paths_for(r)
    before = private_bytes(gh, commit, orig_path)
    after = private_bytes(gh, commit, opt_path)
    require(len(before) == r["before_bytes"] and sha(before) == r["source_sha256"], "original_backup_mismatch")
    require(len(after) == r["after_bytes"] and sha(after) == r["sha256"] and len(after) < len(before), "optimized_backup_mismatch")
    picture(before)
    require(max(r["after_dimensions"]) <= 1000, "optimized_image_too_large")
    picture(after, r["after_dimensions"])
    raw_check(api.asset(uid), r["source_sha256"], len(before), old["type"])
    pub = raw_check(api.asset(uid, public=True), r["source_sha256"], len(before), old["type"], allow_private=True)
    for ref in refs:
        if ref["kind"] == "image_src":
            transformed(api, uid, ref, compare_suffix=True)
    recheck_refs(api, refs)
    record = {"id": uid, "state": "ready", "saved_bytes": len(before)-len(after),
              "before": current, "new_name": new_name, "source_sha256": r["source_sha256"],
              "sha256": r["sha256"], "original_path": orig_path, "optimized_path": opt_path,
              "after_bytes": len(after), "after_dimensions": r["after_dimensions"],
              "public_status": pub, "references": refs}
    return record, after


def job(task, report, pat, token, url, request):
    spec = request(GH + "/contents/automation/requests/" + task["id"] + ".json?ref=main", pat, github=True)
    require(spec.get("sha") == task["spec_sha"], "request_sha_mismatch")
    body = json.loads(base64.b64decode(spec["content"]))
    apply = task["task"] == "storage_apply"
    keys = {"plan_commit", "plan_path", "plan_blob", "ids", "probe_id"}
    require(isinstance(body, dict) and set(body) == keys | ({"preview_path", "preview_sha", "apply"} if apply else set()), "invalid_storage_spec")
    require(not apply or body["apply"] is True, "apply_not_approved")
    commit, plan_path = body["plan_commit"], body["plan_path"]
    require(isinstance(plan_path, str) and re.fullmatch(r"ksors/storage-cleanup/plan-[0-9]+T[0-9]+Z\.json", plan_path), "invalid_plan_path")
    ids = body["ids"]
    require(isinstance(ids, list) and 1 <= len(ids) <= 25 and all(isinstance(i, str) and UUID.fullmatch(i) for i in ids) and len(set(ids)) == len(ids), "invalid_selected_ids")
    gh = Client(pat, pace=0.04)
    raw = private_bytes(gh, commit, plan_path)
    require(blob_sha(raw) == body["plan_blob"], "plan_blob_mismatch")
    plan = json.loads(raw)
    byid = {r["file"]["id"]: r for r in plan}
    require(len(byid) == len(plan) and all(i in byid for i in ids) and body["probe_id"] in byid, "invalid_plan_ids")
    selected = [byid[i] for i in ids]
    report["spec_sha"] = task["spec_sha"]
    report["plan"] = {k: body[k] for k in ("plan_commit", "plan_path", "plan_blob", "probe_id")}
    previous = {}
    if apply:
        path = body["preview_path"]
        require(isinstance(path, str) and re.fullmatch(r"automation/results/[a-z0-9-]+-[0-9]+-[0-9]+\.json", path), "invalid_preview_path")
        obj = request(GH + "/contents/" + path + "?ref=main", pat, github=True)
        require(obj.get("sha") == body["preview_sha"], "preview_sha_mismatch")
        preview = json.loads(base64.b64decode(obj["content"]))
        require(preview.get("task") == "storage_preview" and preview.get("status") == "ok" and preview.get("directus_write") is False and preview.get("plan") == report["plan"], "preview_not_approved")
        previous = {r["id"]: r for r in preview["results"] if r["state"] == "ready"}
        require(all(i in previous for i in ids), "selection_not_previewed")
        report["preview_sha"] = body["preview_sha"]
    api = Directus(url, token)
    files, refs, blockers, counts = inventory(api, selected)
    report["collections_scanned"] = counts
    names = collections.defaultdict(set)
    for f in files.values():
        names[f["filename_download"]].add(f["id"])
    try:
        probe(api, byid[body["probe_id"]])
        probe_ok = True
    except StorageError as e:
        probe_ok = False
        report["suffix_probe_error"] = str(e)
    report["suffix_probe"] = probe_ok
    results, payloads = [], {}
    report["results"] = results
    for r in selected:
        uid = r["file"]["id"]
        try:
            rec, after = ready(api, gh, commit, r, files.get(uid), refs.get(uid, []),
                               blockers.get(uid, []), names, probe_ok)
            if apply:
                require(rec == previous[uid], "preview_drift")
            results.append(rec)
            if apply:
                payloads[uid] = after
        except StorageError as e:
            results.append({"id": uid, "state": "review", "reason": str(e),
                            "references": refs.get(uid, []), "blockers": blockers.get(uid, [])})
    report["counts"] = dict(collections.Counter(r["state"] for r in results))
    report["potential_savings_bytes"] = sum(r.get("saved_bytes", 0) for r in results if r["state"] == "ready")
    if not apply:
        return True
    require(all(r["state"] == "ready" for r in results), "apply_preflight_not_all_ready")
    for rec in results:
        uid = rec["id"]
        r = byid[uid]
        journal = "automation/journals/" + task["id"] + "/" + uid
        require(api.file(uid) == rec["before"], "metadata_drift_before_write")
        recheck_refs(api, rec["references"])
        raw_check(api.asset(uid), r["source_sha256"], r["before_bytes"], r["file"]["type"])
        pub = raw_check(api.asset(uid, public=True), r["source_sha256"], r["before_bytes"], r["file"]["type"], allow_private=True)
        require(pub == rec["public_status"], "public_access_drift")
        persist(request, pat, journal + "/intent.json", {"state": "write_intent", "plan": report["plan"], "preview_sha": body["preview_sha"], **rec})
        report["directus_write"] = True
        rec["state"] = "uncertain_or_failed"
        try:
            api.replace(uid, rec["new_name"], payloads[uid], r["file"])
            f = api.file(uid)
            require(f["id"] == uid and f["type"] == "image/webp" and int(f["filesize"]) == r["after_bytes"] and
                    f["filename_download"] == rec["new_name"] and f["filename_disk"].endswith(".webp") and
                    [f["width"], f["height"]] == r["after_dimensions"] and
                    all(f[k] == r["file"][k] for k in ("title", "folder", "storage")), "replacement_metadata_mismatch")
            raw_check(api.asset(uid), r["sha256"], r["after_bytes"], "image/webp")
            public_after = raw_check(api.asset(uid, public=True), r["sha256"], r["after_bytes"], "image/webp", allow_private=True)
            require(public_after == pub or {public_after, pub} <= {403, 404}, "public_access_regression")
            recheck_refs(api, rec["references"])
            for ref in rec["references"]:
                if ref["kind"] == "image_src":
                    transformed(api, uid, ref, compare_suffix=True)
            persist(request, pat, journal + "/verified.json", {"state": "verified", "id": uid, "after": f, "sha256": r["sha256"], "saved_bytes": rec["saved_bytes"]})
            rec["state"] = "verified"
            rec["after"] = f
        except Exception:
            # Intent is already durable. Never retry the uncertain mutation.
            report["counts"] = dict(collections.Counter(x["state"] for x in results))
            raise StorageError("replacement_uncertain_stop") from None
    report["counts"] = dict(collections.Counter(r["state"] for r in results))
    report["new_savings_bytes"] = sum(r["saved_bytes"] for r in results if r["state"] == "verified")
    return True
