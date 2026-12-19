import unittest
from migration.common.document_page import changes


class TestDocumentPage(unittest.TestCase):
    def test_scope_and_drift(self):
        p = {"id": 1, "title": "old", "contents": [2]}
        b = {"id": 2, "text": "old", "page_id": 1}
        data = {"pages": [p], "blocks": [b]}
        plan = dict(page=p, block=b, title="new", html="body")
        rows = list(changes(data, plan))
        self.assertEqual(rows[0][3], dict(b, text="body"))
        self.assertEqual(rows[1][3], dict(p, title="new"))
        for key in data:
            with self.assertRaises(Exception):
                list(changes(dict(data, **{key: []}), plan))
