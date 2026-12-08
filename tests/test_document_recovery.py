import unittest
from migration.pipeline import load_manifest,load_stage,resolve,check_dependencies
from migration.common.runtime import MigrationError
from migration.tools.export_wp_document_inventory import Links,wp_path,tables,collect
from unittest.mock import Mock
import tempfile,zipfile
from pathlib import Path

class DocumentRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.steps=load_manifest()
        self.mod=load_stage(self.steps["0130"])
    def test_preview_only(self):
        p={"id":"0130-test","stage":"0130","spec_sha":"a"*40}
        self.assertEqual(resolve(p,self.steps)[1],"preview")
        with self.assertRaises(MigrationError):
            resolve(dict(p,mode="apply"),self.steps)
    def test_exact_asset_links(self):
        uid="05775c25-397a-41da-995c-2d98cd33b2c1"
        self.assertEqual(self.mod.AssetLinks('<a href="/data/assets/'+uid+'">x</a>').ids,{uid})
        self.assertFalse(self.mod.AssetLinks('<a href="https://other.test/data/assets/'+uid+'">x</a>'+uid).ids)
        self.assertEqual(self.mod.AssetLinks('<a href="https://sunarodnici.rs/data/assets/'+uid.upper()+'.pdf?download=1">x</a>').ids,{uid})
    def test_source_links(self):
        self.assertEqual(Links('<a href="http://sunarodnici.rs/wp-content/uploads/2020/11/a%20b.pdf">x</a>').paths,{"2020/11/a b.pdf"})
        self.assertIsNone(wp_path("https://other.test/wp-content/uploads/a.pdf"))
        self.assertIsNone(wp_path("/wp-content/uploads/../a.pdf"))
    def test_local_public_inventory(self):
        cols=",".join("`"+x+"`" for x in ["ID","post_type","post_status","post_password","post_content","post_title","post_name","post_date","post_parent","post_mime_type","guid"])
        sql="INSERT INTO `wp_posts` ("+cols+") VALUES ('1','page','publish','','<a href=\"/wp-content/uploads/2020/a.pdf\">x</a>','Public','public','2020-01-01','0','',''),('2','page','draft','','<a href=\"/wp-content/uploads/private.pdf\">x</a>','Private','private','2020-01-01','0','','');\n"
        with tempfile.TemporaryDirectory() as d:
            z=Path(d)/"fixture.zip"
            with zipfile.ZipFile(z,"w") as f:
                f.writestr("wp-content/uploads/2020/a.pdf",b"fixture")
                f.writestr("wp-content/uploads/private.pdf",b"private")
            result=collect(sql,z)
            self.assertEqual(result["published_pages"],1)
            self.assertEqual(len(result["documents"]),1)
            self.assertEqual(result["documents"][0]["archive_state"],"verified")
            self.assertEqual(result["unclassified_archive_member_count"],1)
            self.assertNotIn("private.pdf",str(result))
    def test_incomplete_dependency_rejected(self):
        p={"kind":"numbered_pdf_video_review","path":"migration/runs/0120/0120-preview-test/123-1/report.json","sha":"a"*40,"expected_count":14}
        private=Mock()
        private.read.return_value=({"stage":"0120","status":"ok","results":[]},"a"*40)
        with self.assertRaises(MigrationError):
            check_dependencies(private,self.steps["0130"],{"schema_version":1,"stages":{"0120":{"status":"review_completed","proof":p}}})

    def test_originals_preview_rejects_unpinned_request(self):
        from types import SimpleNamespace
        with self.assertRaises(MigrationError):
            self.mod.run(SimpleNamespace(mode="preview"),{"originals":[]},{})
