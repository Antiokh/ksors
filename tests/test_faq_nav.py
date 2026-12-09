import unittest
from migration.common.legal_html import check_faq_nav, manual_css, FAQ_NAV_CSS
from migration.common.runtime import MigrationError

class FAQNavTests(unittest.TestCase):
    def test_exact_append(self):
        before={"id":39,"page_id":14,"status":"published","image":None,"alias":"faq1","text":"<style>"+manual_css("faq")+"</style>\n<p>Text</p>"}
        after=dict(before,text=before["text"].replace("</style>",FAQ_NAV_CSS+"</style>",1))
        check_faq_nav({"id":39,"before":before,"after":after})
        for value in (after["text"]+"x",after["text"].replace(".page_faq .navbar",".page_legal .navbar")):
            with self.assertRaises(MigrationError):
                check_faq_nav({"id":39,"before":before,"after":dict(after,text=value)})
        with self.assertRaises(MigrationError):
            check_faq_nav({"id":39,"before":before,"after":dict(after,alias="other")})
