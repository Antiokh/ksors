import unittest
from unittest.mock import Mock, patch
from migration.common.editorial_source import compare_text, summary_state, raw_source, youtube_id, write_batches
from migration.common.runtime import MigrationError
from migration.common.storage import blob_sha

class EditorialSourceTests(unittest.TestCase):
    def test_normalized_html_and_empty(self):
        self.assertEqual(compare_text("<!-- wp:p --><p>A&nbsp; B</p>","<div>A B</div>")["classification"],"same_visible_text")
        self.assertEqual(compare_text("<img src='old.jpg'>","<img src='new.webp'>")["classification"],"both_no_prose")
        self.assertEqual(compare_text("<p>A B</p>","<p>A</p>")["classification"],"visible_text_difference_review")
        self.assertEqual(compare_text("<p>A</p>","<p></p>")["classification"],"source_prose_missing_review")
        self.assertEqual(compare_text("<p>A</p>","<p>B</p>",True)["classification"],"merged_content_preserve")
    def test_embed_id_not_length_heuristic(self):
        a="https://youtu.be/abcdefghijk"
        b='<iframe src="https://www.youtube.com/embed/abcdefghijk"></iframe><p>caption</p>'
        self.assertEqual(compare_text(a,b)["classification"],"embed_rendering_review")
        self.assertNotEqual(compare_text(a,b.replace("abcdefghijk","zyxwvutsrqp"))["classification"],"embed_rendering_review")
        self.assertIsNone(youtube_id("https://youtube.com.evil.example/embed/abcdefghijk"))
    def test_summary_policy(self):
        self.assertEqual(summary_state("<p>&nbsp;</p>",None),"draft_shared_summary")
        self.assertEqual(summary_state("<p>Existing</p>","Existing"),"existing_equal_review")
        self.assertEqual(summary_state("Existing",None),"existing_editorial_summary_review")
        self.assertEqual(summary_state("Different","Existing"),"existing_editorial_summary_review")
    @patch("migration.common.editorial_source.private_bytes")
    def test_original_bytes_bound_to_git_blob(self,get):
        get.return_value=b'[]'
        private=Mock(token="test")
        pin={"path":"source.json","sha":blob_sha(b'[]')}
        self.assertEqual(raw_source(private,"a"*40,pin),[])
        with self.assertRaises(MigrationError):
            raw_source(private,"a"*40,dict(pin,sha="b"*40))
    def test_journal_batches_bounded(self):
        ctx=Mock(root="test")
        self.assertEqual(write_batches(ctx,[{"id":i} for i in range(51)],"source"),3)
        self.assertEqual([len(x.args[1]["rows"]) for x in ctx.private.write.call_args_list],[25,25,1])
        with self.assertRaises(MigrationError):
            write_batches(ctx,[{"text":"a"*650001}],"source")
