#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# validate.sh FOLDER: check every module under FOLDER, including those of packages in target/.
set -euo pipefail
[ "$#" = 1 ] && [ -d "$1" ] || { echo 'usage: validate.sh FOLDER' >&2; exit 1; }

validate() {
  local count=0 file
  while IFS= read -r -d '' file; do
    [ -f "$file" ] && [ ! -L "$file" ] || { echo "error: not a plain file: $file" >&2; return 1; }
    wasm-tools validate "$file" >&2 || { echo "error: invalid module: $file" >&2; return 1; }
    count=$((count + 1))
  done
  echo "$count"
}

# Keep newlines in the directory name. Capture only the count, so a failure of find cannot print a success line.
folder=$1
[[ $folder == /* ]] || folder=$PWD/$folder
count=$(find -H "$folder" -name '*.wasm' ! -type d -print0 | validate)
[ "$count" -gt 0 ] || { echo "error: no .wasm files under $folder" >&2; exit 1; }
echo "Validated $count WebAssembly modules under $folder"
