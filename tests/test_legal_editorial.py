import unittest
from migration.common.legal_html import check_editorial
from migration.common.runtime import MigrationError

class LegalEditorialTests(unittest.TestCase):
    def row(self, i=37, page=5):
        before = {"id": i, "page_id": page, "status": "published", "title":"Old",
                  "image":None, "text":"<style>.x{color:red}</style><div><p>Old</p></div>"}
        after = dict(before, text='<style>.x{color:red}</style><div><p><a href="https://example.org/">New</a></p></div>')
        if i == 39:
            after["title"] = "Вопросы общего характера"
        return {"id":i, "before":before, "after":after}

    def test_exact_scope(self):
        check_editorial(self.row())
        check_editorial(self.row(39,14))
        for field, value in (("page_id",13),("title","Unexpected"),("image","bad"),("status","draft")):
            row=self.row()
            row["after"][field]=value
            with self.assertRaises(MigrationError):
                check_editorial(row)

    def test_reject_markup_and_style_drift(self):
        for suffix in ('<script>bad()</script>', '<p onclick="bad()">x</p>', '<a href="javascript:bad()">x</a>', '<a href="//bad.example">x</a>', '<details><summary>extra</summary></details>'):
            row=self.row()
            row["after"]["text"]+=suffix
            with self.assertRaises(MigrationError):
                check_editorial(row)
        row=self.row()
        row["after"]["text"]=row["after"]["text"].replace("red","blue")
        with self.assertRaises(MigrationError):
            check_editorial(row)
