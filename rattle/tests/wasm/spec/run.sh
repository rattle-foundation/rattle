#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# run.sh SPEC: SPEC holds the checked files from test/core, with their subfolders.
set -euo pipefail

[ "$#" -eq 1 ] || { echo 'usage: run.sh SPEC' >&2; exit 1; }
here=$(dirname "$0")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
wasm-tools parse "$here/bridge.wat" -o "$tmp/bridge.wasm"
wasm-tools validate "$tmp/bridge.wasm"

files=0
while read -r _ file; do
  echo "Wasmtime: $file"
  wasmtime wast -W memory64=y "$1/$file"
  wasm-tools json-from-wast "$1/$file" --wasm-dir "$tmp" | node "$here/check.mjs" "$tmp"
  files=$((files + 1))
done < "$here/files.sha256"
[ "$files" -gt 0 ] || { echo 'error: no spec tests' >&2; exit 1; }
echo "$files spec files in Wasmtime and Node: ok"
