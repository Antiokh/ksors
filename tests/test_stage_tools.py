import json
import tempfile
import unittest
from pathlib import Path
from migration.pipeline import load_manifest, required_tools
from migration.common.runtime import MigrationError

class StageToolTests(unittest.TestCase):
    def pointer(self, stage, mode):
        return {"id":stage+"-test","stage":stage,"mode":mode,"spec_sha":"a"*40}

    def test_stage_tool_selection(self):
        stages=load_manifest()
        self.assertEqual(required_tools(self.pointer("0120","preview"),stages),["ffprobe"])
        for sid,mode in [("0100","verify"),("0110","preview"),("0130","preview"),("0140","preview"),("0140","apply"),("0150","preview"),("0150","apply"),("0160","preview")]:
            self.assertEqual(required_tools(self.pointer(sid,mode),stages),[])
        for sid,mode in [("9999","preview"),("0160","apply"),("0120","apply")]:
            with self.assertRaises(MigrationError):
                required_tools(self.pointer(sid,mode),stages)

    def test_unimplemented_stage_rejected(self):
        stages=load_manifest()
        # Exercise an explicitly unimplemented fixture, not a future stage number.
        stages["0000"]={"id":"0000","entrypoint":None}
        with self.assertRaises(MigrationError):
            required_tools(self.pointer("0000","preview"),stages)

    def test_manifest_rejects_invalid_tool_declarations(self):
        original=json.loads(Path("migration/pipeline.json").read_text(encoding="utf-8"))
        for bad in [{"preview":["curl"]},{"preview":["ffprobe","ffprobe"]},None]:
            manifest=json.loads(json.dumps(original))
            stage=next(s for s in manifest["steps"] if s["id"]=="0120")
            if bad is None:
                del stage["tools_by_mode"]
            else:
                stage["tools_by_mode"]=bad
            with tempfile.TemporaryDirectory() as root:
                path=Path(root)/"pipeline.json"
                path.write_text(json.dumps(manifest),encoding="utf-8")
                with self.assertRaises(MigrationError):
                    load_manifest(path)
