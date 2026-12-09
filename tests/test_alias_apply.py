import unittest
from migration.common.alias_apply import compare_after, route_snapshot
from migration.pipeline import load_manifest,resolve
from migration.common.runtime import MigrationError

class GuardedAliasTests(unittest.TestCase):
    def test_apply_registered(self):
        self.assertEqual(resolve({"id":"0170-test","stage":"0170","mode":"apply","spec_sha":"a"*40},load_manifest())[1],"apply")
    def test_exact_change(self):
        old=[{"id":1,"alias":"55","legacy_urls":["/2020/09/04/55/"],"text":"a","updated_at":"old"},{"id":2,"alias":"56","text":"b"}]
        patch={"alias":"2020-09-04-example","legacy_urls":["/2020/09/04/55/","/news/55"]}
        after=[dict(old[0],**patch,updated_at="new"),old[1]]
        self.assertEqual(compare_after(old,after,[{"id":1,"patch":patch}])[1],after[0])
        with self.assertRaises(MigrationError): compare_after(old,[dict(after[0],text="wrong"),old[1]],[{"id":1,"patch":patch}])
        with self.assertRaises(MigrationError): compare_after(old,[after[0],dict(old[1],text="wrong")],[{"id":1,"patch":patch}])
