#!/bin/bash
# Runs one of the scripts here: design/run.sh design/photos/make.ts [arguments]
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
made="$root/frontend/node_modules/.cache/design/$(basename "$1" .ts).mjs"
"$root/frontend/node_modules/.bin/esbuild" "$1" --bundle --platform=node --format=esm --packages=external --log-level=warning --outfile="$made"
ROOT="$root" node "$made" "${@:2}"
