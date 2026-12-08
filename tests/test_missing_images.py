import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock
from PIL import Image
from migration.pipeline import load_manifest,load_stage,resolve,verify_proof
from migration.common.runtime import MigrationError
from migration.tools.inventory_missing_images import relation,safe_rel,inspect

class ImageRecoveryTests(unittest.TestCase):
    def test_preview_only(self):
        steps=load_manifest()
        mod=load_stage(steps["0140"])
        pointer={"id":"0140-test","stage":"0140","mode":"preview","spec_sha":"a"*40}
        self.assertEqual(resolve(pointer,steps)[1],"preview")
        with self.assertRaises(MigrationError):
            resolve(dict(pointer,mode="apply"),steps)
        self.assertEqual(mod.legacy_path("https://sunarodnici.rs/wp-content/uploads/2024/a.jpg"),"2024/a.jpg")
        self.assertIsNone(mod.legacy_path("https://other.example/wp-content/uploads/2024/a.jpg"))
        self.assertIsNone(mod.legacy_path("/wp-content/uploads/../a.jpg"))
        self.assertEqual(len(mod.Links('<img srcset="/wp-content/uploads/a.jpg 1x, /wp-content/uploads/b.jpg 2x">').refs),2)
    def test_variants(self):
        self.assertEqual(relation("2024/Yak2-768x1024.jpg","2024/Yak2.jpg"),"size_or_extension_variant")
        self.assertIsNone(relation("2024/Yak2.jpg","2024/Yak3.jpg"))
        self.assertEqual(relation("2024/IMG_123-1-1.jpg","2024/IMG_123.jpg"),"copy_suffix_variant")
        self.assertFalse(safe_rel("../a.jpg"))
    def test_decode_and_corruption(self):
        b=io.BytesIO()
        Image.new("RGB",(10,20)).save(b,format="JPEG")
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"test.zip"
            with zipfile.ZipFile(p,"w") as z:
                z.writestr("valid.jpg",b.getvalue())
                z.writestr("bad.jpg",b"not an image")
            with zipfile.ZipFile(p) as z:
                self.assertEqual(inspect(z,z.getinfo("valid.jpg"))["height"],20)
                self.assertEqual(inspect(z,z.getinfo("bad.jpg"))["state"],"unreadable")
    def test_bad_document_proof(self):
        private=Mock()
        private.read.return_value=({"stage":"0130","status":"ok","results":[]},"a"*40)
        with self.assertRaises(MigrationError):
            verify_proof(private,{"path":"migration/runs/0130/0130-preview-test/123-1/report.json","sha":"a"*40,"kind":"numbered_document_originals_review","expected_count":7})

    def test_recovered_webp_profile(self):
        mod=load_stage(load_manifest()["0140"])
        stream=io.BytesIO()
        Image.new("RGB",(10,20)).save(stream,format="WEBP",quality=50)
        mod.check_webp(stream.getvalue(),10,20)
        with self.assertRaises(MigrationError):
            mod.check_webp(stream.getvalue(),20,10)

    def test_recovered_unpinned_spec_rejected(self):
        from types import SimpleNamespace
        mod=load_stage(load_manifest()["0140"])
        with self.assertRaises(MigrationError):
            mod.run(SimpleNamespace(mode="preview"),{"staging":{}},{})
