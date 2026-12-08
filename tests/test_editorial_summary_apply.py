import unittest
from migration.common.editorial_summary_apply import approved, verify_after, verify_relations, validate_row
from migration.common.runtime import MigrationError

class EditorialApplyTests(unittest.TestCase):
    def test_exact_approval(self):
        p={"path":"report.json","sha":"a"*40,"count":48,"body_restoration_ids":[741],"production_write_authorized":True}
        a={"operation":"summary_apply","preview_sha":p["sha"],"count":48,"body_restoration_ids":[741]}
        state={"status":"summary_preview_verified","summary_preview":p,"summary_apply_approval":a}
        spec={"preview":{"path":p["path"],"sha":p["sha"]},"approval":a}
        self.assertEqual(approved(state,spec),p)
        with self.assertRaises(MigrationError):
            approved(dict(state,summary_preview=dict(p,production_write_authorized=False)),spec)
        with self.assertRaises(MigrationError):
            approved(state,dict(spec,approval=dict(a,count=47)))
    def test_readback_rejects_other_changes(self):
        b={"id":1,"text":"body","title":"title","status":"draft","leader_text":None,"announce_text":None,"categories":[2],"gallery":[3],"updated_at":"old"}
        patch={"leader_text":"summary","announce_text":"summary"}
        row={"before":b,"patch":patch,"after_expected":dict(b,**patch)}
        actual=dict(row["after_expected"],updated_at="new")
        self.assertEqual(verify_after(row,actual),["announce_text","leader_text","updated_at"])
        for delta in ({"status":"published"},{"text":"wrong"},{"title":"wrong"},{"categories":[]},{"announce_text":"wrong"}):
            with self.assertRaises(MigrationError):
                verify_after(row,dict(actual,**delta))
    def test_relation_drift(self):
        rel={"id":2,"article_id":1,"article_category_id":5,"sort":None}
        row={"id":1,"category_relations":[rel],"gallery_relations":[]}
        verify_relations({"article_article_category":[rel],"article_files":[]},row)
        with self.assertRaises(MigrationError):
            verify_relations({"article_article_category":[dict(rel,sort=3)],"article_files":[]},row)
