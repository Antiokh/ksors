import unittest
from migration.common.legal_html import check_row, DESIGN_STYLES
from migration.common.runtime import MigrationError
class LegalDesignTests(unittest.TestCase):
    def test_card(self):
        s=next(x for x in DESIGN_STYLES if x.startswith("background-color:#fff;"))
        a={"id":38,"page_id":13,"status":"published","text":"<p>Text</p>"}
        b=dict(a,text='<div style="'+s+'"><p>Text</p></div>')
        check_row({"id":38,"before":a,"after":b}, design=True)
        for markup in ('<div style="background:red"><p>Text</p></div>','<div style="'+s+'"><script>Text</script></div>'):
            with self.assertRaises(MigrationError):
                check_row({"id":38,"before":a,"after":dict(a,text=markup)}, design=True)
