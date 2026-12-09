import unittest
from migration.common.editorial_summary import reviewed_patch
from migration.common.editorial_source import Media, prose
from migration.common.runtime import MigrationError

class ReviewedSummaryTests(unittest.TestCase):
    def build(self, body, source, kind, youtube=()):
        live={"id":1,"title":"Название статьи","text":body,"leader_text":None,"announce_text":None}
        ev={"id":1,"wp_id":2,"inventory":{},"current_lead":None,"current_announce":None,"summary_state":"draft_shared_summary","comparison":{"source_visible":source,"current_visible":prose(body),"current_media":Media(body).items,"source_youtube_ids":list(youtube),"current_youtube_ids":list(youtube)}}
        summary="Краткое самостоятельное резюме публикации."
        item={"id":1,"wp_id":2,"expected":{},"summary":summary,"patch":{"leader_text":summary,"announce_text":summary},"review":"reviewed_ready_for_preview","source_review":kind}
        return live,item,ev
    def test_equivalent(self):
        l,i,e=self.build("<p>Текст.</p>","Текст!","alphanumeric_equivalent")
        self.assertEqual(reviewed_patch(l,i,e),(i["patch"],"summary_only"))
        with self.assertRaises(MigrationError):
            reviewed_patch(dict(l,leader_text="existing"),i,e)
    def test_youtube(self):
        l,i,e=self.build('<iframe src="https://www.youtube.com/embed/abcdefghijk"></iframe><p>Текст.</p>',"https://youtu.be/abcdefghijk Текст.","youtube_embed_equivalent",["abcdefghijk"])
        self.assertEqual(reviewed_patch(l,i,e),(i["patch"],"summary_only"))
        with self.assertRaises(MigrationError):
            reviewed_patch(l,i,dict(e,comparison=dict(e["comparison"],source_visible="https://youtu.be/abcdefghijk Утраченный текст.")))
    def test_external(self):
        l,i,e=self.build('<iframe src="https://example.org/post/embed/#x"></iframe><p>Название статьи</p>',"https://example.org/post/?a=b","external_embed_preserve")
        self.assertEqual(reviewed_patch(l,i,e),(i["patch"],"summary_only"))
        with self.assertRaises(MigrationError):
            reviewed_patch(l,i,dict(e,comparison=dict(e["comparison"],source_visible="https://example.org/other/")))
