#!/usr/bin/env bash
set -euo pipefail
command -v ffmpeg
command -v ffprobe
ffmpeg -version | sed -n '1p'
ffprobe -version | sed -n '1p'
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
ffmpeg -hide_banner -loglevel error -f lavfi -i color=c=black:s=32x32:r=10:d=1 -c:v mpeg4 -y "$tmp/probe.mp4"
ffprobe -v error -show_format -show_streams -of json "$tmp/probe.mp4" > "$tmp/probe.json"
python3 - "$tmp/probe.json" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    probe = json.load(f)
assert any(s["codec_type"] == "video" for s in probe["streams"])
assert 0.9 <= float(probe["format"]["duration"]) <= 1.1
print("ffprobe MP4 fixture: OK")
PY
