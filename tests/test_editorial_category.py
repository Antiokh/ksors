import unittest
from migration.common.editorial_category import taxonomy, preview_row, digest, ALLOWED
from migration.common.runtime import MigrationError

def cat(i, alias, title, status="published", not_news=None):
    return dict(id=i,alias=alias,title=title,status=status,not_news=not_news,sort=None)

class CategoryPreviewTests(unittest.TestCase):
    def setUp(self):
        self.cats = [cat(1,"events","Мероприятия",not_news=False),
                     cat(2,"activity","Работа совета"),cat(3,"partners","Новости партнеров"),
                     cat(4,"memorial","Историко-мемориальная работа"),cat(6,"Concerts","Концерты","draft")]
        self.live = dict(id=10,status="published",title="Title",alias="10",date="2024-01-01",
                         updated_at="new",text="body",leader_text="new lead",announce_text="new lead",image=None,hidden=False)
        self.plan = dict(id=10,wp_id=100,historical_inventory=dict(id=10,status="published",title="Title",alias="10",
                         date="2024-01-01",category_ids=[1],body_sha256=digest("body")),
                         proposed_category_keys=["events","memorial"],source_journal={"path":"x","sha":"y"},
                         review_flags=[],review_note="note")
        self.rels = [dict(id=1,article_id=10,article_category_id=1,sort=None)]
    def row(self, body_hash=None, duplicates=False):
        resolved, blockers, _ = taxonomy(self.cats)
        return preview_row(self.plan,self.live,self.rels,resolved,blockers,body_hash or digest("body"),duplicates)
    def test_taxonomy(self):
        resolved, blockers, new = taxonomy(self.cats)
        self.assertEqual(resolved,{"events":1,"activity":2,"partners":3,"memorial":4})
        self.assertEqual(blockers,[])
        self.assertEqual(new["legal-support"]["state"],"missing")
        self.assertNotIn("concerts", ALLOWED)
    def test_exact_new_match(self):
        self.cats.append(cat(7,"legal-support","Правовая поддержка"))
        self.assertEqual(taxonomy(self.cats)[0]["legal-support"],7)
        self.cats.append(cat(8,"other","Правовая поддержка"))
        self.assertNotIn("legal-support",taxonomy(self.cats)[0])
    def test_addition_fresh_summary(self):
        r=self.row()
        self.assertEqual(r["state"],"preview_candidate")
        self.assertEqual(r["proposed_additions"],[dict(article_id=10,article_category_id=4)])
        self.assertEqual(r["live_snapshot"]["leader_sha256"],digest("new lead"))
        self.assertFalse(r["write_authorized"])
    def test_drift(self):
        self.live["text"]="changed"
        self.assertIn("body_sha256",self.row()["historical_drift"])
        self.assertEqual(self.row()["state"],"review_required")
        self.assertEqual(self.row(digest("changed"))["state"],"preview_candidate")
    def test_no_active_removal_without_review(self):
        self.plan["proposed_category_keys"]=["memorial"]
        r=self.row()
        self.assertEqual(r["proposed_removals"],self.rels)
        self.assertIn("active_removal_review",r["blocking_reasons"])
    def test_unresolved_does_not_delete(self):
        self.plan["proposed_category_keys"]=["legal-support"]
        r=self.row()
        self.assertEqual(r["proposed_removals"],[])
        self.assertEqual(r["unresolved_keys"],["legal-support"])
        self.assertEqual(r["state"],"review_required")
    def test_disabled_concert_removal(self):
        self.plan["historical_inventory"]["category_ids"]=[1,6]
        self.rels.append(dict(id=2,article_id=10,article_category_id=6,sort=None))
        self.assertEqual(self.row()["proposed_removals"],[self.rels[1]])
    def test_draft_duplicate_flags(self):
        self.live["status"]="draft"
        self.plan["historical_inventory"]["status"]="draft"
        self.assertIn("nonpublished_review",self.row()["blocking_reasons"])
        self.assertIn("duplicate_category_pair",self.row(duplicates=True)["blocking_reasons"])
    def test_user_taxonomy_mismatch(self):
        self.cats[0]["title"]="События"
        self.assertIn("events_title_or_flag_changed",self.row()["blocking_reasons"])
