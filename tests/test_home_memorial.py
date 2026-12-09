import unittest
from migration.common.legal_html import check_home_memorial, HOME_MEMORIAL_CSS
from migration.common.runtime import MigrationError

class HomeMemorialTests(unittest.TestCase):
    def test_exact_prefix(self):
        before={"id":6,"page_id":1,"status":"published","image":None,"codename":"legal","text":"<p>Text</p>"}
        after=dict(before,text="<style>"+HOME_MEMORIAL_CSS+"</style>\n"+before["text"])
        check_home_memorial({"id":6,"before":before,"after":after})
        for value in (after["text"]+"x",after["text"].replace(".page-index","#other")):
            with self.assertRaises(MigrationError):
                check_home_memorial({"id":6,"before":before,"after":dict(after,text=value)})
        with self.assertRaises(MigrationError):
            check_home_memorial({"id":6,"before":before,"after":dict(after,codename="other")})
