import unittest
from migration.common.legal_html import check_desktop_gutters, desktop_gutters_css, manual_css, MANUAL_ROUTES, FAQ_NAV_CSS
from migration.common.runtime import MigrationError

class DesktopGuttersTests(unittest.TestCase):
    def test_exact_style_append(self):
        for i,(route,page) in MANUAL_ROUTES.items():
            before={"id":i,"page_id":page,"status":"published","image":None,"text":"<style>"+manual_css(route)+(FAQ_NAV_CSS if i==39 else "")+"</style>\n<p>Text</p>"}
            after=dict(before,text=before["text"].replace("</style>",desktop_gutters_css(route)+"</style>",1))
            check_desktop_gutters({"id":i,"before":before,"after":after})
            with self.assertRaises(MigrationError):
                check_desktop_gutters({"id":i,"before":before,"after":dict(after,text=after["text"]+"x")})
            with self.assertRaises(MigrationError):
                check_desktop_gutters({"id":i,"before":before,"after":dict(after,text=after["text"].replace(".page_"+route,".page_other"))})
