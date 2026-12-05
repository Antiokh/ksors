"""Read-only Directus export and WordPress recovery planner."""
import argparse
import csv
import datetime as dt
import html
import json
import os
import re
import unicodedata
import uuid
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import requests

SITE = "sunarodnici.rs"
COLLECTIONS = (
    "article", "article_category", "article_article_category", "article_files",
    "document", "document_type", "history", "location", "organization",
    "page", "page_content", "partner", "person", "settings",
)
RU = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
    "a b v g d e yo zh z i y k l m n o p r s t u f kh ts ch sh shch ~ y ~ e yu ya".split()))
RU.update({"ђ": "dj", "љ": "lj", "њ": "nj", "ћ": "c", "џ": "dz", "đ": "dj"})


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def new_dir(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=False)
    return path


def slugify(value):
    value = html.unescape(value or "").lower()
    value = "".join(RU.get(c, c) for c in value).replace("~", "")
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", value).strip("-")[:180].rstrip("-")


def key(title, date):
    title = unicodedata.normalize("NFKC", html.unescape(title or "")).casefold()
    return (" ".join(title.split()), str(date or "")[:10])


def old_path(url):
    p = urlsplit(url)
    if p.hostname not in {SITE, "www." + SITE} or p.query:
        return None
    return quote(unquote(p.path or "/"), safe="/-._~")


class Directus:
    def __init__(self):
        self.base = os.environ["DIRECTUS_URL"].rstrip("/")
        p = urlsplit(self.base)
        if p.scheme != "https" or not p.hostname or p.username or p.password or p.query or p.fragment:
            raise ValueError("DIRECTUS_URL must be an HTTPS API base URL")
        if self.base.endswith("/admin"):
            raise ValueError("Remove /admin from DIRECTUS_URL")
        self.session = requests.Session()
        self.session.headers["Authorization"] = "Bearer " + os.environ["DIRECTUS_TOKEN"]

    def get(self, path, **kwargs):
        with self.session.get(self.base + path, timeout=(10, 90),
                              allow_redirects=False, **kwargs) as response:
            if response.status_code != 200:
                raise RuntimeError(f"GET {path}: HTTP {response.status_code}")
            return response.json()["data"]

    def rows(self, path, primary="id", fields="*"):
        offset, seen = 0, set()
        while True:
            batch = self.get(path, params={"fields": fields, "sort": primary,
                                          "limit": 100, "offset": offset})
            if not isinstance(batch, list):
                raise ValueError(f"Expected list: {path}")
            if not batch:
                break
            for item in batch:
                ident = item[primary]
                if ident in seen:
                    raise RuntimeError(f"Duplicate key during pagination: {path}")
                seen.add(ident)
                yield item
            offset += len(batch)

    def asset(self, ident, target):
        ident = str(uuid.UUID(ident))
        temp = target.with_suffix(".part")
        with self.session.get(self.base + "/assets/" + ident, stream=True,
                              timeout=(10, 90), allow_redirects=False) as response:
            if response.status_code != 200:
                raise RuntimeError(f"Asset {ident}: HTTP {response.status_code}")
            with temp.open("wb") as f:
                for chunk in response.iter_content(1024 * 128):
                    f.write(chunk)
        temp.replace(target)


def export(args):
    api = Directus()
    snapshot = read_json(args.schema) if args.schema else api.get("/schema/snapshot")
    snapshot = snapshot.get("data", snapshot)
    names = {c["collection"]: c for c in snapshot["collections"]}
    out = new_dir(args.out)
    write_json(out / "schema.json", snapshot)
    manifest = {"complete": False, "started_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                "counts": {}, "errors": {}}
    write_json(out / "manifest.json", manifest)
    for name in COLLECTIONS:
        if name not in names:
            manifest["errors"][name] = "Collection absent from schema"
            continue
        try:
            path = "/items/" + name
            singleton = (names[name].get("meta") or {}).get("singleton")
            rows = api.get(path) if singleton else list(api.rows(path))
            write_json(out / (name + ".json"), rows)
            manifest["counts"][name] = int(rows is not None) if singleton else len(rows)
            print(name, manifest["counts"][name], flush=True)
        except Exception as e:
            manifest["errors"][name] = str(e)
    try:
        files = list(api.rows("/files"))
        write_json(out / "directus_files.json", files)
        manifest["counts"]["directus_files"] = len(files)
        if args.media:
            media = out / "media"
            media.mkdir()
            for item in files:
                try:
                    ident = str(uuid.UUID(item["id"]))
                    api.asset(ident, media / ident)
                except Exception as e:
                    manifest["errors"]["asset:" + str(item.get("id"))] = str(e)
    except Exception as e:
        manifest["errors"]["directus_files"] = str(e)
    manifest["complete"] = not manifest["errors"]
    manifest["finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    write_json(out / "manifest.json", manifest)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0 if manifest["complete"] else 1


def wordpress_posts(path):
    root = ET.parse(path).getroot()
    for item in root.findall("./channel/item"):
        def wp(name):
            for child in item:
                if child.tag.startswith("{http://wordpress.org/export/") and child.tag.endswith("}" + name):
                    return child.text or ""
            return ""
        if wp("post_type") != "post" or wp("status") != "publish":
            continue
        yield {
            "legacy_id": wp("post_id"), "legacy_url": item.findtext("link", ""),
            "title": item.findtext("title", ""), "date": wp("post_date"),
            "slug": wp("post_name"),
            "text": item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded", ""),
            "excerpt": item.findtext("{http://wordpress.org/export/1.2/excerpt/}encoded", ""),
            "categories": [c.text for c in item.findall("category") if c.get("domain") == "category"],
        }


def plan(args):
    source = Path(args.snapshot)
    manifest = read_json(source / "manifest.json")
    if not manifest.get("complete") and not args.allow_partial:
        raise RuntimeError("Incomplete export; inspect manifest or explicitly pass --allow-partial")
    current = read_json(source / "article.json")
    old = list(wordpress_posts(args.wxr))
    if not old:
        raise ValueError("No published WordPress posts found in WXR")
    by_key = defaultdict(list)
    for article in current:
        by_key[key(article.get("title"), article.get("date"))].append(article)
    old_counts = Counter(key(p["title"], p["date"]) for p in old)
    aliases = Counter(str(a["alias"]) for a in current if a.get("alias"))
    used = set(aliases)
    result, redirects, missing = [], [], []
    for post in old:
        k = key(post["title"], post["date"])
        candidates = by_key[k] if all(k) else []
        row = {"legacy_id": post["legacy_id"], "legacy_url": post["legacy_url"],
               "title": post["title"], "date": post["date"], "candidate_ids": [a["id"] for a in candidates]}
        if not all(k) or old_counts[k] != 1 or len(candidates) > 1:
            row["status"] = "review_ambiguous"
        elif not candidates:
            row["status"] = "review_missing"
            missing.append(post)
        else:
            article = candidates[0]
            alias = str(article.get("alias") or "")
            row.update(article_id=article["id"], current_alias=alias)
            if article.get("status") != "published" or (alias and aliases[alias] != 1):
                row["status"] = "review_current_state"
            else:
                preferred = post["slug"] if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", post["slug"]) and not post["slug"].isdigit() else slugify(post["title"])
                preferred = preferred or f"article-{article['id']}"
                proposed = alias if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", alias) and not alias.isdigit() else preferred[:180]
                if proposed != alias:
                    base, i = proposed, 1
                    while proposed in used:
                        proposed = f"{base}-{article['id']}-{i}"
                        i += 1
                    used.add(proposed)
                row.update(status="review_match", proposed_alias=proposed)
                target = "/news/" + quote(proposed, safe="-")
                for origin in {old_path(post["legacy_url"]), "/news/" + quote(alias, safe="-") if alias else None}:
                    if origin and origin != target:
                        redirects.append({"source_path": origin, "target_path": target, "status_code": 301,
                                          "article_id": article["id"], "review_required": True})
        result.append(row)
    origins = Counter(r["source_path"] for r in redirects)
    for r in redirects:
        r["source_conflict"] = origins[r["source_path"]] > 1
    out = new_dir(args.out)
    write_json(out / "matches.json", result)
    write_json(out / "missing-review.json", missing)
    with (out / "redirects-proposed.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["source_path", "target_path", "status_code", "article_id", "review_required", "source_conflict"])
        writer.writeheader()
        writer.writerows(sorted(redirects, key=lambda r: r["source_path"]))
    print(dict(Counter(r["status"] for r in result)))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("export")
    p.add_argument("--out", default="data/current")
    p.add_argument("--schema")
    p.add_argument("--media", action="store_true")
    p.set_defaults(func=export)
    p = sub.add_parser("plan")
    p.add_argument("--wxr", required=True)
    p.add_argument("--snapshot", default="data/current")
    p.add_argument("--out", default="data/plan")
    p.add_argument("--allow-partial", action="store_true")
    p.set_defaults(func=plan)
    p = sub.add_parser("audit")
    p.add_argument("--out", default="data/audit")
    p.add_argument("--users", action="store_true")
    import audit
    p.set_defaults(func=audit.run)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
