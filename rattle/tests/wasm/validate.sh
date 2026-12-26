#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# validate.sh FOLDER: check every module under FOLDER, including those of packages in target/.
set -euo pipefail
[ "$#" = 1 ] && [ -d "$1" ] || { echo 'usage: validate.sh FOLDER' >&2; exit 1; }

# Run the loop in this shell, and fail on a traversal error as well as a bad module.
shopt -s lastpipe
count=0
# Command substitution would strip trailing newlines. -H follows only the directory given by the caller.
folder=$1
[[ $folder == /* ]] || folder=$PWD/$folder
find -H "$folder" -name '*.wasm' ! -type d -print0 | while IFS= read -r -d '' file; do
  [ -f "$file" ] && [ ! -L "$file" ] || { echo "error: not a plain file: $file" >&2; exit 1; }
  wasm-tools validate "$file" || { echo "error: invalid module: $file" >&2; exit 1; }
  count=$((count + 1))
done
[ "$count" -gt 0 ] || { echo "error: no .wasm files under $folder" >&2; exit 1; }
echo "Validated $count WebAssembly modules under $folder"
