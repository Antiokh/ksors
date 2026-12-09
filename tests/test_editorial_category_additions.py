import unittest
from migration.common.editorial_category_additions import validate_old, verify_batch, snapshot
from migration.common.runtime import MigrationError

class AdditionsTests(unittest.TestCase):
    def row(self):
        return dict(id=10,title="T",live_snapshot={"id":10,"status":"published"},
                    blocking_reasons=["concerts_still_published"],write_authorized=False,
                    unresolved_keys=[],proposed_removals=[],historical_drift=[],review_flags=[],
                    before_relations=[dict(id=4,article_id=10,article_category_id=1,sort=None)],
                    before_category_ids=[1],proposed_additions=[dict(article_id=10,article_category_id=4)],
                    resolved_target_ids=[1,4])
    def test_exact(self):
        self.assertEqual(validate_old(self.row())["target_ids"],[1,4])
    def test_no_concerts_or_duplicate(self):
        for cid in (1,6,999):
            r=self.row();r["proposed_additions"][0]["article_category_id"]=cid
            with self.assertRaises(MigrationError):validate_old(r)
    def test_reject_removal_draft_and_flags(self):
        for key,value in (("proposed_removals",[{}]),("review_flags",["review"]),("unresolved_keys",["legal-support"]),("historical_drift",["status"])):
            r=self.row();r[key]=value
            with self.assertRaises(MigrationError):validate_old(r)
        r=self.row();r["live_snapshot"]["status"]="draft"
        with self.assertRaises(MigrationError):validate_old(r)
    def test_readback(self):
        r=self.row();old=r["before_relations"];adds=r["proposed_additions"]
        new=dict(adds[0],id=9,sort=None)
        self.assertEqual(verify_batch(old,old+[new],adds),[new])
        for after in ([new],old+[dict(new,article_category_id=6)],old+[new,dict(new,id=11)]):
            with self.assertRaises(MigrationError):verify_batch(old,after,adds)
