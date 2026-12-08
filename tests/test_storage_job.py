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


class NumberedPipelineGuards(unittest.TestCase):
    def setUp(self):
        from migration.pipeline import load_manifest
        self.stages = load_manifest()
        self.pointer = {"id":"0100-verify-test","stage":"0100","mode":"verify","spec_sha":"a"*40}

    def test_resolve_concrete_stage(self):
        from migration.pipeline import resolve, load_stage
        step, mode = resolve(self.pointer, self.stages)
        self.assertEqual(mode, "verify")
        self.assertTrue(callable(load_stage(step).run))

    def test_old_apply_pointer_rejected(self):
        from migration.pipeline import resolve
        from migration.common.runtime import MigrationError
        with self.assertRaises(MigrationError):
            resolve({"id":"old","task":"storage_apply","spec_sha":"a"*40}, self.stages)

    def test_completed_stage_apply_and_unimplemented_stage_rejected(self):
        from migration.pipeline import resolve
        from migration.common.runtime import MigrationError
        for p in (dict(self.pointer, mode="apply"), dict(self.pointer, stage="0120", id="0120-test"), dict(self.pointer, id="../escape"), dict(self.pointer, spec_sha="bad")):
            with self.assertRaises(MigrationError):
                resolve(p, self.stages)

    def test_dependency_report_verified_not_just_status(self):
        from migration.pipeline import check_dependencies
        from migration.common.runtime import MigrationError
        from unittest.mock import Mock
        private = Mock()
        proof = {"path":"ksors/storage-cleanup/replace-batch-20261208T125045161330Z.json","sha":"a"*40,"kind":"legacy_storage_batch","expected_count":75}
        state = {"schema_version":1,"stages":{"0090":{"status":"verified","proof":proof}}}
        private.read.return_value = ({"apply":True,"counts":{"verified":74,"already_verified":1},"files":[{}]*75,"articles_modified":0,"file_records_deleted":0},"a"*40)
        self.assertEqual(check_dependencies(private,self.stages["0100"],state)[0]["status"],"verified")
        private.read.assert_called_once_with(proof["path"],proof["sha"])
        private.read.return_value = ({"apply":False}, "a"*40)
        with self.assertRaises(MigrationError):
            check_dependencies(private,self.stages["0100"],state)

    def test_private_path_and_readonly_guard(self):
        from migration.common.runtime import safe_path, MigrationError
        from migration.pipeline import load_stage
        for bad in ("../x","/x","a//b","a?ref=other"):
            with self.assertRaises(MigrationError):
                safe_path(bad)
        mod = load_stage(self.stages["0100"])
        api = mod.ReadOnlyDirectus("https://sunarodnici.rs/data","dummy")
        with self.assertRaises(StorageError):
            api.replace("x","x",b"x",{})

    def test_legacy_import_uses_same_storage_implementation(self):
        from migration.common import storage
        from automation import storage_job
        self.assertIs(storage_job.job,storage.job)


    def test_verify_item_detects_live_metadata_drift_and_uses_journals(self):
        from unittest.mock import Mock, patch
        from migration.pipeline import load_stage
        from migration.common.runtime import MigrationError
        mod = load_stage(self.stages["0100"])
        historical = {"task_id":"storage-apply-25-20261208","plan":{"plan_blob":"p"},"preview_sha":"s"}
        before = {"id":UID,"type":"image/jpeg"}
        after = {"id":UID,"type":"image/webp","filesize":"2"}
        row = {"id":UID,"before":before,"after":after,"references":[],"sha256":"a"*64,"source_sha256":"b"*64,"saved_bytes":3,"after_bytes":2,"new_name":"x.webp","public_status":200}
        intent = {**row,"state":"ready","plan":historical["plan"],"preview_sha":"s"}
        verified = {"state":"verified","id":UID,"after":after,"sha256":row["sha256"],"saved_bytes":3}
        private, api = Mock(), Mock()
        private.read.side_effect = [(intent,"i"),(verified,"v")]
        api.file.return_value = after
        with patch.object(mod,"raw_check",return_value=200), patch.object(mod,"recheck_refs"):
            self.assertEqual(mod.verify_item(private,api,historical,row)["state"],"verified")
        api.replace.assert_not_called()
        private.read.side_effect = [(intent,"i"),(verified,"v")]
        api.file.return_value = dict(after,filesize="3")
        with self.assertRaises(MigrationError):
            mod.verify_item(private,api,historical,row)
        api.replace.assert_not_called()

    def test_wrong_dependency_kind_rejected_before_network(self):
        from unittest.mock import Mock
        from migration.pipeline import check_dependencies
        from migration.common.runtime import MigrationError
        private = Mock()
        state = {"schema_version":1,"stages":{"0090":{"status":"verified","proof":{"kind":"legacy_storage_apply"}}}}
        with self.assertRaises(MigrationError):
            check_dependencies(private,self.stages["0100"],state)
        private.read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
