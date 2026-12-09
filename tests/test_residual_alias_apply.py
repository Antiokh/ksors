import unittest
from migration.common.residual_alias_apply import build, readable, numeric

def row(i,a,title,status="published",paths=None):
    return dict(id=i,alias=a,title=title,status=status,date="2026-12-09",hidden=False,legacy_urls=paths or [],updated_at=None)

class ResidualAliasTests(unittest.TestCase):
    def test_translit(self):
        self.assertEqual(readable(row(1,"1","<b>Рождество &amp; Đorđe</b>")),"2026-12-09-rozhdestvo-djordje")
    def test_scope_merge_draft_collision(self):
        rows=[row(1,"1","А",paths=["/news/2"]),row(2,"2","А"),row(3,"3","Черновик","draft"),row(4,"4","Г"),row(5,"4","Д"),row(6,"2026-12-09-a","Existing")]
        patches,routes,excluded,ids=build({"articles":rows},{"routes":[]},{2:1},{1:["/news/2"]},{})
        self.assertEqual(ids,[1,2,3,4,5])
        self.assertEqual(len({r["patch"]["alias"] for r in patches}),5)
        self.assertTrue(all(not numeric(r["patch"]) for r in patches))
        self.assertEqual({r["source"]:r["id"] for r in routes},{"/news/1":1,"/news/2":1})
        self.assertEqual({r["source"]:r["reason"] for r in excluded},{"/news/3":"nonpublic_or_invalid_target","/news/4":"ambiguous_distinct_articles"})
