import unittest
from migration.pipeline import load_manifest, load_stage, resolve, verify_proof
from migration.common.runtime import MigrationError
from unittest.mock import Mock

class AliasPreviewTests(unittest.TestCase):
    def setUp(self): self.stage=load_stage(load_manifest()["0170"])
    def row(self,i,alias,legacy=None):
        return {"id":i,"status":"published","title":"Example","alias":alias,"date":"2023-01-01","hidden":False,"legacy_urls":legacy}
    def candidate(self,i,alias):
        return {"id":i,"title":"Example","date":"2023-01-01","before_alias":alias,"old_path":"/news/"+alias,"proposed_alias":"2023-01-01-example"}
    def test_preview_registered(self):
        self.assertEqual(resolve({"id":"0170-test","stage":"0170","mode":"preview","spec_sha":"a"*40},load_manifest())[1],"preview")
    def test_config(self):
        a="location = /news/1 { return 302 https://sunarodnici.rs/news/example$is_args$args; }"
        b=a.replace("/news/1 {","/news/1/ {")
        self.assertEqual(self.stage.parse_config(a+"\n"+b)[1],{"/news/1":"example"})
        with self.assertRaises(MigrationError): self.stage.parse_config(a)
    def test_safe_candidate(self):
        d,r,e=self.stage.build_plan([self.row(1,"1",["/2023/01/01/1/"])],[self.candidate(1,"1")],{"/news/1":"2023-01-01-example"},[],set(),set(),set())
        self.assertEqual(d[0]["state"],"candidate")
        self.assertTrue(all(x["target"]=="/news/2023-01-01-example" for x in r))
    def test_conflict(self):
        d,r,e=self.stage.build_plan([self.row(1,"1"),self.row(2,"1")],[self.candidate(1,"1")],{},[],{2},set(),{1})
        self.assertIn("old_route_ownership_conflict",d[0]["reasons"])
        self.assertIn("legal_destination_deferred",d[0]["reasons"])
        self.assertTrue(all(x["target"] is None for x in r))
    def test_duplicate(self):
        d,r,e=self.stage.build_plan([self.row(1,"1",["/news/2"]),self.row(2,"2")],[self.candidate(1,"1")],{},[(1,2)],set(),{2},set())
        self.assertEqual(d[0]["state"],"blocked")
        self.assertTrue(all(x["target"] is None for x in r))
    def test_unknown_historical_target(self):
        d,r,e=self.stage.build_plan([self.row(1,"1")],[self.candidate(1,"1")],{"/news/1":"unknown"},[],set(),set(),set())
        self.assertEqual(d[0]["state"],"blocked")
    def test_dependency_incomplete(self):
        p=Mock(); p.read.return_value=({"stage":"0160","status":"ok"},"a"*40)
        with self.assertRaises(MigrationError): verify_proof(p,{"path":"migration/runs/0160/0160-category-residual-apply-test/1-1/report.json","sha":"a"*40,"kind":"numbered_category_residual_reconciliation","expected_count":99})
