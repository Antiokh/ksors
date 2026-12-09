import tempfile
import base64
import json
import unittest
from unittest.mock import patch
from migration.common.buffered_evidence import BufferedPrivate
from migration.common.runtime import MigrationError, blob_sha, encode, Private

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
        responses=[{"object":{"sha":"a"*40}},{"tree":{"sha":"b"*40}},{"sha":"c"*40},{"sha":"d"*40},{"object":{"sha":"d"*40}}]
        with patch.object(b,"published",side_effect=[False,True]),patch.object(b,"remote",side_effect=responses) as remote:
            b.flush()
            self.assertEqual(remote.call_count,5)
            self.assertEqual(remote.call_args_list[-1].args,("/git/refs/heads/main",{"sha":"d"*40,"force":False},"PATCH"))
            tree=remote.call_args_list[2].args[1]["tree"]
            self.assertEqual(len(tree),2)
            self.assertEqual(b.published.call_args_list[-1].args, ("d"*40,))

    def test_ref_conflict_rebases_only_evidence(self):
        b=BufferedPrivate("secret",ROOT)
        b.write(ROOT+"/report.json",{"status":"failed"})
        def seq(h):
            return [{"object":{"sha":h*40}},{"tree":{"sha":"b"*40}},{"sha":"c"*40},{"sha":"d"*40}]
        with patch.object(b,"published",side_effect=[False,False,True]),patch.object(b,"remote",side_effect=seq("a")+[MigrationError("http_409")]+seq("e")+[{"object":{"sha":"d"*40}}]) as remote,patch("migration.common.buffered_evidence.time.sleep"):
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

    def test_delayed_commit_visibility_never_republishes(self):
        b=BufferedPrivate("secret",ROOT)
        b.write(ROOT+"/report.json",{"status":"ok"})
        responses=[{"object":{"sha":"a"*40}},{"tree":{"sha":"b"*40}},{"sha":"c"*40},{"sha":"d"*40},{"object":{"sha":"d"*40}}]
        with patch.object(b,"published",side_effect=[False,False,MigrationError("http_404"),True]) as published,patch.object(b,"remote",side_effect=responses) as remote,patch("migration.common.buffered_evidence.time.sleep") as sleep:
            b.flush()
            self.assertEqual(remote.call_count,5)
            self.assertEqual([c.args for c in published.call_args_list],[(),("d"*40,),("d"*40,),("d"*40,)])
            self.assertEqual([c.args for c in sleep.call_args_list],[(1,),(2,)])

    def test_pinned_recursive_read(self):
        b=BufferedPrivate("secret",ROOT)
        p=ROOT+"/journals/a.json"
        digest=b.write(p,{"id":1})
        ref="d"*40
        with patch.object(b,"remote",side_effect=[[{"path":ROOT+"/journals","type":"dir"}],[{"path":p,"type":"file","sha":digest}]]) as remote:
            self.assertTrue(b.published(ref))
            self.assertEqual([c.args[0] for c in remote.call_args_list],["/contents/"+ROOT+"?ref="+ref,"/contents/"+ROOT+"/journals?ref="+ref])

    def test_commit_visibility_exhausted_no_republish(self):
        b=BufferedPrivate("secret",ROOT)
        b.write(ROOT+"/report.json",{"status":"ok"})
        responses=[{"object":{"sha":"a"*40}},{"tree":{"sha":"b"*40}},{"sha":"c"*40},{"sha":"d"*40},{"object":{"sha":"d"*40}}]
        with patch.object(b,"published",side_effect=[False]*6),patch.object(b,"remote",side_effect=responses) as remote,patch("migration.common.buffered_evidence.time.sleep"):
            with self.assertRaisesRegex(MigrationError,"final_evidence_missing"):
                b.flush()
            self.assertEqual(remote.call_count,5)

    def test_conflicting_commit_evidence_fails_without_retry(self):
        b=BufferedPrivate("secret",ROOT)
        with patch.object(b,"published",side_effect=MigrationError("published_evidence_conflict")) as published,patch("migration.common.buffered_evidence.time.sleep") as sleep:
            with self.assertRaisesRegex(MigrationError,"published_evidence_conflict"):
                b.verify_published_commit("d"*40)
            published.assert_called_once_with("d"*40)
            sleep.assert_not_called()

    def test_large_journal_roundtrip_and_scope(self):
        b=BufferedPrivate("secret",ROOT)
        obj={"rows":[{"text":"x"*1200000}]}
        p=ROOT+"/journals/summary-preview-01.json"
        digest=b.write(p,obj)
        self.assertEqual(b.read(p,digest),(obj,digest))
        with self.assertRaises(MigrationError):
            b.write(ROOT+"/report.json",obj)
        raw=encode(obj)
        metadata={"encoding":"none","content":"","sha":digest,"size":len(raw)}
        blob={"encoding":"base64","content":base64.b64encode(raw).decode(),"sha":digest,"size":len(raw)}
        with patch("migration.common.runtime.request",side_effect=[metadata,blob]) as req:
            self.assertEqual(Private("secret").read(p,digest),(obj,digest))
            self.assertTrue(req.call_args_list[1].args[0].endswith("/git/blobs/"+digest))
        with patch("migration.common.runtime.request",return_value=metadata) as req:
            with self.assertRaises(MigrationError):
                Private("secret").read("migration/state.json",digest)
            self.assertEqual(req.call_count,1)
        with patch("migration.common.runtime.request",side_effect=[metadata,dict(blob,content=base64.b64encode(b"x"*len(raw)).decode())]):
            with self.assertRaises(MigrationError):
                Private("secret").read(p,digest)
