#!/usr/bin/env bash
# Build the Apple Vision OCR helper (macOS only). The backend uses it automatically when present (OCR_ENGINE=auto),
# and falls back to RapidOCR elsewhere. Takes ~20 s the first time.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ "$(uname)" != "Darwin" ]; then echo "Not macOS: skipping (RapidOCR is used)"; exit 0; fi
mkdir -p backend/bin
swiftc -O backend/tools/macocr.swift -o backend/bin/macocr
echo "Built backend/bin/macocr"
