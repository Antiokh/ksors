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

    def test_verified_gallery_shortcode(self):
        uid="12345678-1234-1234-1234-123456789abc"
        token='[gallery size="medium" ids="123"]'
        body='<p>Текст.</p><img src="https://sunarodnici.rs/data/assets/'+uid+'">'
        l,i,e=self.build(body,"Текст. "+token,"verified_legacy_shortcode")
        i.update(shortcode_kind="gallery_shortcode",shortcode_tokens=[token])
        e["comparison"].update(classification="visible_text_difference_review",source_media=[])
        h={"gallery_shortcode":{1:({"wp_id":2,"paths":1,"remaining":[]},[{"id":uid,"path":"2023/05/a.jpg"}])}}
        self.assertEqual(reviewed_patch(l,i,e,h),(i["patch"],"summary_only"))
        with self.assertRaises(MigrationError):
            reviewed_patch(l,i,e,None)
        with self.assertRaises(MigrationError):
            reviewed_patch(l,dict(i,shortcode_tokens=["[gallery ids=\"999\"]"]),e,h)
        with self.assertRaises(MigrationError):
            reviewed_patch(l,i,dict(e,comparison=dict(e["comparison"],source_visible="Утраченный текст. "+token)),h)
        with self.assertRaises(MigrationError):
            reviewed_patch(l,i,e,{"gallery_shortcode":{1:({"wp_id":2,"paths":1,"remaining":["a.jpg"]},[{"id":uid,"path":"2023/05/a.jpg"}])}})

    def test_verified_caption_preserves_caption_and_image(self):
        uid="12345678-1234-1234-1234-123456789abc"
        tokens=['[caption id="attachment_123" align="alignnone" width="300"]',"[/caption]"]
        body='<p>Подпись.</p><img src="https://sunarodnici.rs/data/assets/'+uid+'" alt="Фото">'
        l,i,e=self.build(body,tokens[0]+" Подпись. "+tokens[1],"verified_legacy_shortcode")
        i.update(shortcode_kind="caption_shortcode",shortcode_tokens=tokens)
        e["comparison"].update(classification="visible_text_difference_review",source_media=[{"tag":"img","url":"https://sunarodnici.rs/wp-content/uploads/2023/05/a.jpg","alt":"Фото"}])
        h={"caption_shortcode":{1:({"wp_id":2,"paths":1,"notes":[]},[{"id":uid,"path":"2023/05/a.jpg"}])}}
        self.assertEqual(reviewed_patch(l,i,e,h),(i["patch"],"summary_only"))
        with self.assertRaises(MigrationError):
            reviewed_patch(l,i,e,{"caption_shortcode":{1:({"wp_id":2,"paths":1,"notes":[]},[{"id":uid,"path":"2023/05/b.jpg"}])}})

    def test_merged_canonical_exact_snapshot(self):
        l,i,e=self.build("<p>Объединенный текст.</p>","Другой исходник.","verified_merged_canonical")
        i["merged_ids"]=[1,3]
        e["comparison"]["classification"]="merged_content_preserve"
        h={1:{"state":"canonical_content_verified","ids":[1,3],"canonical_after":dict(l)}}
        self.assertEqual(reviewed_patch(l,i,e,None,h),(i["patch"],"summary_only"))
        with self.assertRaises(MigrationError):
            reviewed_patch(l,i,e)
        with self.assertRaises(MigrationError):
            reviewed_patch(dict(l,alias="changed"),i,e,None,h)
        with self.assertRaises(MigrationError):
            reviewed_patch(l,dict(i,merged_ids=[1,4]),e,None,h)
