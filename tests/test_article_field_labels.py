import unittest
from copy import deepcopy
from migration.common.article_field_labels import inventory, proposed
from migration.common.runtime import MigrationError

def row(key, translations=None):
    return {"collection":"article","field":key,"type":"string",
            "meta":{"translations":translations,"note":"unchanged","options":{"label":"original"}},
            "schema":{"name":key}}

class FieldTranslationTests(unittest.TestCase):
    def test_missing_and_other_languages(self):
        fields={"alias":row("alias",[{"language":"en-US","translation":"Path"}])}
        original=deepcopy(fields)
        result=proposed(fields,{"alias":"Путь"})[0]
        self.assertEqual(result["state"],"missing")
        self.assertEqual(result["after_translations"],[
            {"language":"en-US","translation":"Path"},{"language":"ru-RU","translation":"Путь"}])
        self.assertEqual(fields,original)
    def test_existing_correct_and_different(self):
        a={"language":"ru-RU","translation":"Путь"}
        fields={"alias":row("alias",[a]),"leader_text":row("leader_text",[{"language":"ru-RU","translation":"Лид"}])}
        rows=proposed(fields,{"alias":"Путь","leader_text":"Краткое содержание"})
        self.assertEqual([r["state"] for r in rows],["unchanged","review_existing"])
        self.assertEqual(rows[1]["after_translations"][0]["translation"],"Краткое содержание")
        self.assertEqual(fields["leader_text"]["meta"]["translations"][0]["translation"],"Лид")
    def test_unmapped_preserved(self):
        rows=proposed({"title":row("title")},{"alias":"Путь"})
        self.assertEqual(rows[0]["state"],"review_unmapped")
        self.assertIsNone(rows[0]["after_translations"])
    def test_duplicate_fails(self):
        with self.assertRaises(MigrationError):
            proposed({"alias":row("alias",[{"language":"ru-RU","translation":"А"},{"language":"ru-RU","translation":"Б"}])},{"alias":"Путь"})
    def test_inventory_scope(self):
        class API:
            def get(self,path):
                assert path=="/fields/article"
                return [row("alias"),row("alias")]
        with self.assertRaises(MigrationError):
            inventory(API())

class FieldApplyTests(unittest.TestCase):
    def test_metadata_only_and_readback(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from migration.common.article_field_labels import apply
        keys=["alias"]+["field_"+str(i) for i in range(20)]
        fields={k:row(k) for k in keys}
        fields[keys[-1]]["meta"]["translations"]=[{"language":"ru-RU","translation":"Поле"}]
        labels={k:"Поле" for k in keys}
        labels["alias"]="Путь"
        pin={"path":"migration/decisions/0160-article-field-labels-test.json","sha":"a"*40}
        prev={"path":"migration/runs/0160/0160-article-field-labels-preview-test/1-1/report.json","sha":"b"*40}
        journal={"path":prev["path"].replace("report.json","journals/exact-field-labels.json"),"sha":"c"*40}
        backup={"path":"backup","sha":"d"*40}
        proof={"status":"ok","operation":"article_field_labels_preview","directus_write":False,
               "labels":pin,"exact_preview_verified":True,"scope_count":21,
               "counts":{"missing":20,"review_existing":0,"unchanged":1,"review_unmapped":0},
               "missing_from_live":[],"fields_modified":0,"checks":{"request":"ok","dependencies":"ok","directus_auth":"ok","stage":"ok"},
               "backup":backup,"journal":journal["path"]}
        data={pin["path"]:{"collection":"article","language":"ru-RU","labels":labels},
              prev["path"]:proof,backup["path"]:deepcopy(fields),
              journal["path"]:{"collection":"article","language":"ru-RU",
                              "rows":proposed(fields,labels),"missing_from_live":[]}}
        class Private:
            token="mock"
            def read(self,p,s): return deepcopy(data[p]),s
            def write(self,p,obj):
                self.assert_new(p)
                data[p]=deepcopy(obj)
                return "e"*40
            def assert_new(self,p):
                if p in data: raise AssertionError("replay")
        private=Private()
        class API:
            def get(self,path):
                if path=="/fields/article":return deepcopy(list(fields.values()))
                return deepcopy(fields[path.rsplit("/",1)[-1]])
        def request(url,token,body,method):
            self.assertEqual(method,"PATCH")
            self.assertEqual(set(body),{"meta"})
            self.assertEqual(set(body["meta"]),{"translations"})
            key=url.rsplit("/",1)[-1]
            self.assertTrue(any("/guards/" in p for p in data))
            self.assertTrue(any(p.endswith("intent-"+key+".json") for p in data))
            fields[key]["meta"]["translations"]=deepcopy(body["meta"]["translations"])
        ctx=SimpleNamespace(mode="apply",private=private,url="https://sunarodnici.rs/data",token="mock",root="migration/runs/0160/test/2-1")
        spec={"stage":"0160","mode":"apply","state_sha":"f"*40,"operation":"article_field_labels_apply",
              "labels":pin,"preview":prev,"journal":journal,
              "approval":{"actor":"Anton Nazarov","preview_sha":prev["sha"],"journal_sha":journal["sha"],"labels_sha":pin["sha"]}}
        with patch("migration.common.article_field_labels.Directus",return_value=API()), \
             patch("migration.common.article_field_labels.Private",return_value=private), \
             patch("migration.common.runtime.request",side_effect=request) as patch_request:
            report={}
            self.assertTrue(apply(ctx,spec,report))
            self.assertEqual(patch_request.call_count,20)
            self.assertEqual(report["counts"],{"verified":20,"unchanged":1})
            self.assertTrue(report["global_readback_completed"])
            self.assertEqual(fields["alias"]["meta"]["translations"],[{"language":"ru-RU","translation":"Путь"}])
            self.assertEqual(fields["alias"]["meta"]["note"],"unchanged")
            with self.assertRaises(MigrationError):
                apply(ctx,spec,{})
            self.assertEqual(patch_request.call_count,20)
