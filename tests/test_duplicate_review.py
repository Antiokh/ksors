import unittest
from unittest.mock import Mock
from migration.pipeline import load_manifest,load_stage,resolve,verify_proof
from migration.common.runtime import MigrationError

class DuplicateReviewTests(unittest.TestCase):
    def test_registered_modes(self):
        steps=load_manifest()
        mod=load_stage(steps["0150"])
        p={"id":"0150-test","stage":"0150","mode":"preview","spec_sha":"a"*40}
        self.assertEqual(resolve(p,steps)[1],"preview")
        self.assertEqual(resolve(dict(p,mode="apply"),steps)[1],"apply")
        with self.assertRaises(MigrationError):
            resolve({"id":"0130-test","stage":"0130","mode":"apply","spec_sha":"a"*40},steps)
    def test_pair_title_not_proof(self):
        mod=load_stage(load_manifest()["0150"])
        a={"id":1,"title":"Same","text":"<p>First</p>"}
        b={"id":2,"title":"Same","text":"<p>Second</p>"}
        r=mod.pair(a,b,"historical_candidate",{2},{1:10})
        self.assertTrue(r["same_title"])
        self.assertFalse(r["same_readable_text"])
        self.assertEqual(r["protected_ids"],[2])
        self.assertEqual(r["state"],"editorial_comparison_required")
        b["text"]=a["text"]
        self.assertEqual(mod.pair(a,b,"route_collision",set(),{})["state"],"route_collision_review")
    def test_recovery_proof_rejects_incomplete(self):
        proof={"path":"migration/runs/0140/0140-test/123-1/report.json","sha":"a"*40,"kind":"numbered_image_recovery_reconciliation","expected_count":1}
        private=Mock()
        private.read.return_value=({"stage":"0140","status":"ok"},"a"*40)
        with self.assertRaises(MigrationError):
            verify_proof(private,proof)

    def test_supplement_ignores_css_and_preserves_inline_words(self):
        from migration.common.duplicate_supplement import Content,text_diff
        a=Content('<p>hel<b>lo</b> world</p><style>garbage</style><script>ignored</script><img src="/a.jpg">')
        self.assertEqual(a.visible(),"hello world")
        self.assertEqual(a.media,["/a.jpg"])
        self.assertTrue(text_diff(a.visible(),"hello world")["same_visible_text"])
        diff=text_diff("hello world","hello Serbia")
        self.assertEqual(diff["changes"],[{"operation":"replace","left":"world","right":"Serbia"}])

    def test_document_rewire_exact_scope(self):
        from migration.common.document_rewire import expected_documents
        a={"id":2,"file":"keep","title":"Two"}
        b={"id":4,"file":"old","title":"Four"}
        c={"id":7,"file":"other","title":"Seven"}
        op={"document_id":4,"keep_document_ids":[2,4],"canonical_file":"keep","previous_file":"old","before":b,"after":dict(b,file="keep")}
        self.assertEqual(expected_documents([a,b,c],op),[a,dict(b,file="keep"),c])
        with self.assertRaises(MigrationError):
            expected_documents([a,dict(b,title="changed"),c],op)
        with self.assertRaises(MigrationError):
            expected_documents([a,b,c],dict(op,after=dict(b,file="keep",title="changed")))

    def test_document_rewire_rejects_unapproved_spec(self):
        from types import SimpleNamespace
        from migration.common.document_rewire import rewire
        with self.assertRaises(MigrationError):
            rewire(SimpleNamespace(mode="apply"),{}, {})

    def test_batch_route_ownership_and_redirect(self):
        from migration.common.batch_merge_preview import validate_routes,reaches_target
        pair={"ids":[1,2],"canonical_before":{"alias":"1"},"redirects":[{"source":"/news/2","target":"/news/1"}]}
        self.assertEqual(validate_routes([pair],{"/news/1":{1},"/news/2":{2}}),{"/news/2":"/news/1"})
        with self.assertRaises(MigrationError):
            validate_routes([pair],{"/news/1":{1},"/news/2":{3}})
        self.assertTrue(reaches_target({"status":302,"location":"https://sunarodnici.rs/news/1"},"/news/1"))
        self.assertFalse(reaches_target({"status":200,"location":"/news/1"},"/news/1"))
        self.assertFalse(reaches_target({"status":302,"location":"https://other.example/news/1"},"/news/1"))

    def test_batch_content_scope_and_relation_readback(self):
        from migration.common.batch_content_apply import additions,verify_relations,verify_article,CAT,GAL
        pair={"ids":[1,2],"category_ids_before":[1],"category_ids_after":[1,6],"gallery_candidates":[{"id":"file"}]}
        before={CAT:[{"id":10,"article_id":1,"article_category_id":1,"sort":None}],GAL:[]}
        plan=additions(pair,before)
        after={CAT:before[CAT]+[dict(plan[CAT][0],id=11)],GAL:[dict(plan[GAL][0],id=12)]}
        self.assertEqual(verify_relations(before,after,plan)[GAL][0]["id"],12)
        with self.assertRaises(MigrationError):
            verify_relations(before,{CAT:after[CAT][1:],GAL:after[GAL]},plan)
        row={"id":1,"status":"published","alias":"1","legacy_urls":[],"text":"old","categories":[10],"gallery":[]}
        patch={"legacy_urls":["/news/2"],"text":"new"}
        actual=dict(row,**patch,categories=[10,11],gallery=[12],updated_at="new")
        self.assertIn("legacy_urls",verify_article(row,actual,patch,after))
        with self.assertRaises(MigrationError):
            verify_article(row,dict(actual,status="archived"),patch,after)
