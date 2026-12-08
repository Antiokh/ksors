"""Resolve the trusted numbered pointer before provisioning system tools."""
import json
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from migration.pipeline import load_manifest, required_tools

if __name__ == "__main__":
    pointer = json.loads((ROOT / "automation/request.json").read_text(encoding="utf-8"))
    for tool in required_tools(pointer, load_manifest()):
        print(tool)
