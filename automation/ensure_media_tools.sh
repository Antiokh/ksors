#!/usr/bin/env bash
set -euo pipefail
missing=0
for tool in "$@"; do
    case "$tool" in ffmpeg|ffprobe) ;; *) echo "Unsupported media tool" >&2; exit 1 ;; esac
    if ! command -v "$tool" >/dev/null; then missing=1; fi
done
if [[ "$#" -eq 0 ]]; then
    echo "No external media tools required"
    exit 0
fi
if [[ "$missing" -eq 1 ]]; then
    timeout 90s sudo apt-get -o Acquire::Retries=1 -o Acquire::http::Timeout=15 -o Acquire::https::Timeout=15 update -qq
    timeout 180s sudo apt-get -o Acquire::Retries=1 -o Acquire::http::Timeout=15 -o Acquire::https::Timeout=15 install -y --no-install-recommends ffmpeg
else
    echo "Using preinstalled media tools"
fi
for tool in "$@"; do
    command -v "$tool"
    timeout 15s "$tool" -version | sed -n '1p'
done
