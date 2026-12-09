"""Verified historical shortcode migration, for summary-only editorial patches."""
import json
import re
from urllib.parse import unquote, urlsplit
from migration.common.runtime import require, HEX40, safe_path
from migration.common.storage import Client, private_bytes, blob_sha, asset_url, UUID

KIND = "verified_legacy_shortcode"
PLUGIN = r'Best_Wordpress_Gallery id="[0-9]+" gal_title="[^"\[\]\r\n]+"'
GALLERY = r'gallery(?: (?:columns="[0-9]+"|size="(?:thumbnail|medium|large|full)"|ids="[0-9]+(?:,[0-9]+)*"|orderby="rand"))+'
CAPTION = r'caption id="attachment_[0-9]+" align="align(?:none|left|right|center)" width="[0-9]+"'
SHORTCODE = re.compile(r'\[(?:' + PLUGIN + "|" + GALLERY + "|" + CAPTION + r'|/caption)\]')
HISTORY_PATHS = {
    "gallery_shortcode": r"ksors/reimport-prepared/restore-residual-[0-9]{8}T[0-9]+Z\.jsonl",
    "caption_shortcode": r"ksors/reimport-prepared/batch-media-[0-9]{8}T[0-9]+Z\.jsonl",
}

def groups(raw):
    pending, result = [], {}
    for line in raw.splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("state") == "asset_verified":
            pending.append(row)
        if row.get("article_id") is not None and row.get("state") != "write_intent":
            if row.get("state") == "verified":
                require(row["article_id"] not in result, "duplicate_shortcode_history")
                result[row["article_id"]] = (row, pending)
            pending = []
    return result

def load_history(ctx, plan):
    if not any(x.get("source_review") == KIND for x in plan["rows"]):
        return None
    pin = plan.get("shortcode_history", {})
    require(set(pin) == {"commit", "journals"} and HEX40.fullmatch(pin["commit"]), "invalid_shortcode_history")
    require(set(pin["journals"]) == set(HISTORY_PATHS), "invalid_shortcode_journal_scope")
    client = Client(ctx.private.token)
    out = {}
    for kind, item in pin["journals"].items():
        require(set(item) == {"path", "sha"} and HEX40.fullmatch(item["sha"]) and re.fullmatch(HISTORY_PATHS[kind], item["path"]), "invalid_shortcode_journal_pin")
        raw = private_bytes(client, pin["commit"], safe_path(item["path"]), cap=2*1024*1024)
        require(blob_sha(raw) == item["sha"], "shortcode_history_sha_mismatch")
        out[kind] = groups(raw)
    return out

def check(item, evidence, media, history, letters):
    kind = item.get("shortcode_kind")
    require(kind in HISTORY_PATHS and history is not None and item["id"] in history.get(kind, {}), "missing_shortcode_history")
    c = evidence["comparison"]
    source = c["source_visible"]
    tokens = SHORTCODE.findall(source)
    require(tokens and tokens == item.get("shortcode_tokens") and not SHORTCODE.search(c["current_visible"]), "shortcode_token_drift")
    require(letters(SHORTCODE.sub("", source)) == letters(c["current_visible"]), "shortcode_prose_drift")
    require(c["classification"] == "visible_text_difference_review", "shortcode_classification_drift")
    row, assets = history[kind][item["id"]]
    require(row["wp_id"] == item["wp_id"] and row["paths"] == len(assets), "shortcode_history_article_drift")
    byid = {a["id"]: a["path"] for a in assets}
    require(len(byid) == len(assets) and all(UUID.fullmatch(uid) for uid in byid), "shortcode_history_asset_drift")
    ids = []
    for m in media:
        ref = asset_url(m["url"], set(byid))
        require(m["tag"] == "img" and ref is not None, "shortcode_media_not_verified")
        ids.append(ref[0])
    require(bool(ids) and len(ids) == len(set(ids)), "shortcode_media_scope")
    paths = [byid[uid] for uid in ids]
    if kind == "gallery_shortcode":
        require(len(tokens) == 1 and row.get("remaining") == [] and not c["source_media"], "shortcode_gallery_history_drift")
        token = tokens[0]
        if re.fullmatch(r"\[" + PLUGIN + r"\]", token):
            require(len(assets) == 2*len(ids) and all("/thumb/" in p and p.replace("/thumb/", "/", 1) in byid.values() for p in paths), "shortcode_plugin_gallery_scope")
        else:
            require(re.fullmatch(r"\[" + GALLERY + r"\]", token) is not None, "shortcode_gallery_token")
            declared = re.findall(r'ids="([0-9,]+)"', token)
            require(len(declared) == 1 and len(set(declared[0].split(","))) == len(ids) == len(assets), "shortcode_gallery_count")
    else:
        require(len(tokens) == 2 and re.fullmatch(r"\[" + CAPTION + r"\]", tokens[0]) and tokens[1] == "[/caption]" and row.get("notes") == [], "shortcode_caption_history_drift")
        require(all(m["tag"] == "img" for m in c["source_media"]), "shortcode_caption_source_media")
        prefix = "/wp-content/uploads/"
        originals = []
        for m in c["source_media"]:
            u = urlsplit(m["url"])
            require(u.scheme == "https" and u.netloc == "sunarodnici.rs" and u.path.startswith(prefix), "shortcode_caption_source_url")
            originals.append(unquote(u.path[len(prefix):]))
        require(paths == originals and len(paths) == len(c["source_media"]) and [m["alt"] for m in media] == [m["alt"] for m in c["source_media"]], "shortcode_caption_media_drift")
    return ids
