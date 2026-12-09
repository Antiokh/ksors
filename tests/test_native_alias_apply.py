import unittest
from migration.common.native_alias_apply import validate
from migration.common.alias_apply import hashes
from migration.common.runtime import MigrationError

class NativeAliasTests(unittest.TestCase):
    def test_native_conflict_policy(self):
        rows=[dict(id=1,status="published",title="A",alias="1",date="2026-11-01",hidden=False,legacy_urls=[],updated_at=None),dict(id=2,status="published",title="B",alias="1",date="2026-11-01",hidden=False,legacy_urls=[],updated_at=None)]
        rows.extend(dict(id=i,status="draft",title="T",alias=str(i),date="2026-11-01",hidden=False,legacy_urls=[],updated_at=None) for i in range(3,509))
        live={"articles":rows}
        prior={"final_live_hashes":hashes(live)}
        p={"rows":[{"id":1,"before":rows[0],"old_path":"/news/1","new_path":"/news/2026-11-01-a","redirect":False,"conflicting_active_owner":2}]}
        self.assertEqual(validate(live,p,prior)[1],rows[0])
        p["rows"][0]["redirect"]=True
        with self.assertRaises(MigrationError): validate(live,p,prior)
