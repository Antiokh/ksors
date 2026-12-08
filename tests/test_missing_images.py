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
    def test_registered_modes(self):
        steps=load_manifest()
        mod=load_stage(steps["0140"])
        pointer={"id":"0140-test","stage":"0140","mode":"preview","spec_sha":"a"*40}
        self.assertEqual(resolve(pointer,steps)[1],"preview")
        self.assertEqual(resolve(dict(pointer,mode="apply"),steps)[1],"apply")
        with self.assertRaises(MigrationError):
            resolve({"id":"0130-test","stage":"0130","mode":"apply","spec_sha":"a"*40},steps)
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

    def test_guarded_apply_requires_exact_preview_approval(self):
        from types import SimpleNamespace
        from migration.common.recovered_image_apply import apply_recovered
        mod=load_stage(load_manifest()["0140"])
        with self.assertRaises(MigrationError):
            apply_recovered(SimpleNamespace(mode="apply"),{}, {},mod.Links,mod.check_webp)
        ctx=SimpleNamespace(mode="apply",state={"stages":{"0140":{"status":"recovered_asset_verified","recovered_verification":{"path":"test","sha":"a"*40}}}})
        with self.assertRaises(MigrationError):
            apply_recovered(ctx,{"stage":"0140","mode":"apply","state_sha":"b"*40,"preview":{"path":"test","sha":"a"*40},"approval":{"operation":"wrong","preview_sha":"a"*40}}, {},mod.Links,mod.check_webp)

    def test_exact_src_guard(self):
        from migration.common.recovered_image_apply import checked_body
        from migration.common.storage import sha
        mod=load_stage(load_manifest()["0140"])
        url="/wp-content/uploads/a.jpg"
        body='<p>text</p><img alt="x" src="'+url+'">'
        article={"id":1,"alias":"1","status":"published","text":body}
        row={"article_id":1,"article_alias":"1","article_status":"published","path":"a.jpg","body_sha256":sha(body.encode()),"current_references":mod.Links(body).refs}
        self.assertEqual(checked_body(article,row,mod.Links),(body,url))
        with self.assertRaises(MigrationError):
            checked_body(dict(article,text=body+"changed"),row,mod.Links)
        duplicate=body+"<p>"+url+"</p>"
        with self.assertRaises(MigrationError):
            checked_body(dict(article,text=duplicate),dict(row,body_sha256=sha(duplicate.encode())),mod.Links)

    def test_uncertain_write_is_not_retried(self):
        import requests
        from migration.common.recovered_image_apply import single_request
        fn=Mock(side_effect=requests.Timeout)
        with self.assertRaises(MigrationError):
            single_request(fn,"upload")
        fn.assert_called_once()

    def test_reconcile_audit_field_only(self):
        from migration.common.reconcile_image_apply import compare_article
        from migration.common.storage import sha
        from migration.common.recovered_image_apply import stable_fields
        before={"id":1,"text":'<img src="/old.jpg">',"updated_at":"old","title":"Title","user_updated":"u1"}
        after=dict(before,text='<img src="/new.webp">',updated_at="new",user_updated="u2")
        patch={"old_url":"/old.jpg","new_url":"/new.webp","expected_text":after["text"],"before_body_sha256":sha(before["text"].encode()),"after_body_sha256":sha(after["text"].encode())}
        result=compare_article(before,after,patch)
        self.assertTrue(result["text_matches_intent"])
        self.assertEqual(result["unexpected_fields"],[])
        self.assertEqual(result["changed_fields"],["text","updated_at","user_updated"])
        self.assertEqual(stable_fields(before),stable_fields(after))
        drift=compare_article(before,dict(after,title="Changed"),patch)
        self.assertEqual(drift["unexpected_fields"],["title"])
        self.assertFalse(compare_article(before,before,patch)["text_matches_intent"])
        missing=dict(after)
        del missing["updated_at"]
        self.assertFalse(compare_article(before,missing,patch)["keys_equal"])
