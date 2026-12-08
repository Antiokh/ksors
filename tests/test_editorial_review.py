import unittest
from migration.pipeline import load_manifest,resolve,verify_proof
from migration.common.runtime import MigrationError
from unittest.mock import Mock

class EditorialReviewTests(unittest.TestCase):
    def test_registered_modes(self):
        stages=load_manifest()
        p={"id":"0160-test","stage":"0160","mode":"preview","spec_sha":"a"*40}
        self.assertEqual(resolve(p,stages)[1],"preview")
        self.assertEqual(resolve(dict(p,mode="apply"),stages)[1],"apply")
        with self.assertRaises(MigrationError):
            resolve(dict(p,mode="verify"),stages)

    def test_semantic_blank_and_flags(self):
        from migration.common.duplicate_supplement import Content
        from migration.pipeline import load_stage
        mod=load_stage(load_manifest()["0160"])
        self.assertTrue(mod.blank("<p>&nbsp;<br></p>"))
        self.assertFalse(mod.blank("<p>Text</p>"))
        row={"id":1,"status":"draft","text":"<p>Example</p>","leader_text":"<p>&nbsp;</p>","announce_text":"Existing","image":None}
        result=mod.classify(row,{"wp_id":10,"flags":["body_diff"]},[],True)
        self.assertEqual(set(result["issues"]),{"lead_blank","categories_missing","cover_missing","draft_review","historical_body_diff_review","merged_content_preserve"})

    def test_incomplete_content_proof_rejected(self):
        private=Mock()
        private.read.return_value=({"stage":"0150","status":"ok"},"a"*40)
        with self.assertRaises(MigrationError):
            verify_proof(private,{"path":"migration/runs/0150/0150-test/123-1/report.json","sha":"a"*40,"kind":"numbered_canonical_content_consolidation","expected_count":5})

    def test_historical_null_junctions_separate_from_new_orphans(self):
        from migration.pipeline import load_stage
        mod=load_stage(load_manifest()["0160"])
        old={"id":3,"article_id":None,"article_category_id":1,"sort":None}
        valid={"id":10,"article_id":5,"article_category_id":1,"sort":None}
        new={"id":11,"article_id":None,"article_category_id":1,"sort":None}
        changed=dict(old,sort=2)
        missing_category={"id":12,"article_id":5,"article_category_id":99,"sort":None}
        good,known,bad,absent=mod.classify_junctions([valid,old,new,missing_category],{5},{1},[old])
        self.assertEqual(good,[valid])
        self.assertEqual(known,[old])
        self.assertEqual([x["row"] for x in bad],[new,missing_category])
        self.assertEqual(absent,[])
        good,known,bad,absent=mod.classify_junctions([changed],{5},{1},[old])
        self.assertEqual(known,[])
        self.assertEqual(bad[0]["row"],changed)
        self.assertEqual(absent,[3])
        with self.assertRaises(MigrationError):
            mod.classify_junctions([old,old],{5},{1},[old])
