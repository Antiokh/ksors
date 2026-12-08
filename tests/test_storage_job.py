"""Offline tests of storage safeguards; no network calls."""
import unittest
from automation.storage_job import Images, asset_url, matches, paths_for, blob_sha, StorageError

UID = "05775c25-397a-41da-995c-2d98cd33b2c1"
IDS = {UID}
NAMES = {"mycollages.jpg": {UID}, UID + ".jpg": {UID}}


class StorageGuards(unittest.TestCase):
    def test_exact_asset_url(self):
        self.assertEqual(asset_url("https://sunarodnici.rs/data/assets/" + UID +
                         ".jpg?width=1000&amp;height=1000", IDS),
                         (UID, ".jpg", [("width", "1000"), ("height", "1000")]))
        self.assertIsNone(asset_url("https://other.example/data/assets/" + UID, IDS))
        self.assertIsNone(asset_url("/data/assets/" + UID + ".jpg?download=1", IDS))
        self.assertIsNone(asset_url("/data/assets/" + UID + "?width=0", IDS))
        self.assertIsNone(asset_url("/data/assets/" + UID + "?width=100&width=200", IDS))

    def test_legacy_is_not_uuid_relation(self):
        p = Images('<img src="/uploads/legacy/uploads/2025/08/MyCollages.jpg">', IDS, NAMES)
        self.assertFalse(p.urls)
        self.assertFalse(matches(p.remaining(), IDS, NAMES))

    def test_html_reference_and_unknown_attributes(self):
        p = Images('<img src="/data/assets/' + UID +
                   '.jpg?width=1000" data-src="/data/assets/' + UID + '">', IDS, NAMES)
        self.assertEqual(len(p.urls[UID]), 1)
        self.assertEqual(matches(p.remaining(), IDS, NAMES), IDS)
        p = Images('<a href="/data/assets/' + UID + '">file</a>', IDS, NAMES)
        self.assertFalse(p.urls)
        self.assertEqual(matches(p.remaining(), IDS, NAMES), IDS)

    def test_duplicate_src_is_not_safe(self):
        p = Images('<img src="/data/assets/' + UID + '" src="/other">', IDS, NAMES)
        self.assertFalse(p.urls)
        self.assertEqual(matches(p.remaining(), IDS, NAMES), IDS)

    def test_windows_backup_paths(self):
        h, n = "a"*64, "b"*64
        row = {"file": {"id": UID}, "source_sha256": h, "sha256": n,
               "original": "originals\\" + UID + "-" + h + ".jpg",
               "optimized": "optimized\\" + n + ".webp"}
        self.assertEqual(paths_for(row)[1], "ksors/storage-cleanup/optimized/" + n + ".webp")
        row["optimized"] = "../" + n + ".webp"
        with self.assertRaises(StorageError):
            paths_for(row)

    def test_blob_sha(self):
        self.assertEqual(blob_sha(b""), "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391")


if __name__ == "__main__":
    unittest.main()
