"""Stage 0160 evidence spool: one private Git commit after execution.
The remote create-only guard is the sole exception, before any Directus write.
No private evidence is uploaded as an artifact of the public repository.
"""
import json
import os
import tempfile
import time
from pathlib import Path
from migration.common.runtime import Private, MigrationError, GH, request, require, safe_path, encode, blob_sha, HEX40, EDITORIAL_JOURNAL_MAX, editorial_journal

class BufferedPrivate(Private):
    def __init__(self, token, root):
        super().__init__(token)
        self.root = safe_path(root)
        self.directory = Path(tempfile.mkdtemp(prefix="ksors-evidence-"))
        self.entries = {}
        self.guard_written = False

    def write(self, path, obj):
        path = safe_path(path)
        if path.startswith(("migration/guards/0160/","migration/guards/0170/")):
            require(not self.guard_written, "duplicate_remote_guard")
            digest = super().write(path, obj)
            self.guard_written = True
            return digest
        require(path.startswith(self.root + "/"), "buffered_evidence_scope")
        require(path not in self.entries, "buffered_evidence_duplicate")
        raw = encode(obj)
        require(len(raw) <= (EDITORIAL_JOURNAL_MAX if editorial_journal(path) else 700000), "private_report_too_large")
        local = self.directory / path[len(self.root)+1:]
        local.parent.mkdir(parents=True, exist_ok=True)
        with local.open("xb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        self.entries[path] = (local, blob_sha(raw))
        return self.entries[path][1]

    def read(self, path, expected_sha=None):
        if path in self.entries:
            local, digest = self.entries[path]
            raw = local.read_bytes()
            require(blob_sha(raw) == digest and (expected_sha is None or digest == expected_sha), "local_evidence_sha_mismatch")
            return json.loads(raw), digest
        return super().read(path, expected_sha)

    def remote(self, suffix, body=None, method=None):
        return request(GH + suffix, self.token, github=True, body=body, method=method)

    def published(self, ref="main"):
        """Verify the exact evidence tree at a fixed ref; False means an absent root."""
        require(ref == "main" or HEX40.fullmatch(ref), "invalid_evidence_ref")
        try:
            rows = self.remote("/contents/" + self.root + "?ref=" + ref)
        except MigrationError as exc:
            if str(exc) == "http_404":
                return False
            raise
        seen = {}
        def walk(items):
            require(isinstance(items,list), "published_evidence_not_directory")
            for item in items:
                path=item["path"]
                require(path.startswith(self.root+"/"), "published_evidence_scope")
                if item["type"]=="dir":
                    walk(self.remote("/contents/"+safe_path(path)+"?ref="+ref))
                else:
                    require(item["type"]=="file", "published_evidence_not_file")
                    seen[path]=item["sha"]
        walk(rows)
        require(seen=={p:d for p,(_,d) in self.entries.items()}, "published_evidence_conflict")
        return True

    def verify_published_commit(self, commit_sha):
        """The ref update succeeded; retry only visibility reads at that immutable SHA."""
        require(HEX40.fullmatch(commit_sha), "invalid_evidence_commit")
        for attempt in range(5):
            try:
                if self.published(commit_sha):
                    return
            except MigrationError as exc:
                if str(exc) != "http_404":
                    raise
            if attempt < 4:
                time.sleep(2 ** attempt)
        require(False, "final_evidence_missing")

    def flush(self):
        require(self.root+"/report.json" in self.entries, "missing_final_report")
        # Git Data API creates objects without moving main; only the final
        # non-force ref update publishes evidence. Rebase only on explicit
        # ref conflicts, never repeat a Directus mutation.
        tree=[]
        for path,(local,digest) in sorted(self.entries.items()):
            raw=local.read_bytes()
            require(blob_sha(raw)==digest,"local_evidence_sha_mismatch")
            tree.append({"path":path,"mode":"100644","type":"blob","content":raw.decode("utf-8")})
        require(sum(len(x["content"].encode()) for x in tree)<=32*1024*1024,"evidence_batch_too_large")
        for attempt in range(4):
            if self.published():
                return
            head=self.remote("/git/ref/heads/main")["object"]["sha"]
            require(HEX40.fullmatch(head),"invalid_evidence_head")
            base=self.remote("/git/commits/"+head)["tree"]["sha"]
            created=self.remote("/git/trees",{"base_tree":base,"tree":tree},"POST")
            commit=self.remote("/git/commits",{"message":"Record completed numbered migration run","tree":created["sha"],"parents":[head]},"POST")
            try:
                updated=self.remote("/git/refs/heads/main",{"sha":commit["sha"],"force":False},"PATCH")
            except MigrationError as exc:
                if str(exc) not in ("http_409","http_422") or attempt==3:
                    raise
                time.sleep(1+attempt)
                continue
            require(updated.get("object",{}).get("sha")==commit["sha"], "evidence_ref_update_mismatch")
            self.verify_published_commit(commit["sha"])
            return
        require(False,"evidence_publish_conflict")
