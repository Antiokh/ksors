import tempfile
import unittest
from unittest.mock import patch
from migration.common.buffered_evidence import BufferedPrivate
from migration.common.runtime import MigrationError, blob_sha, encode

ROOT="migration/runs/0160/task/123-1"

class BufferedEvidenceTests(unittest.TestCase):
    def test_local_writes_no_network_and_hash(self):
        b=BufferedPrivate("secret",ROOT)
        with patch.object(b,"remote") as remote:
            obj={"id":1}
            digest=b.write(ROOT+"/journals/a.json",obj)
            self.assertEqual(digest,blob_sha(encode(obj)))
            self.assertEqual(b.read(ROOT+"/journals/a.json",digest),(obj,digest))
            remote.assert_not_called()
            with self.assertRaises(MigrationError):
                b.write(ROOT+"/journals/a.json",obj)
            with self.assertRaises(MigrationError):
                b.write("migration/state.json",obj)

    def test_one_commit_and_nonforce_ref(self):
        b=BufferedPrivate("secret",ROOT)
        b.write(ROOT+"/report.json",{"status":"ok"})
        b.write(ROOT+"/journals/a.json",{"id":1})
        responses=[{"object":{"sha":"a"*40}},{"tree":{"sha":"b"*40}},{"sha":"c"*40},{"sha":"d"*40},{}]
        with patch.object(b,"published",side_effect=[False,True]),patch.object(b,"remote",side_effect=responses) as remote:
            b.flush()
            self.assertEqual(remote.call_count,5)
            self.assertEqual(remote.call_args_list[-1].args,("/git/refs/heads/main",{"sha":"d"*40,"force":False},"PATCH"))
            tree=remote.call_args_list[2].args[1]["tree"]
            self.assertEqual(len(tree),2)

    def test_ref_conflict_rebases_only_evidence(self):
        b=BufferedPrivate("secret",ROOT)
        b.write(ROOT+"/report.json",{"status":"failed"})
        def seq(h):
            return [{"object":{"sha":h*40}},{"tree":{"sha":"b"*40}},{"sha":"c"*40},{"sha":"d"*40}]
        with patch.object(b,"published",side_effect=[False,False,True]),patch.object(b,"remote",side_effect=seq("a")+[MigrationError("http_409")]+seq("e")+[{}]) as remote,patch("migration.common.buffered_evidence.time.sleep"):
            b.flush()
            self.assertEqual(remote.call_count,10)
            self.assertEqual(remote.call_args_list[8].args[1]["parents"],["e"*40])

    def test_existing_root_must_match(self):
        b=BufferedPrivate("secret",ROOT)
        p=ROOT+"/report.json"
        sha=b.write(p,{"status":"ok"})
        with patch.object(b,"remote",return_value=[{"path":p,"type":"file","sha":sha}]):
            self.assertTrue(b.published())
        with patch.object(b,"remote",return_value=[{"path":p,"type":"file","sha":"a"*40}]):
            with self.assertRaises(MigrationError):
                b.published()
