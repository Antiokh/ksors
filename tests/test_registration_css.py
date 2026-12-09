import unittest
from migration.common.legal_html import check_registration, REGISTRATION_CSS
from migration.common.runtime import MigrationError

class RegistrationCSS(unittest.TestCase):
    def test_exact_scope(self):
        a={"id":38,"page_id":13,"status":"published","image":None,"text":"<p>Content</p>"}
        b=dict(a,text="<style>"+REGISTRATION_CSS+"</style>\n"+a["text"])
        check_registration({"id":38,"before":a,"after":b})
        with self.assertRaises(MigrationError):
            check_registration({"id":38,"before":a,"after":dict(b,text=b["text"]+"<p>unexpected</p>")})
        with self.assertRaises(MigrationError):
            check_registration({"id":38,"before":a,"after":dict(b,text="<style>body{display:none}</style>\n"+a["text"])})
