import unittest
from migration.common.editorial_summary import body_patch, letters, check_live, build_patch, digest
from migration.common.runtime import MigrationError

class EditorialSummaryTests(unittest.TestCase):
    def test_move_prefix_and_preserve_html(self):
        body='<p>Остальное <a href="/news/1">содержание</a>.</p><img src="/data/assets/id">'
        old={"id":828,"leader_text":"Вступление & детали.","text":body}
        new=body_patch(old,"Вступление & детали. Остальное содержание.","restore_lead_prefix")
        self.assertTrue(new.endswith(body))
        self.assertEqual(new,'<p>Вступление &amp; детали.</p>\n'+body)
        with self.assertRaises(MigrationError):
            body_patch(old,"Вступление. Остальное содержание.","restore_lead_prefix")
    def test_heading_and_exact_anchor(self):
        heading='<p style="text-align: center;"><strong>ПОЛОЖЕНИЕ</strong></p>'
        row={"id":741,"leader_text":"о конкурсе","text":heading+"<p>Правила.</p>"}
        new=body_patch(row,"ПОЛОЖЕНИЕ о конкурсе Правила.","restore_lead_after_heading")
        self.assertEqual(new,heading+"\n<p>о конкурсе</p>\n<p>Правила.</p>")
        with self.assertRaises(MigrationError):
            body_patch(dict(row,id=742),"ПОЛОЖЕНИЕ о конкурсе Правила.","restore_lead_after_heading")
    def test_summary_only_requires_existing_lead_in_body(self):
        live={"id":1,"text":"<p>Начало. Остальное.</p>","leader_text":"<p>Начало.</p>"}
        self.assertEqual(body_patch(live,"Начало. Остальное.","summary_only"),live["text"])
        with self.assertRaises(MigrationError):
            body_patch(dict(live,leader_text="Удалённая информация"),"Начало. Остальное.","summary_only")
        with self.assertRaises(MigrationError):
            body_patch(live,"Начало. Утраченное. Остальное.","summary_only")
    def test_snapshot_and_hashes(self):
        live={"id":1,"status":"published","title":"T","alias":"a","date":"d","updated_at":"u","text":"<p>Текст.</p>","leader_text":None,"announce_text":None}
        exp={k:live[k] for k in ("id","status","title","alias","date","updated_at")}
        exp.update(body_sha256=digest(live["text"]),leader_sha256=digest(None),announce_sha256=digest(None),category_ids=[1])
        check_live(live,exp,[1])
        with self.assertRaises(MigrationError):
            check_live(dict(live,leader_text="new"),exp,[1])
        with self.assertRaises(MigrationError):
            check_live(live,exp,[2])
    def test_exact_identical_fields(self):
        live={"id":1,"text":"<p>Исходный текст.</p>","leader_text":None,"announce_text":None}
        evidence={"id":1,"wp_id":2,"inventory":{},"current_lead":None,"current_announce":None,"summary_state":"draft_shared_summary","comparison":{"source_visible":"Исходный текст.","current_visible":"Исходный текст."}}
        s="Краткое самостоятельное резюме публикации."
        item={"id":1,"wp_id":2,"expected":{},"summary":s,"patch":{"leader_text":s,"announce_text":s}}
        self.assertEqual(build_patch(live,item,evidence),(item["patch"],"summary_only"))
        with self.assertRaises(MigrationError):
            build_patch(live,dict(item,patch={"leader_text":s,"announce_text":"different"}),evidence)
