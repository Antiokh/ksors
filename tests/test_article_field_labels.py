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
