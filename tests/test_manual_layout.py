import unittest
from migration.common.legal_html import check_manual, manual_css, MANUAL_ROUTES
from migration.common.runtime import MigrationError

class ManualLayoutTests(unittest.TestCase):
    def test_exact_route_css(self):
        for i,(route,page) in MANUAL_ROUTES.items():
            before={"id":i,"page_id":page,"status":"published","image":None,"text":"<p>Example</p>"}
            after=dict(before,text="<style>"+manual_css(route)+"</style>\n"+before["text"])
            check_manual({"id":i,"before":before,"after":after})
            for changed in (after["text"]+"x",after["text"].replace(".page_"+route,".page_other")):
                with self.assertRaises(MigrationError):
                    check_manual({"id":i,"before":before,"after":dict(after,text=changed)})
            with self.assertRaises(MigrationError):
                check_manual({"id":i,"before":before,"after":dict(after,image="not-null")})
