import unittest
import pymupdf
from migration.pipeline import load_manifest, load_stage, resolve, check_dependencies
from migration.common.runtime import MigrationError
from unittest.mock import Mock

class PdfVideoTests(unittest.TestCase):
    def setUp(self):
        self.steps=load_manifest()
        self.mod=load_stage(self.steps["0120"])

    def test_preview_only(self):
        p={"id":"0120-test","stage":"0120","spec_sha":"a"*40}
        self.assertEqual(resolve(p,self.steps)[1],"preview")
        with self.assertRaises(MigrationError):
            resolve(dict(p,mode="apply"),self.steps)

    def test_pdf_candidate_preserves_content(self):
        with pymupdf.open() as doc:
            page=doc.new_page()
            page.insert_text((72,72),"Test PDF")
            data=doc.tobytes()
        candidate,info=self.mod.optimize_pdf(data)
        self.assertTrue(all(info["checks"].values()))
        if candidate is not None:
            self.assertLess(len(candidate),len(data))

    def test_form_and_attachment_blocked(self):
        with pymupdf.open() as doc:
            doc.new_page()
            doc.embfile_add("x",b"data")
            self.assertEqual(self.mod.pdf_preflight(doc),"form_attachment_or_signature")

    def test_review_dependency_requires_report(self):
        private=Mock()
        proof={"kind":"numbered_storage_review","path":"migration/runs/0110/0110-preview-test/123-1/report.json","sha":"a"*40,"expected_count":51}
        state={"schema_version":1,"stages":{"0110":{"status":"review_completed","proof":proof}}}
        private.read.return_value=({"status":"ok","directus_write":False,"results":[]},"a"*40)
        with self.assertRaises(MigrationError):
            check_dependencies(private,self.steps["0120"],state)

    def test_sensitive_markers_diagnostic_preserves_guard(self):
        with pymupdf.open() as doc:
            doc.new_page()
            doc.xref_set_key(doc.pdf_catalog(),"OpenAction","[0 /Fit]")
            info={}
            self.assertEqual(self.mod.pdf_preflight(doc,info),"sensitive_pdf_structure")
            self.assertIn("OpenAction",info["sensitive_markers"])
            self.assertIn(doc.pdf_catalog(),info["sensitive_markers"]["OpenAction"]["xref_sample"])

    def test_actual_ffprobe_fixture(self):
        import os, shutil, subprocess, tempfile
        from pathlib import Path
        if os.environ.get("KSORS_MEDIA_INTEGRATION") != "1":
            self.skipTest("media integration runs in its dedicated CI job")
        self.assertTrue(shutil.which("ffprobe") and shutil.which("ffmpeg"), "media tools required for integration")
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"fixture.mp4"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=black:s=32x32:r=10:d=1","-c:v","mpeg4","-y",str(path)],check=True,timeout=30)
            result=self.mod.media_probe(path.read_bytes(),".mp4")
            self.assertAlmostEqual(result["duration"],1.0,places=1)
            self.assertTrue(any(x["codec_type"]=="video" for x in result["streams"]))
