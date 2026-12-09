import unittest
from migration.common.legal_html import check_row, Content
from migration.common.runtime import MigrationError
class LegalHtmlTests(unittest.TestCase):
    def row(self, old, new):
        a={"id":37,"page_id":5,"status":"published","text":old}
        return {"id":37,"before":a,"after":dict(a,text=new)}
    def test_clean(self):
        check_row(self.row('<div style="color:red"><p>Text <a href="mailto:-dsrpnis@mail.ru">email</a></p></div>','<p>Text <a href="mailto:dsrpnis@mail.ru">email</a></p>'))
    def test_drift(self):
        for new in ('<p>Changed</p>','<p class="wp">Text</p>','<p><a href="x">Text</a></p>'):
            with self.assertRaises(MigrationError):
                check_row(self.row('<div>Text</div>',new))
    def test_nontext(self):
        r=self.row('<div>Text</div>','<p>Text</p>')
        r["after"]["status"]="draft"
        with self.assertRaises(MigrationError):
            check_row(r)
