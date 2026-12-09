import unittest
from migration.common.final_article import clean_title, make_patch
from migration.common.runtime import MigrationError
from migration.common.storage import sha

class FinalArticleTests(unittest.TestCase):
    def test_title(self):
        self.assertEqual(clean_title("<strong>ZAKON</strong><strong>O STRANCIMA</strong>"),"ZAKON O STRANCIMA")
        self.assertEqual(clean_title("A<br>B"),"A B")
        with self.assertRaises(MigrationError): clean_title("<script>A</script>")
    def test_title_patch_and_drift(self):
        live={"id":583,"status":"published","title":"<strong>A</strong>","text":"<p>body</p>"}
        expected={"status":"published","title":live["title"],"body_sha256":sha(live["text"].encode())}
        item={"id":583,"wp_id":1,"expected":expected,"patch":{"title":"A"}}
        evidence={"id":583,"wp_id":1,"status":"published","current_title":live["title"],"inventory":expected}
        self.assertEqual(make_patch(live,item,evidence),{"title":"A"})
        with self.assertRaises(MigrationError): make_patch(dict(live,text="changed"),item,evidence)
        with self.assertRaises(MigrationError): make_patch(live,dict(item,patch={"alias":"A"}),evidence)
    def test_cover_must_be_from_same_article(self):
        uid="abcdef"
        live={"id":481,"status":"published","title":"A","image":None,"text":"<img src='/data/assets/abcdef'>"}
        expected={"status":"published","title":"A","image":None,"body_sha256":sha(live["text"].encode())}
        item={"id":481,"wp_id":1,"expected":expected,"patch":{"image":uid}}
        evidence={"id":481,"wp_id":1,"status":"published","current_title":"A","inventory":expected,"current_cover":None,"same_article_cover_candidates":[{"id":uid}]}
        self.assertEqual(make_patch(live,item,evidence),{"image":uid})
        with self.assertRaises(MigrationError): make_patch(live,dict(item,patch={"image":"other"}),evidence)
        with self.assertRaises(MigrationError): make_patch(dict(live,image="already"),item,evidence)


class FinalArticleApplyTests(unittest.TestCase):
    def test_after_only_audit_fields_can_differ(self):
        from migration.common.final_article_apply import check_after
        before={"id":1,"title":"<strong>A</strong>","categories":[2],"gallery":[],"alias":"a","image":None,"updated_at":"old","user_updated":"old"}
        row={"before":before,"after_expected":dict(before,title="A")}
        self.assertEqual(check_after(row,dict(row["after_expected"],updated_at="new")),["title","updated_at"])
        with self.assertRaises(MigrationError):
            check_after(row,dict(row["after_expected"],alias="wrong"))
        with self.assertRaises(MigrationError):
            check_after(row,dict(row["after_expected"],image="wrong"))
    def test_exact_patch_rejects_unapproved_field(self):
        from migration.common.final_article_apply import check_journal
        live={"id":583,"status":"published","title":"<strong>A</strong>","text":"<p>body</p>"}
        expected={"status":"published","title":live["title"],"body_sha256":sha(live["text"].encode())}
        item={"id":583,"wp_id":1,"expected":expected,"patch":{"title":"A"},"source_journal":{"path":"test","sha":"test"}}
        evidence={"id":583,"wp_id":1,"status":"published","current_title":live["title"],"inventory":expected}
        row={"id":583,"state":"exact_patch_preview","source_journal":item["source_journal"],"before":live,"patch":{"title":"A"},"after_expected":dict(live,title="A"),"cover":None}
        self.assertEqual(check_journal(row,item,evidence),row)
        with self.assertRaises(MigrationError):
            check_journal(dict(row,patch={"title":"A","alias":"bad"}),item,evidence)
