import unittest
from migration.common.editorial_category_residual import valid_delta, verify_removals, check_targets
from migration.common.runtime import MigrationError

class ResidualTests(unittest.TestCase):
    def row(self):
        return dict(id=500,status="draft",before_category_ids=[1,6],target_category_ids=[1,4],
                    add_category_ids=[4],remove_category_ids=[6],disposition="category_review_resolved")
    def test_draft_and_concert(self):
        self.assertTrue(valid_delta(self.row()))
    def test_no_new_category_or_last_category_removal(self):
        for target,adds,removes in (([1,7],[7],[6]),([],[],[1,6]),([4],[4],[1,6])):
            r=self.row();r.update(target_category_ids=target,add_category_ids=adds,remove_category_ids=removes)
            with self.assertRaises(MigrationError):valid_delta(r)
    def test_general_and_legal(self):
        r=dict(id=466,status="published",before_category_ids=[],target_category_ids=[],
               add_category_ids=[],remove_category_ids=[],disposition="general_feed_no_category")
        self.assertFalse(valid_delta(r))
        r.update(id=583,disposition="legal_reference_transfer_deferred")
        self.assertFalse(valid_delta(r))
        r.update(target_category_ids=[2],add_category_ids=[2])
        with self.assertRaises(MigrationError):valid_delta(r)
    def test_exact_delete(self):
        one=dict(id=1,article_id=500,article_category_id=6,sort=None)
        two=dict(id=2,article_id=500,article_category_id=1,sort=None)
        verify_removals([one,two],[two],[one])
        for after in ([],[one,two],[dict(two,sort=4)]):
            with self.assertRaises(MigrationError):verify_removals([one,two],after,[one])
    def test_targets(self):
        row={"id":500,"target_ids":[1,4]}
        check_targets([row],[{"article_id":500,"article_category_id":1},{"article_id":500,"article_category_id":4}])
        with self.assertRaises(MigrationError):check_targets([row],[{"article_id":500,"article_category_id":1}])
