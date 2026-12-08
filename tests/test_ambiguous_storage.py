"""0110 offline checks. No production access."""
import io
import unittest
from PIL import Image
from migration.pipeline import load_manifest, load_stage, resolve
from migration.common.runtime import MigrationError
from migration.common.storage import StorageError

class AmbiguousStorageTests(unittest.TestCase):
    def setUp(self):
        self.step=load_manifest()["0110"]
        self.mod=load_stage(self.step)
        self.row={"file":{"id":"05775c25-397a-41da-995c-2d98cd33b2c1","type":"image/jpeg","filename_download":"3.jpg","title":"3"}}

    def test_only_preview(self):
        p={"id":"0110-test","stage":"0110","spec_sha":"a"*40}
        self.assertEqual(resolve(p,load_manifest())[1],"preview")
        for mode in ("apply","verify"):
            with self.assertRaises(MigrationError):
                resolve(dict(p,mode=mode),load_manifest())

    def test_name_collision_never_direct_reference(self):
        self.assertEqual(self.mod.classify(self.row,[],[])[0],"retention_review")
        self.assertEqual(self.mod.classify(self.row,[],[{"reason":"unknown"}])[0],"blocked_reference")
        self.assertEqual(self.mod.classify(self.row,[{"kind":"relation"}],[])[0],"referenced_jpeg")

    def test_logo_protected_and_png_manual(self):
        self.row["file"]["filename_download"]="logo.png"
        self.assertEqual(self.mod.classify(self.row,[],[])[0],"protected_review")
        self.row["file"].update(filename_download="photo.png",type="image/png")
        self.assertEqual(self.mod.classify(self.row,[{"kind":"relation"}],[])[0],"referenced_review")

    def test_backup_paths_exact_and_no_write(self):
        row=dict(self.row,source_sha256="a"*64,sha256="b"*64,new_type="image/webp")
        row["original"]="originals/"+row["file"]["id"]+"-"+row["source_sha256"]+".jpg"
        row["optimized"]="optimized/"+row["sha256"]+".webp"
        self.assertTrue(self.mod.backup_paths(row)[0].endswith(".jpg"))
        row["original"]="../x.jpg"
        with self.assertRaises(MigrationError):
            self.mod.backup_paths(row)
        with self.assertRaises(StorageError):
            self.mod.ReadOnlyDirectus("https://sunarodnici.rs/data","dummy").replace("x","x",b"",{})

    def test_png_quality_flags(self):
        a=Image.new("RGBA",(4,4),(10,20,30,120))
        x,y=io.BytesIO(),io.BytesIO()
        a.save(x,format="PNG")
        a.save(y,format="WEBP",lossless=True)
        self.assertTrue(self.mod.png_review(x.getvalue(),y.getvalue())["rgba_exact"])

    def test_exact_selection(self):
        import uuid
        ids=[str(uuid.UUID(int=i+1)) for i in range(151)]
        rows=[{"file":{"id":x},"state":"prepared","references":[{"collection":"directus_files_metadata","filename_reference":True}]} for x in ids]
        batch={"files":[{"id":x} for x in ids[:75]]}
        applied={"results":[{"id":x} for x in ids[75:100]]}
        self.assertEqual(len(self.mod.select_candidates(rows,batch,applied,ids[100:])),51)
        with self.assertRaises(MigrationError):
            self.mod.select_candidates(rows,batch,applied,ids[100:-1])
